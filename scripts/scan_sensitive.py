"""扫描发布包中的敏感信息，按需无损移除图片的文本和来源元数据。"""
import argparse
import json
import os
import re
import sys
import zlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", "workspace", "__pycache__", ".venv", "node_modules"}
ALLOW = set("api.openai.com github.com 127.0.0.1 localhost example.com opensource.org claude.com "
            "docs.claude.com code.claude.com developers.openai.com platform.openai.com".split())
KEYS = [
    ("接口密钥", r"sk-[\w-]{16,}"),
    ("授权令牌", r"\bBearer\s+([\w.+/=-]{12,})"),
    ("凭据赋值", r"""(?:api[_-]?key|token|secret)\b["']?\s*[:=]\s*["']?([a-z0-9_/+.~=-]{12,})"""),
    ("令牌", r"eyJ[\w-]{5,}\.[\w-]{6,}\.[\w-]{5,}"),
    ("代码托管令牌", r"(?:gh[pousr]_|github_pat_)[\w]{16,}"),
    ("消息令牌", r"xox[baprs]-[\w-]{10,}"),
    ("云访问密钥", r"(?:AKIA|ASIA)[A-Z0-9]{16}"),
    ("私钥块", r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
]
RULES = [(label, re.compile(pattern, re.I)) for label, pattern in KEYS + [
    ("网络地址", r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d)"),
    ("邮箱", r"[a-z0-9_.+-]+@[a-z0-9.-]+\.[a-z]{2,}"),
    ("绝对路径", r"""(?:(?<![a-z0-9])[a-z]:[\\/]+|/(?:Users|home)/[^/\s]+|\\[U]sers\\)[^\s<>"']*"""),
    ("远程配置", r"^\s*(?:IdentityFile\b|Host\s+[^=\s]+)|\.ssh[\\/]|(?:^|\s)ssh\s+[\w.-]+@[\w.-]+"),
    ("外部网址", r"""https?://[a-z0-9_:%.\[\]@-]+"""),
]]
SECRET = {label for label, _ in KEYS}


def scan_line(line, deny):
    for label, pattern in RULES:
        for m in pattern.finditer(line):
            value = m.group(1) if m.lastindex else m.group()
            if label == "网络地址" and (value in ("127.0.0.1", "0.0.0.0") or
                                    any(int(x) > 255 for x in value.split("."))):
                continue
            if label == "邮箱" and (value.lower().startswith("noreply@") or
                                 value.lower().endswith(("@example.com", "@example.org"))):
                continue
            if label == "外部网址":
                try:
                    address = urlsplit(value.rstrip("."))
                    if address.hostname in ALLOW:
                        continue
                    value = address.hostname or "网址格式异常"
                except ValueError:
                    value = "网址格式异常"
                yield "warn", label, value
            else:
                yield "error", label, value[:4]+"****" if label in SECRET else value[:100]
    folded = line.casefold()
    for word in deny:
        if word.casefold() in folded:
            yield "error", "本地禁用词", word


def png_text(kind, data):
    if kind == b"zTXt":
        key, payload = data.split(b"\0", 1)
        return key + b"\n" + inflate(payload[1:])
    if kind == b"iTXt":
        key, payload = data.split(b"\0", 1)
        lang, translated, value = payload[2:].split(b"\0", 2)
        return b"\n".join((key, lang, translated, inflate(value) if payload[0] else value))
    return data


def inflate(payload):
    decoder = zlib.decompressobj()
    result = decoder.decompress(payload, 16*1024**2)
    if not decoder.eof:
        raise ValueError
    return result


def chunks(raw):
    """保留原始压缩像素、透明度和动画数据，移除指定的元数据段。"""
    meta = []
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        pos, out = 8, bytearray(raw[:8])
        while pos < len(raw):
            size = int.from_bytes(raw[pos:pos+4], "big")
            key = raw[pos+4:pos+8]
            end = pos + 12 + size
            if end > len(raw):
                raise ValueError
            if key in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"caBX"):
                meta.append((key.decode(), png_text(key, raw[pos+8:end-4])))
            else:
                out.extend(raw[pos:end])
            pos = end
    elif raw[:2] == b"\xff\xd8":
        pos, out = 2, bytearray(raw[:2])
        while pos < len(raw):
            if raw[pos] != 255:
                raise ValueError
            if raw[pos+1] in (218,217):
                out.extend(raw[pos:])
                break
            if raw[pos+1] == 255:
                out.append(255)
                pos += 1
                continue
            end = pos+2+int.from_bytes(raw[pos+2:pos+4], "big")
            if not pos+4 <= end <= len(raw):
                raise ValueError
            if raw[pos+1] in (225,237,254):
                data = raw[pos+4:end]
                meta.append(("EXIF" if data.startswith(b"Exif") else "XMP/注释", data))
            else:
                out.extend(raw[pos:end])
            pos = end
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        pos, out = 12, bytearray(raw[:12])
        while pos < len(raw):
            key = raw[pos:pos+4]
            size = int.from_bytes(raw[pos+4:pos+8], "little")
            end = pos+8+size+size%2
            if end > len(raw):
                raise ValueError
            if key in (b"EXIF", b"XMP "):
                meta.append((key.decode().strip(), raw[pos+8:pos+8+size]))
            else:
                block = bytearray(raw[pos:end])
                if key == b"VP8X":
                    block[8] &= ~12
                out.extend(block)
            pos = end
        out[4:8] = (len(out)-8).to_bytes(4, "little")
    else:
        raise ValueError
    return meta, bytes(out)


def replace_image(path, raw):
    from PIL import Image
    with NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as temp:
        dst = Path(temp.name)
    try:
        dst.write_bytes(raw)
        with Image.open(path) as src, Image.open(dst) as cleaned:
            if src.size != cleaned.size or getattr(src, "n_frames", 1) != getattr(cleaned, "n_frames", 1):
                raise ValueError
            for i in range(getattr(src, "n_frames", 1)):
                src.seek(i)
                cleaned.seek(i)
                if src.convert("RGBA").tobytes() != cleaned.convert("RGBA").tobytes():
                    raise ValueError
        os.replace(dst, path)
    finally:
        dst.unlink(missing_ok=True)


def scan(root, deny=(), strip=False):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError("待扫描目录不存在")
    results = []
    removed = []

    def report(line, level, rule, snippet):
        results.append(dict(file=display, line=line, level=level, rule=rule, snippet=snippet))

    def check(text, origin=""):
        for n, line in enumerate(text.splitlines(), 1):
            for level, rule, snippet in scan_line(line, deny):
                report(n, level, origin + rule, snippet)

    def fail(exc):
        raise exc

    for folder, dirs, files in os.walk(root, onerror=fail):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and (Path(folder)/d).resolve() == Path(folder)/d)
        for name in sorted(files):
            path = Path(folder)/name
            rel = path.relative_to(root).as_posix()
            display = rel
            for rule, pattern in RULES[:len(KEYS)]:
                display = pattern.sub(lambda m: m[0][:4]+"****", display)
            check(rel, "文件名 · ")
            if path.is_symlink() or path.resolve() != path:
                report(0, "warn", "链接文件", "未跟随链接")
                continue
            try:
                raw = path.read_bytes()
                if path.suffix.lower() in (".png", ".jpeg", ".jpg", ".webp"):
                    meta, cleaned = chunks(raw)
                    if meta and strip:
                        replace_image(path, cleaned)
                        removed.append(display)
                        continue
                    for kind, data in meta:
                        report(0, "warn", "图片元数据", kind+"，建议移除")
                        check(data.replace(b"\0", b" ").decode("utf-8", "replace"), kind+" · ")
                elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                    check(raw.decode("utf-16"))
                elif b"\0" not in raw[:8192]:
                    try:
                        check(raw.decode("utf-8-sig"))
                    except UnicodeDecodeError:
                        if path.suffix.lower() in (".txt", ".md", ".py", ".json", ".bat", ".csv"):
                            check(raw.decode("gb18030", "replace"))
            except (ValueError, IndexError, OSError, zlib.error, ImportError):
                report(0, "error", "文件处理失败", "请检查格式、权限和图片依赖")
    return dict(error=sum(r["level"]=="error" for r in results), warn=sum(r["level"]=="warn" for r in results),
                findings=results, stripped=removed)


class ChineseParser(argparse.ArgumentParser):
    def format_help(self):
        return super().format_help().replace("usage:", "用法：")

    def error(self, message):
        self.exit(2, "参数有误，请使用 --help 查看帮助。\n")


def main():
    parser = ChineseParser(description="扫描发布包中的敏感内容", add_help=False)
    parser._positionals.title = "参数"
    parser._optionals.title = "选项"
    parser.add_argument("-h", "--help", action="help", help="显示帮助并退出")
    parser.add_argument("path", nargs="?", type=Path, default=ROOT, help="待扫描的目录")
    parser.add_argument("--deny-file", type=Path, default=os.getenv("SCAN_DENY_FILE") or None, help="外部禁用词表")
    parser.add_argument("--json", action="store_true", help="输出机器可读的结果")
    parser.add_argument("--strip-images", action="store_true", help="原地清除图片元数据后扫描")
    args = parser.parse_args()
    deny_file = args.deny_file or ROOT.parent/"scan-denylist.local.txt"
    try:
        lines = deny_file.read_text(encoding="utf-8-sig").splitlines() if args.deny_file or deny_file.exists() else []
        deny = [w.strip() for w in lines if w.strip() and not w.lstrip().startswith("#")]
        report = scan(args.path, deny, args.strip_images)
    except (OSError, ValueError):
        message = "无法读取目录或禁用词表，请检查路径、编码和权限"
        print(json.dumps({"error": 1, "message": message}, ensure_ascii=False) if args.json else message)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        previous = None
        for item in report["findings"]:
            if previous != item["file"]:
                print(item["file"])
                previous = item["file"]
            print("  第 {line} 行 [{level}] {rule}　{snippet}".format(**item))
        print("扫描完成，错误（error）{error}，警告（warn）{warn}，已清理图片".format(**report), len(report["stripped"]))
    return int(bool(report["error"]))


if __name__ == "__main__":
    sys.exit(main())
