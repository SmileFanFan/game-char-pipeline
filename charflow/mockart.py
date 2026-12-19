"""按角色配色绘制纸本剪影和透明小像。"""
import hashlib
import math
import os
import random
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps

COLORS = dict(item.split("=") for item in """
红=c93b35 朱红=e2482d 赤=b72c29 绯=e45964 绛=8c263f 胭脂=b53657 橙=e67730 橘=f19143
金=d3a047 淡金=f5d88d 黄=ecbc39 杏黄=ffbd66 绿=39845a 青绿=278579 翠=2ca481 碧=47b0a2
青=30858e 靛=34467b 蓝=4276af 天青=72b8c4 紫=84599f 绛紫=74355f 粉=f298ab 桃粉=e97896
白=f8f4e9 银白=e1e6ec 月白=d5e7eb 黑=262733 墨黑=202329 玄=252436 灰=848390 银=b5bfce
褐=80563e 棕=955941 赭=b95634 琥珀=d5822c 玉色=8cd1b5
""".split())
WORDS = re.compile("|".join(sorted(COLORS, key=len, reverse=True)))
INK = (38, 32, 44)
GOLD = (241, 198, 111)
SKIN = (255, 225, 195)
LIGHT = (255, 249, 230)
SAMPLE = getattr(Image, "Resampling", Image)


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def palette(c):
    words = WORDS.findall(c.get("palette", ""))
    if not words:
        words = random.Random(c.get("name") or c["id"]).choice([
            ["青绿", "淡金"], ["绯", "靛"], ["靛", "天青"], ["绛紫", "桃粉"]])
    colors = [ImageColor.getrgb("#" + COLORS[w]) for w in words]
    return colors[0], colors[1] if len(colors) > 1 else GOLD


@lru_cache(None)
def font(size):
    win = Path(os.environ.get("WINDIR", "")) / "Fonts"
    mac = Path("/System/Library/Fonts")
    candidates = [win / s for s in ("msyh.ttc", "simhei.ttf", "simsun.ttc")]
    candidates += [mac / s for s in ("PingFang.ttc", "STHeiti Medium.ttc", "STHeiti Light.ttc")]
    for pattern in ("Noto*CJK*", "wqy*"):
        candidates.extend(Path("/usr/share/fonts").rglob(pattern))
    for path in candidates:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size), True
            except OSError:
                pass
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size), False
    except OSError:
        return ImageFont.load_default(), False


def words(draw, xy, zh, en, size, color, anchor="mm"):
    f, chinese = font(size)
    draw.text(xy, zh if chinese else en, font=f, fill=color, anchor=anchor)


def paper(rng, main, accent):
    paper = Image.new("RGB", (900, 1200), "#f4f1ea")
    for cx, cy, radius, color in [(485, 420, 292, main), (355, 783, 221, main), (624, 590, 142, accent)]:
        cx += rng.randint(-100, 100)
        cy += rng.randint(-85, 85)
        mask = Image.new("L", paper.size)
        d = ImageDraw.Draw(mask)
        for _ in range(95):
            x, y = rng.gauss(cx, radius * .38), rng.gauss(cy, radius * .4)
            r = rng.uniform(.06, .57) * radius
            d.ellipse((x-r, y-r, x+r, y+r), rng.randrange(25, 106))
        paper.paste(color, mask=mask.filter(ImageFilter.GaussianBlur(30)))
    noise = Image.frombytes("L", paper.size, rng.randbytes(900 * 1200))
    paper = Image.blend(paper, noise.convert("RGB"), .034)
    d = ImageDraw.Draw(paper)
    d.ellipse((151, 212, 749, 810), outline="#c7a56e", width=2)
    for _ in range(130):
        x, y, r = rng.randrange(130, 780), rng.randrange(230, 990), rng.uniform(.6, 4)
        d.ellipse((x-r, y-r, x+r, y+r), rng.choice([GOLD, mix(main, LIGHT, .47)]))
    return paper.convert("RGBA")


WEAPON_GROUPS = ("扇", "刀", "剑", "枪矛戈", "弓", "卷书图册", "杖笛箫", "鞭索")


def weapon_kind(c):
    for key in ("weapon_name", "weapon_type"):
        for group in WEAPON_GROUPS:
            if any(word in (c.get(key) or "") for word in group):
                return group[0]
    return "法球"


def draw_weapon(d, weapon, real, accent, main, tilt):
    """以握持点为原点。小像的武器更短、更粗，给脸和头饰留出空间。"""
    x, y = (666, 440) if real else (741, 712)
    sx, sy = (1, 1) if real else (.78, .84)
    ink = 6 if real else 11
    jade = mix(main, LIGHT, .44)

    def point(a, b):
        return (round(2*(x + sx*a - b*tilt)), round(2*(y + sy*b)))

    def stroke(points, color=INK, width=ink):
        d.line([point(*p) for p in points], color, 2*width, joint="curve")

    def shape(points, color):
        d.polygon([point(*p) for p in points], color)
        stroke(points+[points[0]])

    def gem(a, b, r, color, edge=True):
        u, v = point(a, b)
        r = round(2*r*sx)
        d.ellipse((u-r,v-r,u+r,v+r), color, outline=INK if edge else None, width=ink*2)

    def rod(points, width, color=GOLD):
        stroke(points, INK, width+ink*2)
        stroke(points, color, width)

    if weapon == "扇":
        def arc(r):
            return [(r*math.sin(math.radians(a)), -r*math.cos(math.radians(a))) for a in range(-60,61,10)]
        radius = 178 if real else 162
        outer = arc(radius)
        shape(outer+arc(66)[::-1], jade)
        shape(outer+arc(radius-24)[::-1], accent)
        for end in outer[::2]:
            stroke([(0,6), end], INK, 5 if real else 7)
            stroke([(0,6), end], GOLD, 2)
        rod([(0,-55),(0,64)], 9)
    elif weapon == "刀":
        rod([(0,-65),(0,98)], 17)
        shape([(-19,-61),(-27,-146),(-26,-212),(0,-284),(55,-340),
               (35,-260),(31,-191),(46,-112),(24,-60)], LIGHT)
        stroke([(16,-75),(1,-171),(6,-237),(38,-302)], jade, 13)
        rod([(-50,-62),(50,-62)], 11)
    elif weapon == "剑":
        rod([(0,-65),(0,91)], 15)
        shape([(-25,-68),(-24,-277),(0,-360),(24,-277),(25,-68)], LIGHT)
        stroke([(0,-333),(0,-64)], main, 7)
        shape([(-73,-88),(0,-65),(73,-88),(63,-49),(0,-38),(-63,-49)], GOLD)
        gem(0,-62,13,accent)
        gem(0,93,15,GOLD)
    elif weapon == "枪":
        rod([(0,-240),(0,506 if real else 175)], 10 if real else 22)
        w = 29 if real else 58
        shape([(0,-379),(-w,-245),(0,-196),(w,-245)], accent)
        stroke([(0,-344),(0,-221)], LIGHT, 5)
        rod([(-29,-199),(29,-199)], 9)
    elif weapon == "弓":
        length = 288 if real else 246
        arm = [(a, b*length) for a,b in [(132,-1),(121,-.8),(51,-.6),(3,-.24),(0,0),
                                         (3,.24),(51,.6),(121,.8),(132,1)]]
        stroke([arm[0],arm[-1]], INK, 5)
        rod(arm, 14, accent)
        rod([(0,-54),(0,54)], 18)
        for end in (arm[0],arm[-1]):
            gem(*end, 12, GOLD)
    elif weapon == "卷":
        shape([(-129,-187),(114,-206),(132,-47),(-118,-23)], LIGHT)
        for a in range(-78,94,32):
            stroke([(a,-156-a*.09),(a+7,-83-a*.09)], main, 7)
        for a,b in [(-129,-187),(114,-206)]:
            rod([(a,b-25),(a+14,b+187)], 19)
        rod([(0,-40),(0,52)], 9)
    elif weapon == "杖":
        rod([(0,-227),(0,306 if real else 157)], 14)
        shape([(0,-328),(53,-255),(0,-192),(-53,-255)], GOLD)
        gem(0,-258,32,accent)
        gem(-8,-268,10,LIGHT,False)
        for n in range(4):
            gem(0,-151+n*24,5,INK,False)
    elif weapon == "鞭":
        rod([(0,84),(0,-76)], 16)
        curve = [(100*math.sin(t*.13), -77-t*4.2) for t in range(73)]
        rod(curve, 9, accent)
        gem(*curve[-1],14,GOLD)
    else:
        gem(0,-115,87,GOLD)
        gem(0,-115,68,main)
        gem(-16,-133,36,jade,False)
        gem(-29,-149,15,LIGHT,False)
        for a,b in [(-94,-196),(86,-210),(108,-72)]:
            shape([(a,b-21),(a+11,b),(a,b+21),(a-11,b)], accent)


def figure(rng, main, accent, kind, weapon="法球"):
    """在统一坐标中组合多层衣片、发束和饰物，最后缩小抗锯齿。"""
    head = kind == "head"
    real = kind == "real"
    canvas = Image.new("RGBA", (1800, 2400))
    d = ImageDraw.Draw(canvas)
    weight = 6 if real else 13
    dark, light = mix(main, INK, .57), mix(main, LIGHT, .48)
    hair = mix(main, INK, .77)

    def poly(fill, *coords, edge=True):
        pts = [(2*x, 2*y) for x, y in zip(coords[::2], coords[1::2])]
        d.polygon(pts, fill)
        if edge:
            d.line(pts + pts[:1], INK, weight*2, joint="curve")

    def oval(x, y, w, h, color, edge=True):
        d.ellipse(((x-w)*2, (y-h)*2, (x+w)*2, (y+h)*2), color,
                  outline=INK if edge else None, width=weight*2)

    def line(color, width, *coords):
        d.line([2*x for x in coords], color, width*2, joint="curve")

    if real:
        sway = rng.randint(-68, 76)
        poly(hair, 413,205, 512,198, 568,358, 707,428, 795,386, 723,495, 575,519, 402,402)
        poly(accent, 423,334, 267,350, 86,519, 182,397, 102,418, 230,318, edge=False)
        for x, y, step in [(377,1045,-60), (510+sway,1054,68)]:
            poly(INK, x-28,825, x+21,825, x+17,y-31, x+step,y, x-28,y)
            line(GOLD, 6, x-22,931, x+15,925)
        poly(dark, 365,330, 526,313, 517,521, 724+sway,876, 556,913, 424,844, 171,914, 318,690)
        poly(SKIN, 423,247, 487,241, 490,316, 456,378, 391,309, 427,296)
        poly(main, 343,333, 412,295, 454,365, 501,292, 560,321, 506,514, 612+sway,859,
             479,935, 433,743, 334,877, 225,826, 384,522)
        poly(light, 353,339, 407,307, 455,373, 431,413, edge=False)
        poly(dark, 503,303, 531,330, 432,498, 396,502, edge=False)
        poly(accent, 420,530, 481,545, 441,709, 330,843, edge=False)
        line(GOLD, 7, 228,818, 331,866, 432,726, 482,922, 602+sway,853)
        poly(hair, 372,493, 518,473, 522,528, 380,545)
        oval(447,510,26,30,GOLD)
        oval(447,510,11,15,main,False)
        line(GOLD, 4, 446,533, 473,608, 491,621)
        poly(main, 358,330, 314,350, 235,523, 137,678, 302,706, 395,446)
        poly(dark, 314,499, 299,685, 161,672, edge=False)
        line(GOLD, 10, 164,653, 300,676)
        poly(main, 540,323, 587,345, 598,447, 665,406, 681,503, 595,690, 523,532)
        poly(dark, 588,497, 659,436, 593,666, edge=False)
        draw_weapon(d, weapon, True, accent, main, rng.uniform(-.13, .07))
        oval(666,440,26,29,SKIN)
        oval(453,209,66,80,SKIN)
        oval(469,132,49,46,hair)
        poly(hair, 384,200, 392,151, 452,128, 515,156, 537,296, 496,263, 465,195, 409,229, 374,275)
        line(GOLD, 8, 375,142, 551,106)
        oval(507,115,15,15,accent)
        line(INK, 5, 422,238, 439,235)
        line(GOLD, 5, 502,241, 508,299)
    else:
        for x in (345,555):
            oval(x,936,65,109,hair)
            oval(x,993,77,51,dark)
            line(GOLD, 13, x-40,973, x+40,973)
        oval(449,513,333,327,hair)
        poly(main, 311,562, 580,564, 672,884, 462,931, 235,867)
        poly(dark, 576,672, 645,868, 456,915, 280,861, 522,824, edge=False)
        poly(accent, 326,624, 457,742, 552,628, 583,655, 444,791, 301,649)
        oval(450,794,44,46,GOLD)
        if head:
            oval(288,805,165,130,main)
            oval(617,805,165,130,main)
        else:
            poly(main, 300,643, 188,686, 112,838, 271,851, 337,725)
            oval(156,748,55,56,SKIN)
            poly(main, 583,635, 724,681, 780,794, 651,874, 571,762)
        oval(448,368,321,286,hair)
        oval(445,425,285,231,SKIN)
        for x in (315,566):
            oval(x,454,60,79,INK)
            oval(x,468,44,55,main,False)
            oval(x,446,28,48,INK,False)
            oval(x-17,426,19,21,LIGHT,False)
            oval(x+20,493,10,10,LIGHT,False)
            oval(x-28,545,42,13,(242,155,144),False)
        line(INK, 8, 416,543, 440,558, 466,543)
        poly(hair, 149,424, 161,251, 256,149, 411,94, 595,125, 717,232, 740,486,
             662,407, 561,287, 577,362, 462,295, 360,374, 378,298, 244,369, 208,528)
        poly(dark, 217,293, 313,192, 493,148, 361,228, edge=False)
        for s in (-1,1):
            x = 450 + s*239
            poly(accent, x,269, x+s*86,96, x-s*95,179)
            oval(x,258,52,54,GOLD)
            oval(x,259,26,29,main)
            line(GOLD, 9, x,299, x+s*32,521)
            oval(x+s*32,536,20,34,GOLD)
        poly(GOLD, 405,186, 449,104, 493,190, 450,236)
        oval(450,181,18,25,accent,False)
    if kind == "q":
        draw_weapon(d, weapon, False, accent, main, -.035)
        oval(741,712,51,57,SKIN)
    if rng.choice([True, False]):
        canvas = ImageOps.mirror(canvas)
    angle = rng.uniform(-6, 6)
    dx, dy = rng.randint(-48,48), rng.randint(-24,24)
    rotated = canvas.rotate(angle, SAMPLE.BICUBIC, expand=True)
    left, top, right, bottom = rotated.getbbox()
    # 给扇沿、弓梢和枪尖留白，避免随机偏移裁掉武器。
    cx = (canvas.width - rotated.width)//2 + dx
    cy = (canvas.height - rotated.height)//2 + dy
    cx = max(18-left, min(cx, canvas.width-18-right))
    cy = max(18-top, min(cy, canvas.height-18-bottom))
    canvas = rotated.crop((-cx, -cy, canvas.width-cx, canvas.height-cy))
    if head:
        canvas = canvas.crop((56, 0, 1744, 1688))
    return canvas.resize((1024, 1024) if head else (900, 1200), SAMPLE.LANCZOS)


def draw(job, version, refs):
    c = job["char_snapshot"]
    name = c.get("name") or c["id"]
    seed = hashlib.sha256((c["id"] + version + job["prompt"]).encode()).digest()
    rng = random.Random(seed)
    if job["mode"] == "edit":
        with Image.open(refs[0]) as src:
            src = src.convert("RGBA")
        h, s, v = src.convert("RGB").convert("HSV").split()
        delta = rng.choice([-12, -8, 8, 12])
        im = Image.merge("HSV", (h.point(lambda x: (x + delta) % 256), s, v)).convert("RGB")
        width, height = im.size
        d = ImageDraw.Draw(im, "RGBA")
        y = int(height * .78)
        d.rectangle((0, y, width, y + height // 10), (*INK, 172))
        words(d, (width // 2, y + height // 20), "调整：" + job["edit"][:24], "MOCK / EDIT",
              max(10, width // 30), LIGHT)
        im.putalpha(src.getchannel("A"))
        return im

    main, accent = palette(c)
    kind = job["kind"]
    im = figure(rng, main, accent, kind, weapon_kind(c))
    if kind == "real":
        im = Image.alpha_composite(paper(rng, main, accent), im)
        d = ImageDraw.Draw(im)
        words(d, (60, 87), name[:10], "MOCK", min(62, 310 // min(len(name),10)), INK, "lm")
        words(d, (63, 157), "写 实 立 绘", "PORTRAIT", 24, "#a5372b", "lm")
        d.line((60, 193, 197, 193), "#a5372b", 3)
        d.rectangle((754, 950, 824, 1080), outline="#ba3926", width=5)
        words(d, (789, 986), "演", "M", 43, "#ba3926")
        words(d, (789, 1041), "示", "K", 43, "#ba3926")
        d.line((55, 1105, 844, 1105), "#beaa87", 2)
        words(d, (450, 1143), "MOCK 占位图 · 不代表真实出图效果   " + (job["pose_name"] or "")[:18],
              "MOCK / PREVIEW ONLY", 20, INK)
    else:
        words(ImageDraw.Draw(im), (816,1125) if kind == "q" else (936,970), "MOCK", "MOCK", 30, "#a55440")
    w, h = map(int, job["ratio"].split(":"))
    size = (1024,1024) if w == h or kind == "head" else tuple(max(1, round(x*1200/max(w,h))) for x in (w,h))
    return ImageOps.pad(im, size, SAMPLE.LANCZOS, color="#f4f1ea" if kind == "real" else (0,0,0,0))
