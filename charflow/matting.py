"""透明图直通、纯色底连通抠图及可选的本地分割模型。"""
import os
import subprocess
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

if __package__:
    from .core import atomic, LOCK
else:
    from core import atomic, LOCK

SERIAL = threading.Lock()


@lru_cache(None)
def available():
    try:
        import rembg
        return True
    except (ImportError, OSError, SystemExit):
        return False


def engine():
    value = os.getenv("MATTE_ENGINE", "auto")
    if value not in ("color", "rembg", "auto"):
        raise ValueError("MATTE_ENGINE 只能选 auto、rembg 或 color")
    if value == "auto":
        return "rembg" if os.getenv("MATTE_PYTHON") or available() else "color"
    return value


def border_color(rgb):
    w, h = rgb.size
    n = max(1, round(min(w,h) * .02))
    mask = Image.new("L", rgb.size, 255)
    if min(w,h) > 2*n:
        ImageDraw.Draw(mask).rectangle((n,n,w-n-1,h-n-1), 0)
    from PIL import ImageStat
    return tuple(ImageStat.Stat(rgb, mask).median)


def decontaminate(rgb, alpha, bg):
    """由混合色反推边缘前景色，只修改半透明像素。"""
    im = rgb.convert("RGBA")
    im.putalpha(alpha)
    edges = alpha.point(lambda a: 255 if 10 < a < 250 else 0)
    pixels = im.load()
    for i, flag in enumerate(edges.tobytes()):
        if flag:
            xy = (i % im.width, i // im.width)
            sample = pixels[xy]
            a = sample[3]
            pixels[xy] = tuple(max(0, min(255, round((c*255 - b*(255-a))/a)))
                               for c, b in zip(sample, bg)) + (a,)
    return im


def color(rgb):
    bg = border_color(rgb)
    r, g, b = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg)).split()
    distance = ImageChops.lighter(r, ImageChops.lighter(g, b))
    mask = distance.point(lambda v: 0 if v <= 36 else 255)
    # 外扩一圈连通四边。封闭在衣物内部的同色像素不会被填充。
    padded = ImageOps.expand(mask, 1, fill=0)
    ImageDraw.floodfill(padded, (0,0), 128)
    alpha = ImageOps.crop(padded, 1).point(lambda v: 0 if v == 128 else 255)
    alpha = alpha.filter(ImageFilter.GaussianBlur(.85))
    return decontaminate(rgb, alpha, bg)


@lru_cache(1)
def session(model):
    import rembg
    return rembg.new_session(model)


def remove(rgb):
    if not available():
        raise ValueError("未安装可用的 rembg，请安装抠图依赖或改用 color")
    import rembg
    result = rembg.remove(rgb, session=session(os.getenv("MATTE_MODEL", "isnet-anime")))
    return decontaminate(rgb, result.getchannel("A"), border_color(rgb))


def matte(src, dst):
    src, dst = Path(src), Path(dst)
    start = time.monotonic()
    with SERIAL:
        with LOCK, Image.open(src) as source:
            im = source.convert("RGBA")
            stamp = src.stat().st_mtime_ns
        transparent = im.getchannel("A").getextrema()[0] < 250
        selected = "already-transparent" if transparent else engine()
        if not dst.exists() or dst.stat().st_mtime_ns < stamp:
            with atomic(dst) as tmp:
                if transparent:
                    if source.format == "PNG":
                        tmp.write_bytes(src.read_bytes())
                    else:
                        im.save(tmp, "PNG")
                elif selected == "rembg" and os.getenv("MATTE_PYTHON"):
                    command = [os.environ["MATTE_PYTHON"], str(Path(__file__).resolve()), "--worker", str(src), str(tmp)]
                    if subprocess.run(command, capture_output=True).returncode:
                        raise ValueError("抠图子进程失败，请检查解释器、依赖和模型")
                else:
                    operation = color if selected == "color" else remove
                    operation(im.convert("RGB")).save(tmp, "PNG")
                if not src.exists() or src.stat().st_mtime_ns != stamp:
                    raise ValueError("原图已经变化，请重新抠图")
        rel = dst.relative_to(dst.parents[3]).as_posix() if dst.parent.name == "matte" and len(dst.parents) >= 4 else dst.name
        return dict(file=rel, engine=selected, seconds=round(time.monotonic() - start, 3))


if __name__ == "__main__" and sys.argv[1:2] == ["--worker"]:
    with Image.open(sys.argv[2]) as source:
        with atomic(sys.argv[3]) as temp:
            remove(source.convert("RGB")).save(temp, "PNG")
