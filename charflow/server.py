"""仅提供项目图片、网页资源和本地立绘接口。"""
import io
import ipaddress
import json
import mimetypes
import os
import re
import socket
import sys
import time
import traceback
import uuid
import webbrowser
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

if __package__:
    from . import core, envfile, imagegen, matting
else:
    import core
    import envfile
    import imagegen
    import matting

WEB = Path(__file__).resolve().parent / "web"
ACTIVE = ("queued", "running")


JOB_FIELDS = {"cid", "kind", "mode", "model_id", "pose_id", "extra", "prompt", "source", "base", "edit", "char"}


def redact(text):
    """先消除环境中的凭据，再屏蔽响应或异常中夹带的认证信息。"""
    for name, value in os.environ.items():
        if value and re.search(r"(?:KEY|TOKEN|PASSWORD|SECRET)$", name, re.I):
            text = text.replace(value, "****")
    text = re.sub(r"(?i)\b(?:sk-|gh[pousr]_|github_pat_|eyJ)[\w.-]{6,}", "****", text)
    text = re.sub(r"(?i)\b(Bearer|Basic)\s+\S+", r"\1 ****", text)
    return re.sub(r"""(?i)((?:api[_-]?key|token|secret|password|authorization)["']?\s*[:=]\s*["']?)[^\s'",&;}]+""",
                  r"\1****", text)


def error_text(exc):
    message = redact(str(exc))
    if isinstance(exc, (ValueError, imagegen.Retryable)) and re.search(r"[\u4e00-\u9fff]", message):
        return message
    trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    print(redact(trace), file=sys.stderr, end="", flush=True)
    brief = " ".join(message.split())[:160] or "未提供详细信息"
    return f"操作失败（{type(exc).__name__}：{brief}）"


def read_body(raw):
    # 部分中文终端的命令行请求使用本地编码，标准 JSON 仍优先按原编码解析。
    try:
        try:
            return json.loads(raw)
        except UnicodeDecodeError:
            return json.loads(raw.decode("gb18030"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("请求体不是有效的 JSON，请检查引号和字符编码") from None


class Jobs:
    def __init__(self, project):
        self.project = project
        self.pool = ThreadPoolExecutor(envfile.number("IMAGE_CONCURRENCY", 2, 1))
        self.items = {}

    @core.locked
    def public(self):
        return [dict(item["record"]) for item in reversed(list(self.items.values()))]

    @core.locked
    def submit(self, cid, spec):
        job_id = uuid.uuid4().hex
        maximum = imagegen.max_attempts()
        out = self.project.reserve(cid, spec["kind"])
        record = dict(id=job_id, cid=cid, kind=spec["kind"], model_id=spec["model_id"],
                      version=out.stem, name=out.stem, status="queued", attempt=0, max_attempts=maximum,
                      created=time.time(), started=None, ended=None, error="")
        item = dict(record=record, spec=spec, out=out)
        self.items[job_id] = item
        item["future"] = self.pool.submit(self.run, item)
        return job_id

    def run(self, item):
        record = item["record"]
        with core.LOCK:
            record.update(status="running", started=time.time())

        def progress(n):
            with core.LOCK:
                record["attempt"] = n
        try:
            self.project.run_job(item["spec"], item["out"], progress)
        except Exception as exc:
            with core.LOCK:
                record.update(status="fail", error=error_text(exc), ended=time.time())
        else:
            with core.LOCK:
                record.update(status="ok", ended=time.time())

    @core.locked
    def action(self, action, key=None):
        if action == "clear":
            for jid, item in list(self.items.items()):
                if (not key or key == jid) and item["record"]["status"] not in ACTIVE:
                    del self.items[jid]
        else:
            if key not in self.items:
                raise ValueError("任务已清除")
            item = self.items[key]
            record = item["record"]
            if action == "cancel" and record["status"] == "queued" and item["future"].cancel():
                self.project.release(item["out"])
                record.update(status="cancelled", ended=time.time())
            elif action == "retry" and record["status"] == "fail":
                self.submit(record["cid"], item["spec"])
                del self.items[key]
            else:
                raise ValueError("当前任务状态不支持此操作")
        return {"jobs": self.public()}


class Server(ThreadingHTTPServer):
    def __init__(self, address, project):
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        self.project = project
        self.jobs = Jobs(project)
        super().__init__(address, Handler)

    def server_close(self):
        super().server_close()
        self.jobs.pool.shutdown()

    @core.locked
    def state(self):
        p = self.project
        style, poses, chars = p.style(), p.poses(), p.chars()
        checks = {c["id"]: core.check_char(c, style, poses) for c in chars}
        for c in chars:
            c.update(picks=p.picks(c["id"]), versions=p.versions(c["id"]))
        files = sorted("style/" + f.name for f in p.path("style").glob("*")
                       if f.is_file() and f.suffix.lower() in core.IMAGES)
        return dict(project=style.get("project", {}), style=style, poses=poses, chars=chars,
                    checks=checks, style_files=files, mock=bool(p.reason), mock_reason=p.reason,
                    api_ready=bool(os.getenv("IMAGE_API_KEY", "").strip()), matte_engine=matting.engine(),
                    jobs=self.jobs.public(), sig=p.signature())

    @core.locked
    def download(self):
        p = self.project
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for c in p.chars():
                cid = c["id"]
                for kind, name in p.picks(cid).items():
                    if name and kind in core.KINDS:
                        archive.write(p.original(cid, name), f"{kind}/{cid}_{name}.png")
        return data.getvalue()

    @core.locked
    def generate(self, body):
        count = body.get("count", 1)
        body = {key: value for key, value in body.items() if key in JOB_FIELDS}
        if not body.get("cid") or not body.get("kind"):
            raise ValueError("请指定角色标识和生成类型")
        if type(count) is not int or not 1 <= count <= 4:
            raise ValueError("生成张数须为 1 到 4 的整数")
        spec = self.project.make_job(**body)
        saved = self.project.save_char(body["char"]) if body.get("char") else None
        ids = [self.jobs.submit(body["cid"], spec) for _ in range(count)]
        return dict(submitted=ids, jobs=self.jobs.public(), char=saved)

    def post(self, route, b):
        p = self.project
        if route == "prompt":
            style = b.get("style") or p.style()
            c = b.get("char") or p.char(b["cid"])
            poses = b.get("poses", p.poses())
            kind = b["kind"]
            if b.get("mode") == "edit":
                if b.get("base"):
                    path = p.original(c["id"], b["base"])
                    c = core.read_json(path.with_suffix(".png.json"), {}).get("char_snapshot") or c
                prompt, pose = core.build_edit_prompt(c, b.get("edit", ""), style, kind), None
            else:
                prompt, pose = core.build_prompt(c, kind, style, poses, b.get("pose_id"), b.get("extra", ""))
            return dict(prompt=prompt, pose=pose, checks=core.check_char(c, style, poses))
        if route == "generate":
            return self.generate(b)
        if route == "char/new":
            return dict(char=p.new(**b))
        if route == "char/save":
            return dict(char=p.save_char(b.get("char", b)))
        if route == "style/save":
            p.save_style(b.get("style", b))
            return dict(style=p.style())
        if route == "style/upload":
            file = p.upload(b["data"])
            return dict(file=file, path=file)
        if route == "poses/save":
            return dict(poses=p.save_poses(b["poses"]))
        if route == "pick":
            return dict(picks=p.pick(b["cid"], b["kind"], b["name"]))
        if route == "trash":
            p.trash(b["cid"], b["name"])
            return {"ok": True}
        if route == "matte":
            src = p.original(b["cid"], b["name"])
            return matting.matte(src, p.output(b["cid"], "matte/" + src.name))
        if route.startswith("jobs/"):
            return self.jobs.action(route[5:], b.get("id") or b.get("job_id"))
        raise ValueError("没有这个接口")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_data(self, data, mime="application/json; charset=utf-8", code=200, cache=False):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'")
        if mime == "application/zip":
            self.send_header("Content-Disposition", 'attachment; filename="charflow.zip"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        try:
            url = urlsplit(self.path)
            path = unquote(url.path)
            p = self.server.project
            if path == "/api/state":
                return self.send_data(self.server.state())
            if path == "/api/jobs":
                with core.LOCK:
                    data = dict(jobs=self.server.jobs.public(), sig=p.signature())
                return self.send_data(data)
            if path == "/api/download/picks":
                return self.send_data(self.server.download(), "application/zip")
            if path == "/":
                file = WEB / "index.html"
            elif path.startswith("/static/"):
                file = core.safe_path(WEB, path[8:])
            elif path.startswith("/files/"):
                file = p.path(path[7:], ("style", "pose-refs", "output"))
                if file.suffix.lower() not in core.IMAGES:
                    raise ValueError("只开放项目图片")
            else:
                return self.send_data({"error": "页面不存在"}, code=404)
            if not file.is_file():
                return self.send_data({"error": "文件不存在"}, code=404)
            mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            cache = "v" in parse_qs(url.query) and file.suffix.lower() in core.IMAGES
            self.send_data(file.read_bytes(), mime, cache=cache)
        except ConnectionError:
            pass
        except Exception as exc:
            self.send_data({"error": error_text(exc)}, code=400)

    def do_POST(self):
        try:
            if not self.path.startswith("/api/"):
                raise ValueError("接口不存在")
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                raise ValueError("只接受本站请求")
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= 64*1024*1024:
                raise ValueError("请求体过大，请分批保存")
            body = read_body(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("请提交 JSON 对象")
            self.send_data(self.server.post(urlsplit(self.path).path[5:], body))
        except ConnectionError:
            pass
        except Exception as exc:
            self.send_data({"error": error_text(exc)}, code=400)


def main():
    envfile.load_env()
    parser = envfile.Parser(description="启动立绘流水线")
    parser.add_argument("--project", help="项目目录")
    parser.add_argument("--init", choices=("shanhai", "blank"), default="shanhai", help="首次启动时的项目模板")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    parser.add_argument("--port", type=int, default=8770, help="监听端口")
    parser.add_argument("--mock", action="store_true", help="强制演示")
    parser.add_argument("--open", action="store_true", help="自动打开网页")
    args = parser.parse_args()
    p = core.Project(args.project, args.mock)
    if not p.root.exists() or not any(p.root.iterdir()):
        p.init(args.init)
    p.style()
    p.poses()
    try:
        local = ipaddress.ip_address(args.host).is_loopback
    except ValueError:
        local = args.host == "localhost"
    if not local:
        print("安全警告：服务没有身份验证，其他设备可修改项目、触发生成，请仅在可信网络中使用！")
    host = f"[{args.host}]" if ":" in args.host else args.host
    with Server((args.host, args.port), p) as server:
        url = f"http://{host}:{server.server_port}/"
        print(f"地址 {url}\n项目目录 {p.root}\n模式 " + (f"演示（mock）· {p.reason}" if p.reason else "接口"), flush=True)
        if args.open:
            webbrowser.open(url)
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已停止服务")
    except OSError:
        sys.exit("启动失败，请检查监听地址、端口占用和项目目录权限")
    except Exception as exc:
        sys.exit(error_text(exc))
