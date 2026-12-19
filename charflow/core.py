"""项目目录、提示词、版本及其快照。"""
import base64
import hashlib
import io
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageDraw

if __package__:
    from . import envfile, imagegen
else:
    import envfile
    import imagegen

KINDS = {"real": "写实立绘", "q": "Q版战斗立绘", "head": "头像"}
FIXED = ("pose_real_id", "pose_q_id", "pose_real_text", "pose_q_text", "head_hint")
VERSION = re.compile(r"(real|q|head)_v([1-9]\d*)")
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
LOCK = threading.RLock()
EDIT = {
    "real": "参考图是「{name}」的写实立绘。只做指定的局部修改，保留长相、发型、服装、武器、动作、构图、背景、配色和画风。\n修改内容：{edit}",
    "q": "只修正参考图中「{name}」的指定部分，保持原本的表情、发型、衣装、配色、线条粗细、姿势和构图，背景完全透明，无文字。手指握持自然，武器和身体前后层次清楚，关节方向正确。\n需要修正：{edit}",
    "head": "在「{name}」的头像原图上做局部调整。保留脸型、神情、发饰、肩部裁切、配色、画风和背景透明度。不要添加文字。\n修改内容：{edit}",
}


def locked(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        with LOCK:
            return fn(*args, **kwargs)
    return call


@contextmanager
def atomic(path):
    """同目录临时文件，成功后原子替换，失败保留原件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as f:
        temp = Path(f.name)
    try:
        yield temp
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


@locked
def write_json(path, value):
    with atomic(path) as tmp:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@locked
def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if default is not None:
            return default
        raise ValueError(f"缺少项目文件 {path.name}") from None
    except ValueError:
        raise ValueError(f"{path.name} 的 JSON 格式有误") from None


def ident(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value):
        raise ValueError("标识只能用英文字母、数字、短横线和下划线，长度为 1 至 64")
    return value


def version_kind(name):
    match = VERSION.fullmatch(name or "")
    if not match:
        raise ValueError("版本名有误，请使用形如 real_v1 的版本名")
    return match[1]


def safe_path(root, rel, areas=None):
    parts = str(rel).split("/")
    if (any(not p or p.startswith(".") or p.endswith((" ", ".")) or
            any(c in p for c in "\\:\0") for p in parts)
            or (areas and parts[0] not in areas)):
        raise ValueError("不允许访问该路径")
    path = root.joinpath(*parts)
    if path.resolve() != path:
        raise ValueError("项目内不允许路径跳转")
    return path


def field(key, label, kind="input", width=1, **kwargs):
    return dict(key=key, label=label, type=kind, width=width, **kwargs)


def fields(style):
    weapons = list(style.get("weapon_types", {}))
    result = style.get("fields") or [
        field("name", "角色名"), field("origin", "原型 / 出处"),
        field("gender", "性别", "select", options=["女", "男"]), field("faction", "阵营"),
        field("gender_desc", "年龄 · 体型 · 气质", "text", 2, required=True, hint="必须写明成年"),
        field("role", "定位"), field("weapon_type", "武器类型"),
        field("weapon_name", "设计武器"), field("weapon_desc", "武器造型", "text", 3),
        field("appearance", "外貌（辨识特征）", "text", 2, required=True),
        field("outfit", "服装", "text", 2, required=True),
        field("palette", "主色调", "text", 2, required=True),
        field("keep", "Q版必须保留的特征", "text", 2, required=True, hint="至少三项，用顿号分隔"),
        field("head_hint", "头像特例", "text", 4),
        field("pose_real_text", "写实专属动作", "text", 2),
        field("pose_q_text", "Q版专属动作", "text", 2),
    ]
    return [dict(f, type="select" if weapons else "input", options=weapons)
            if f["key"] == "weapon_type" else dict(f) for f in result]


def character(c, style):
    keys = [f["key"] for f in fields(style)] + list(FIXED)
    return {"id": ident(c.get("id")), **{k: str(c[k]) if c.get(k) is not None else "" for k in keys}}


def binding_errors(c, style, poses):
    weapons = style.get("weapon_types", {})
    if weapons and c.get("weapon_type") not in weapons:
        yield "武器类型不在全局风格的武器表中"
    for kind in ("real", "q"):
        try:
            choose_pose(c, kind, poses)
        except ValueError as exc:
            yield str(exc)


def choose_pose(c, kind, poses, override=None):
    if kind == "head":
        return None
    pid = override or c.get(f"pose_{kind}_id")
    if pid:
        pose = next((p for p in poses if p["id"] == pid), None)
        if not pose or pose["kind"] != kind or pose["gender"] not in ("通用", c.get("gender")):
            raise ValueError(f"{KINDS[kind]}动作 {pid} 不存在或类型、性别不匹配")
        return pose
    text = c.get(f"pose_{kind}_text", "").strip()
    return dict(id="", name="角色专属动作", text=text, kind=kind) if text else None


def check_char(c, style, poses):
    schema = fields(style)
    keys = {f["key"] for f in schema}
    issues = [f"请填写{f['label']}" for f in schema if f.get("required") and not c.get(f["key"], "").strip()]
    if "gender_desc" in keys and not re.search(r"(?<!未)成年", c.get("gender_desc", "")):
        issues.append("年龄描述须明确写明成年")
    if "keep" in keys and len([x for x in re.split("[、，,]", c.get("keep", "")) if x.strip()]) < 3:
        issues.append("Q版保留特征至少写三项，用顿号或逗号分隔")
    for kind, label in (("real", "写实"), ("q", "Q 版")):
        if not any((c.get(f"pose_{kind}_{part}") or "").strip() for part in ("id", "text")):
            issues.append(f"没有{label}动作，提示词里会是（未选择动作）")
    return issues + list(binding_errors(c, style, poses))


def fill(template, values):
    return re.sub(r"\{([\w-]+)\}", lambda m: str(values.get(m[1], m[0])), template)


def build_prompt(c, kind, style, poses, pose_id=None, extra=""):
    sec = style[kind]
    pose = choose_pose(c, kind, poses, pose_id)
    hint = c.get("head_hint", "").strip()
    weapon = c.get("weapon_type", "")
    values = dict(c, style=sec.get("style", ""), rules=sec.get("rules", ""),
                  pose=pose["text"] if pose else "（未选择动作）",
                  attack=style.get("weapon_types", {}).get(weapon, ""),
                  weapon_name=c.get("weapon_name", "").strip() or weapon,
                  head_hint="\n头像特例（优先于通用构图）：" + hint if hint else "")
    ref = sec.get("style_ref")
    template = (ref and sec.get("template_with_style_ref")) or sec.get("template", "")
    prompt = fill(template, values)
    if ref and sec.get("ref_instruction"):
        prompt += "\n" + sec["ref_instruction"]
    if extra.strip():
        prompt = prompt.rstrip() + "\n补充要求：" + extra.strip()
    return prompt, pose


def build_edit_prompt(c, edit, style, kind="real"):
    template = style[kind].get("edit_template") or EDIT[kind]
    return fill(template, dict(c, edit=edit.strip() or "（未填写修改内容）"))


def validate_style(style):
    models = set()
    for m in style["models"]:
        mid = ident(m.get("id"))
        if mid in models or m.get("provider") not in ("mock", "openai"):
            raise ValueError("模型标识重复或接口类型有误")
        if not all(isinstance(m.get(k, {}), dict) for k in ("extra", "sizes")):
            raise ValueError("模型的额外参数和尺寸映射必须是 JSON 对象")
        models.add(mid)
    if not isinstance(style.get("weapon_types", {}), dict):
        raise ValueError("武器类型必须是键值表")
    for kind in KINDS:
        if style[kind].get("default_model") not in models:
            raise ValueError(f"请为{KINDS[kind]}选择有效的默认模型")
        imagegen.dimensions(style[kind].get("ratio", "1:1"))
    keys = {"id", "versions", "picks", "pose_real_id", "pose_q_id", "__proto__"}
    for f in fields(style):
        key = ident(f.get("key"))
        if key in keys or not f.get("label") or f.get("type") not in ("text", "input", "select"):
            raise ValueError(f"字段 {key} 重复、保留或缺少名称及有效类型")
        if not isinstance(f.get("options", []), list) or f.get("width", 1) not in range(1, 5):
            raise ValueError(f"请检查字段 {key} 的选项及跨列数")
        keys.add(key)


class Project:
    def __init__(self, root=None, mock=False):
        self.root = Path(root or envfile.ROOT / "workspace").resolve()
        self.reason = envfile.mock_reason(mock)

    def path(self, rel, areas=None):
        return safe_path(self.root, rel, areas)

    @locked
    def init(self, source="shanhai"):
        if self.root.exists() and any(self.root.iterdir()):
            raise ValueError("项目目录非空，已保留现有文件")
        src = envfile.ROOT / ("templates" if source == "blank" else "examples/shanhai")
        if not all((src / name).is_file() for name in ("style.json", "poses.json")):
            raise ValueError(f"初始化来源 {src.name} 不存在或缺少风格、动作库文件，请检查安装包")
        files = [src / "style.json", src / "poses.json"] if source == "blank" else list(src.rglob("*"))
        for file in files:
            rel = file.relative_to(src).as_posix()
            if file.is_file():
                with atomic(self.path(rel)) as tmp:
                    tmp.write_bytes(file.read_bytes())
        for name in ("characters", "style", "pose-refs", "output"):
            self.path(name).mkdir(exist_ok=True)

    def style(self):
        style = read_json(self.path("style.json"))
        return dict(style, fields=fields(style))

    def poses(self):
        return read_json(self.path("poses.json"))["poses"]

    def char(self, cid):
        c = read_json(self.path(f"characters/{ident(cid)}.json"))
        if c.get("id") != cid:
            raise ValueError("角色标识与文件名不一致")
        return c

    @locked
    def chars(self):
        return [self.char(p.stem) for p in sorted(self.path("characters").glob("*.json"))]

    @locked
    def new(self, id, name="", origin="", copy_from=None):
        if self.path(f"characters/{ident(id)}.json").exists():
            raise ValueError("这个角色标识已存在")
        c = self.char(copy_from) if copy_from else {"weapon_type": next(iter(self.style().get("weapon_types", {})), "")}
        return self.save_char(dict(c, id=id, name=name or id, origin=origin))

    @locked
    def save_char(self, c):
        style = self.style()
        clean = character(c, style)
        errors = list(binding_errors(clean, style, self.poses()))
        if errors:
            raise ValueError("；".join(errors))
        write_json(self.path(f"characters/{clean['id']}.json"), clean)
        return clean

    def image_path(self, rel, area):
        path = self.path(rel, (area,))
        if path.suffix.lower() not in IMAGES or not path.is_file():
            raise ValueError("找不到参考图片，请重新选择")
        return path

    @locked
    def save_style(self, style):
        validate_style(style)
        for kind in KINDS:
            if style[kind].get("style_ref"):
                self.image_path(style[kind]["style_ref"], "style")
        write_json(self.path("style.json"), style)

    @locked
    def upload(self, data, area="style"):
        if isinstance(data, dict):
            data = data["data"]
        try:
            raw = base64.b64decode(data.split(",")[-1], validate=True)
        except (ValueError, AttributeError):
            raise ValueError("图片编码不正确") from None
        if len(raw) > 8 * 1024 ** 2:
            raise ValueError("每张图片不能超过 8 MB")
        try:
            with Image.open(io.BytesIO(raw)) as im:
                ext = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}[im.format]
                im.verify()
            with Image.open(io.BytesIO(raw)) as im:
                im.load()
        except (KeyError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise ValueError("请上传有效的 PNG、JPEG 或 WebP 图片") from None
        rel = area + "/" + hashlib.sha256(raw).hexdigest() + ext
        with atomic(self.path(rel)) as tmp:
            tmp.write_bytes(raw)
        return rel

    @locked
    def save_poses(self, poses):
        seen = set()
        rows = [dict(p) for p in poses]
        for p in rows:
            pid = ident(p.get("id"))
            if pid in seen or p.get("kind") not in ("real", "q") or p.get("gender") not in ("女", "男", "通用"):
                raise ValueError(f"请检查动作 {pid} 的标识、类型和性别")
            if not p.get("name", "").strip() or not p.get("text", "").strip():
                raise ValueError("请填写动作名和动作文字")
            seen.add(pid)
            if p.get("reference") and not p.get("upload"):
                self.image_path(p["reference"], "pose-refs")
        for c in self.chars():
            for kind in ("real", "q"):
                choose_pose(c, kind, rows)
        for row in rows:
            data = row.pop("upload", None)
            if data:
                row["reference"] = self.upload(data, "pose-refs")
        write_json(self.path("poses.json"), {"poses": rows})
        return rows

    def output(self, cid, tail=""):
        return self.path(f"output/{ident(cid)}" + ("/" + tail if tail else ""))

    def original(self, cid, name):
        version_kind(name)
        return self.image_path(f"output/{ident(cid)}/{name}.png", "output")

    @locked
    def reserve(self, cid, kind):
        """独占创建占位文件，让命令行与网页同时生成也不会重号。"""
        if kind not in KINDS:
            raise ValueError("不支持的生成类型")
        directory = self.output(cid)
        directory.mkdir(parents=True, exist_ok=True)
        used = [0]
        for folder in (directory, self.output(cid, "trash")):
            for file in folder.glob(kind + "_v*"):
                found = re.match(kind + r"_v(\d+)", file.name)
                if found:
                    used.append(int(found[1]))
        n = max(used)
        while True:
            n += 1
            path = self.output(cid, f"{kind}_v{n}.png")
            try:
                path.with_suffix(".reserve").touch(exist_ok=False)
            except FileExistsError:
                continue
            if not path.exists():
                return path
            self.release(path)

    @staticmethod
    @locked
    def release(path):
        path.with_suffix(".reserve").unlink(missing_ok=True)

    def picks(self, cid):
        return read_json(self.output(cid, "pick.json"), {})

    @locked
    def pick(self, cid, kind, name):
        self.char(cid)
        if kind not in KINDS or (name and version_kind(name) != kind):
            raise ValueError("版本与定稿类型不一致")
        if name:
            self.original(cid, name)
        picks = dict(self.picks(cid), **{kind: name or ""})
        write_json(self.output(cid, "pick.json"), picks)
        return picks

    @locked
    def trash(self, cid, name):
        src = self.original(cid, name)
        kind = version_kind(name)
        if self.picks(cid).get(kind) == name:
            self.pick(cid, kind, "")
        dest = self.output(cid, f"trash/{name}_{time.time_ns()}.png")
        dest.parent.mkdir(exist_ok=True)
        os.replace(src, dest)
        if src.with_suffix(".png.json").exists():
            os.replace(src.with_suffix(".png.json"), dest.with_suffix(".png.json"))
        for folder in ("thumbs", "matte"):
            self.output(cid, folder + "/" + src.name).unlink(missing_ok=True)

    @locked
    def thumb(self, path):
        dst = self.output(path.parent.name, "thumbs/" + path.name)
        if dst.exists() and dst.stat().st_mtime_ns >= path.stat().st_mtime_ns:
            with Image.open(dst) as im:
                return dst, im.info.get("alpha") == "1"
        from PIL.PngImagePlugin import PngInfo
        with Image.open(path) as src:
            im = src.convert("RGBA")
        alpha = im.getchannel("A").getextrema()[0] < 250
        im.thumbnail((480, 640), getattr(Image, "Resampling", Image).LANCZOS)
        result = Image.new("RGB", im.size, "#faf8f4")
        if alpha:
            draw = ImageDraw.Draw(result)
            for y in range(0, im.height, 16):
                for x in range(y % 32, im.width, 32):
                    draw.rectangle((x, y, x + 15, y + 15), "#e9e6df")
        result.paste(im, mask=im.getchannel("A"))
        info = PngInfo()
        info.add_itxt("alpha", str(int(alpha)))
        with atomic(dst) as tmp:
            result.save(tmp, "PNG", pnginfo=info)
        return dst, alpha

    @locked
    def version_info(self, path):
        meta = read_json(path.with_suffix(".png.json"), {})
        thumb, alpha = self.thumb(path)
        mtime = path.stat().st_mtime
        return dict(meta, name=path.stem, kind=version_kind(path.stem), n=int(VERSION.fullmatch(path.stem)[2]),
                    file=path.relative_to(self.root).as_posix(), thumb=thumb.relative_to(self.root).as_posix(),
                    mtime=mtime, alpha=alpha, snapshot=meta.get("char_snapshot"),
                    edited=meta.get("prompt_edited", False),
                    created=meta.get("created") or time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)))

    @locked
    def versions(self, cid):
        versions = [self.version_info(self.original(cid, p.stem)) for p in self.output(cid).glob("*.png")
                    if VERSION.fullmatch(p.stem)]
        return sorted(versions, key=lambda v: (v["mtime"], v["n"]), reverse=True)

    @locked
    def signature(self):
        digest = hashlib.sha256()
        for pattern in ("style.json", "poses.json", "characters/*.json", "style/*", "pose-refs/*",
                        "output/*/*.json", "output/*/*.png"):
            for p in sorted(self.root.glob(pattern)):
                s = p.stat()
                digest.update(f"{p.relative_to(self.root)}:{s.st_mtime_ns}:{s.st_size}".encode())
        return digest.hexdigest()[:20]

    @locked
    def make_job(self, cid, kind, model_id=None, pose_id=None, extra="", prompt=None,
                 source=None, mode="new", base=None, edit="", char=None):
        if kind not in KINDS or mode not in ("new", "edit"):
            raise ValueError("生成类型或模式有误")
        c, style, poses = self.char(cid), self.style(), self.poses()
        if char is not None:
            if char.get("id") != cid:
                raise ValueError("草稿的角色标识不一致")
            c = character(char, style)
            errors = list(binding_errors(c, style, poses))
            if errors:
                raise ValueError("；".join(errors))
        sec = style[kind]
        mid = model_id or sec["default_model"]
        config = next((m for m in style["models"] if m["id"] == mid), None)
        if not config or config.get("provider") not in ("mock", "openai"):
            raise ValueError("找不到可用模型，请检查全局风格")
        mock = bool(self.reason) or config["provider"] == "mock"
        refs = []
        if mode == "edit":
            if version_kind(base) != kind or not edit.strip():
                raise ValueError("请指定同类型的底图并填写修改说明")
            path = self.original(cid, base)
            meta = read_json(path.with_suffix(".png.json"), {})
            c = meta.get("char_snapshot") or c
            pose = {k: meta.get("pose_" + k) for k in ("id", "name", "text")}
            auto = build_edit_prompt(c, edit, style, kind)
            refs.append(path.relative_to(self.root).as_posix())
            source, extra = meta.get("source"), ""
        else:
            base, edit = None, ""
            auto, pose = build_prompt(c, kind, style, poses, pose_id, extra)
            if kind == "real":
                source = None
            else:
                picks = self.picks(cid)
                source = source or (kind == "head" and picks.get("q")) or picks.get("real")
                if not source:
                    raise ValueError("请先选定写实立绘或指定参考版本")
                if version_kind(source) not in (("real", "q") if kind == "head" else ("real",)):
                    raise ValueError("参考版本类型不匹配")
                refs.append(self.original(cid, source).relative_to(self.root).as_posix())
            if sec.get("style_ref"):
                self.image_path(sec["style_ref"], "style")
                refs.append(sec["style_ref"])
        final = (prompt or "").strip() or auto
        if not final.strip():
            raise ValueError("提示词不能为空，请检查风格模板")
        pose = pose or {}
        return dict(kind=kind, mode=mode, base=base, edit=edit.strip(), model_id=mid,
                    provider="mock" if mock else "openai", mock=mock,
                    model=config.get("model") or ("mock" if mock else os.getenv("IMAGE_MODEL", "gpt-image-1")),
                    ratio=sec.get("ratio", "1:1" if kind == "head" else "3:4"),
                    pose_id=pose.get("id"), pose_name=pose.get("name"), pose_text=pose.get("text"),
                    extra=extra, prompt=final, prompt_edited=final != auto.strip(),
                    refs=refs, source=source, char_snapshot=c, _model=config, _transparent=sec.get("transparent"))

    def run_job(self, job, out, on_attempt=None):
        start = time.monotonic()
        try:
            refs = [self.image_path(rel, rel.split("/")[0]) for rel in job["refs"]]
            assert all(not Path(r).is_absolute() and self.path(r, ("output", "style")) == p
                       for r, p in zip(job["refs"], refs))
            im, sent, attempts = imagegen.generate(job, out.stem, refs, on_attempt)
            meta = {k: v for k, v in job.items() if not k.startswith("_")}
            meta.update(prompt_sent=sent, attempts=attempts, width=im.width, height=im.height,
                        size=f"{im.width}x{im.height}", created=time.strftime("%Y-%m-%d %H:%M:%S"),
                        seconds=round(time.monotonic() - start, 3))
            with LOCK, atomic(out) as tmp:
                if out.exists():
                    raise ValueError("版本已存在，已中止写入")
                im.save(tmp, "PNG")
                write_json(out.with_suffix(".png.json"), meta)
            return out.stem
        finally:
            self.release(out)
