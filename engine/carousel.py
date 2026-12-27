"""Editorial carousel renderer (1080x1350) for Botz.

    python engine/carousel.py examples/madeira_carousel.json

Slide kinds:
  cover   - huge display word behind the subject (subject cut out with rembg), kicker, logo
  stat    - huge number behind the subject + one line under it
  photo   - full-bleed photo, small editorial caption bottom-right, slide counter
  end     - darkened photo, white logo, title, details
Every slide gets a warm grade and fine film grain.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent.parent
Image.MAX_IMAGE_PIXELS = None
W, H = 1080, 1350
WHITE = (255, 255, 255, 255)
ORANGE = (232, 119, 34, 255)
F = ROOT / "brand" / "fonts"


def font(name: str, size: int, weight: int | None = None):
    f = ImageFont.truetype(str(F / name), size)
    if weight:
        try:
            f.set_variation_by_axes([weight])
        except Exception:
            pass
    return f


DISPLAY = lambda s: font("Karantina-Bold.ttf", s)
SERIF = lambda s, w=500: font("FrankRuhlLibre.ttf", s, w)
SANS = lambda s, w=500: font("Heebo.ttf", s, w)


def direction(s):
    for ch in s:
        if ch.isalpha():
            return "ltr" if ch.isascii() else "rtl"
    return "ltr"


def text_size(s, f):
    b = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), s, font=f, direction=direction(s))
    return b[2] - b[0], b[3] - b[1], b[0], b[1]


def draw(d, xy, s, f, fill, anchor="ra"):
    d.text(xy, s, font=f, fill=fill, anchor=anchor, direction=direction(s))


def cover_crop(img, focus=(0.5, 0.5), zoom=1.0):
    img = ImageOps.exif_transpose(img)  # phone photos: honor EXIF rotation
    s = max(W / img.width, H / img.height) * zoom
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x = round((img.width - W) * focus[0])
    y = round((img.height - H) * focus[1])
    return img.crop((x, y, x + W, y + H))


def topo(img, seed=3, levels=22, alpha=34):
    """Thin topographic contour lines over a flat background (drawn at 2x, then downscaled for smooth lines)."""
    from skimage.measure import find_contours
    rng = np.random.default_rng(seed)
    f = np.zeros((H // 4, W // 4))
    for _ in range(9):  # a few soft "hills"
        cy, cx = rng.uniform(0, f.shape[0]), rng.uniform(0, f.shape[1])
        r = rng.uniform(40, 140)
        yy, xx = np.mgrid[0:f.shape[0], 0:f.shape[1]]
        f += rng.uniform(0.5, 1.0) * np.exp(-((yy - cy) ** 2 + (xx - cx) ** 2) / (2 * r * r))
    f = np.asarray(Image.fromarray(f.astype(np.float32)).resize((W * 2, H * 2), Image.BICUBIC))
    layer = Image.new("L", (W * 2, H * 2), 0)
    d = ImageDraw.Draw(layer)
    for lv in np.linspace(f.min(), f.max(), levels + 2)[1:-1]:
        for c in find_contours(f, lv):
            d.line([(p[1], p[0]) for p in c[::2]], fill=255, width=3)
    layer = layer.resize((W, H), Image.LANCZOS).point(lambda v: v * alpha // 255)
    over = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    over.putalpha(layer)
    return Image.alpha_composite(img, over)


_MASKS = {}


def people_mask(path):
    """Subject mask of the full photo (cached), downscaled for speed."""
    key = str(path)
    if key not in _MASKS:
        im = Image.open(path).convert("RGB")
        im.thumbnail((900, 900))
        _MASKS[key] = subject_mask(im)
    return _MASKS[key]


def smart_crop(path, focus=(0.5, 0.5), zoom=1.0):
    """Like cover_crop, but slides the window so no person is cut at the left/right edge."""
    img = Image.open(path)
    s_ = max(W / img.width, H / img.height) * zoom
    big_w, big_h = round(img.width * s_), round(img.height * s_)
    m = np.asarray(people_mask(path).resize((big_w, big_h))) > 100
    cols = m.sum(axis=0).astype(float)
    best, best_cost = None, None
    want = round((big_w - W) * focus[0])
    for x in range(0, big_w - W + 1, 8):
        cut = cols[x] + cols[min(x + W - 1, big_w - 1)]
        cost = cut * 50 + abs(x - want)
        if best_cost is None or cost < best_cost:
            best, best_cost = x, cost
    y = round((big_h - H) * focus[1])
    out = img.resize((big_w, big_h), Image.LANCZOS).crop((best, y, best + W, y + H))
    mk = Image.fromarray((m * 255).astype(np.uint8)).crop((best, y, best + W, y + H))
    return out, mk


def scrim(img, box, strength=170):
    """Soft dark patch behind a text block so it reads on any photo."""
    x0, y0, x1, y1 = box
    a = Image.new("L", (W, H), 0)
    ImageDraw.Draw(a).rectangle([x0, y0, x1, y1], fill=strength)
    a = a.filter(ImageFilter.GaussianBlur(70))
    over = Image.new("RGBA", (W, H), (8, 8, 8, 0))
    over.putalpha(a)
    return Image.alpha_composite(img, over)


def grade(img, grain=6.5):
    a = np.asarray(img.convert("RGB")).astype(np.float32)
    a[..., 0] *= 1.04
    a[..., 2] *= 0.95
    a = (a - 128) * 1.06 + 128
    rng = np.random.default_rng(7)
    a += rng.normal(0, grain, a.shape[:2])[..., None]
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).convert("RGBA")


def shade(img, top=0.0, bottom=0.55):
    """Vertical gradient darkening for text legibility."""
    g = np.linspace(top, bottom, H)[:, None] ** 1.6
    a = (np.clip(g, 0, 1) * 255).astype(np.uint8)
    over = Image.new("RGBA", (W, H), (10, 8, 6, 0))
    over.putalpha(Image.fromarray(np.repeat(a, W, axis=1)))
    return Image.alpha_composite(img, over)


_session = None


def subject_mask(img):
    global _session
    from rembg import new_session, remove
    if _session is None:
        _session = new_session("u2net")
    m = remove(img.convert("RGB"), session=_session, only_mask=True)
    return m.filter(ImageFilter.GaussianBlur(1.2))


def logo(variant="white", width=170):
    name = f"logo_{variant}_mark" if variant == "white" and width < 260 else f"logo_{variant}"
    L = Image.open(ROOT / "brand" / f"{name}.png").convert("RGBA")
    return L.resize((width, round(L.height * width / L.width)), Image.LANCZOS)


TALL = False  # 9:16 variant (stories / reels)


def dy():
    return (H - 1350) // 2


def rx():
    return W - (170 if TALL else 64)


def counter(d, i, n):
    if TALL:
        return
    draw(d, (60, 60), f"{i:02d} / {n:02d}", SANS(26, 500), (255, 255, 255, 220), anchor="la")


def caption(d, title, sub):
    x = rx()
    base = 1542 if TALL else H
    d.line([(x - 70, base - 230), (x, base - 230)], fill=ORANGE, width=4)
    draw(d, (x, base - 205), title, SERIF(64, 700), WHITE)
    if sub:
        draw(d, (x, base - 112), sub, SANS(32, 400), (255, 255, 255, 230))


def slide_cover(s, base, i, n, behind=True):
    img = grade(cover_crop(Image.open(base / s["src"]), s.get("focus", (0.5, 0.5)), s.get("zoom", 1.0)))
    img = shade(img, 0.15, s.get("shade", 0.45))
    mask = subject_mask(img) if behind else None
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    big = DISPLAY(s.get("size", 430))
    draw(d, (s.get("x", W / 2), s.get("y", 260) + dy()), s["word"], big, (255, 255, 255, 245), anchor="ma")
    img = Image.alpha_composite(img, layer)
    if mask is not None:  # paste subject back over the word
        img.paste(grade(cover_crop(Image.open(base / s["src"]), s.get("focus", (0.5, 0.5)), s.get("zoom", 1.0))), (0, 0), mask)
    d = ImageDraw.Draw(img)
    if s.get("kicker"):
        draw(d, (W / 2, s.get("kicker_y", 200) + dy()), s["kicker"], SERIF(40, 500), WHITE, anchor="ms")
    if s.get("line"):
        draw(d, (W / 2, s.get("line_y", 1400 if TALL else H - 150)), s["line"], SANS(34, 500), WHITE, anchor="ms")
    if s.get("swipe") and not TALL:
        draw(d, (W - 64, H - 70), "החליקו", SANS(28, 600), (255, 255, 255, 230), anchor="rs")
        tw = text_size("החליקו", SANS(28, 600))[0]
        ax = W - 64 - tw - 16
        d.line([(ax - 46, H - 80), (ax, H - 80)], fill=(255, 255, 255, 230), width=3)
        d.line([(ax - 46, H - 80), (ax - 34, H - 90)], fill=(255, 255, 255, 230), width=3)
        d.line([(ax - 46, H - 80), (ax - 34, H - 70)], fill=(255, 255, 255, 230), width=3)
    if s.get("logo", True):
        L = logo("white", 150)
        img.alpha_composite(L, (rx() - L.width, 230 if TALL else 54))
    counter(d, i, n)
    return img


def slide_photo(s, base, i, n):
    img = grade(cover_crop(Image.open(base / s["src"]), s.get("focus", (0.5, 0.5)), s.get("zoom", 1.0)))
    img = shade(img, 0.0, 0.75)
    base_y = 1542 if TALL else H
    img = scrim(img, (W - 760, base_y - 270, W, base_y - 60), s.get("scrim", 150))
    d = ImageDraw.Draw(img)
    caption(d, s["title"], s.get("sub", ""))
    counter(d, i, n)
    return img


def slide_end(s, base, i, n):
    if s.get("src"):
        img = grade(cover_crop(Image.open(base / s["src"]), s.get("focus", (0.5, 0.5))))
        img = img.filter(ImageFilter.GaussianBlur(3))
        img = Image.alpha_composite(img, Image.new("RGBA", (W, H), (15, 12, 10, 165)))
    else:
        img = grade(Image.new("RGB", (W, H), tuple(s.get("bg", (28, 36, 32)))), grain=0)
        if s.get("topo", True):
            img = topo(img, seed=s.get("seed", 7))
    d = ImageDraw.Draw(img)
    L = logo("white", 330)
    top = 230 + dy()
    img.alpha_composite(L, ((W - L.width) // 2, top))
    y = top + L.height + 90
    draw(d, (W / 2, y), s["title"], DISPLAY(190), ORANGE, anchor="ma")
    y += 210
    for ln in s.get("lines", []):
        draw(d, (W / 2, y), ln, SANS(38, 500), WHITE, anchor="ma")
        y += 62
    if s.get("cta"):
        y += 40
        d.line([(W / 2 - 60, y), (W / 2 + 60, y)], fill=ORANGE, width=3)
        draw(d, (W / 2, y + 40), s["cta"], SERIF(40, 500), WHITE, anchor="ma")
    counter(d, i, n)
    return img


KINDS = {"cover": slide_cover, "photo": slide_photo, "end": slide_end}


# ---------- maps -------------------------------------------------------------
import math


def _smooth(pts, it=3):
    for _ in range(it):
        out = []
        for a, b in zip(pts, pts[1:] + pts[:1]):
            out += [(0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]),
                    (0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1])]
        pts = out
    return pts


def _projector(ring, box):
    lat0 = sum(c[1] for c in ring) / len(ring)
    k = math.cos(math.radians(lat0))
    xs = [c[0] * k for c in ring]; ys = [-c[1] for c in ring]
    x0, y0, x1, y1 = box
    sc = min((x1 - x0) / (max(xs) - min(xs)), (y1 - y0) / (max(ys) - min(ys)))
    ox = x0 + ((x1 - x0) - (max(xs) - min(xs)) * sc) / 2
    oy = y0 + ((y1 - y0) - (max(ys) - min(ys)) * sc) / 2
    return lambda lon, lat: (ox + (lon * k - min(xs)) * sc, oy + (-lat - min(ys)) * sc)


def draw_map(img, geo, box, pins, active=None, line=(255, 255, 255, 235), width=4, labels=True, route=True):
    """Island outline + numbered day pins (+ dashed line through them in day order)."""
    ring = json.loads((ROOT / "brand" / geo).read_text())[0]
    P = _projector(ring, box)
    d = ImageDraw.Draw(img)
    pts = _smooth([P(*c) for c in ring])
    d.line(pts + pts[:1], fill=line, width=width, joint="curve")
    xy = [P(p["lon"], p["lat"]) for p in pins]
    if route:
        for (ax, ay), (bx, by) in zip(xy, xy[1:]):
            n = int(math.hypot(bx - ax, by - ay) // 14)
            for t in range(0, n, 2):
                f0, f1 = t / n, (t + 1) / n
                d.line([(ax + (bx - ax) * f0, ay + (by - ay) * f0), (ax + (bx - ax) * f1, ay + (by - ay) * f1)],
                       fill=(255, 255, 255, 170), width=max(2, width - 1))
    r = 12 + width * 4
    for p, (x, y) in zip(pins, xy):
        on = active is None or p.get("id") == active
        fill = ORANGE if on else (255, 255, 255, 120)
        if p.get("base"):
            d.rounded_rectangle([x - r * 0.6, y - r * 0.6, x + r * 0.6, y + r * 0.6], radius=4, fill=(255, 255, 255, 235))
        else:
            d.ellipse([x - r, y - r, x + r, y + r], fill=fill, outline=(255, 255, 255, 255), width=3)
            if p.get("num"):
                d.text((x, y + 1), str(p["num"]), font=SANS(int(r * 1.1), 800), fill=WHITE, anchor="mm")
        if labels and p.get("label") and on:
            side = p.get("side", "l")
            f = SANS(int(r * 0.9), 600)
            pos = {"l": ((x - r - 12, y), "rm"), "r": ((x + r + 12, y), "lm"),
                   "t": ((x, y - r - 10), "md"), "b": ((x, y + r + 10), "ma")}[side]
            b = d.textbbox(pos[0], p["label"], font=f, anchor=pos[1], direction=direction(p["label"]))
            d.rounded_rectangle([b[0] - 12, b[1] - 8, b[2] + 12, b[3] + 8], radius=12, fill=(20, 22, 20, 235))
            draw(d, pos[0], p["label"], f, WHITE, anchor=pos[1])
    return img


def stat_row(d, stats, y, right):
    """Big numbers with small labels, laid out right to left."""
    x = right
    for st in stats:
        big, small = st
        f = DISPLAY(130)
        w = text_size(big, f)[0]
        draw(d, (x, y), big, f, WHITE, anchor="ra")
        draw(d, (x, y + 150), small, SANS(28, 500), (255, 255, 255, 220), anchor="ra")
        x -= max(w, text_size(small, SANS(28, 500))[0]) + 70


def slide_map(s, base, i, n):
    img = grade(Image.new("RGB", (W, H), tuple(s.get("bg", (28, 36, 32)))), grain=0)
    if s.get("topo", True):
        img = topo(img, seed=s.get("seed", 3))
    top = 150 + dy()
    d = ImageDraw.Draw(img)
    draw(d, (rx(), top), s["kicker"], SERIF(40, 500), WHITE, anchor="ra")
    draw(d, (rx(), top + 60), s["word"], DISPLAY(260), WHITE, anchor="ra")
    draw_map(img, s["geo"], (110, top + 400, W - 110, top + 1000), s["pins"], width=5, route=s.get("route", False))
    d = ImageDraw.Draw(img)
    if s.get("line"):
        draw(d, (W / 2, top + 1060), s["line"], SANS(32, 500), (255, 255, 255, 230), anchor="ma")
    L = logo("white", 150)
    img.alpha_composite(L, (64 if not TALL else 120, 54 + (176 if TALL else 0)))
    counter(d, i, n) if TALL else None
    return img


def slide_day(s, base, i, n):
    photo, mk = smart_crop(base / s["src"], s.get("focus", (0.5, 0.5)), s.get("zoom", 1.0))
    img = grade(photo)
    img = shade(img, 0.0, 0.6)
    base_y = 1542 if TALL else H
    m = np.asarray(mk) > 100
    band = m[base_y - 600:base_y - 120]
    right_busy, left_busy = band[:, W // 2:].sum(), band[:, :W // 2].sum()
    left_side = s.get("side") == "left" or (s.get("side") is None and right_busy > left_busy * 1.6)
    img = scrim(img, (0, base_y - 620, W, base_y - 80) if True else None, 150)
    d = ImageDraw.Draw(img)
    # mini map inset, top-left
    mx, my = 50, 50 + (180 if TALL else 0)
    inset = Image.new("RGBA", (380, 240), (0, 0, 0, 0))
    ImageDraw.Draw(inset).rounded_rectangle([0, 0, 379, 239], radius=22, fill=(22, 20, 18, 225))
    only = [p for p in s["pins"] if p.get("id") == s["active"]]
    draw_map(inset, s["geo"], (24, 24, 356, 216), only, active=s["active"], width=3, labels=False, route=False)
    img.alpha_composite(inset, (mx, my))
    d = ImageDraw.Draw(img)
    chip = s["chip"]
    cw = text_size(chip, SANS(30, 700))[0] + 40
    if left_side:
        x, anc = (64 if not TALL else 90), "la"
        d.rounded_rectangle([x, base_y - 560, x + cw, base_y - 510], radius=25, fill=ORANGE)
        draw(d, (x + cw / 2, base_y - 535), chip, SANS(30, 700), WHITE, anchor="mm")
    else:
        x, anc = rx(), "ra"
        d.rounded_rectangle([x - cw, base_y - 560, x, base_y - 510], radius=25, fill=ORANGE)
        draw(d, (x - cw / 2, base_y - 535), chip, SANS(30, 700), WHITE, anchor="mm")
    draw(d, (x, base_y - 480), s["title"], SERIF(66, 700), WHITE, anchor=anc)
    if s.get("sub"):
        draw(d, (x, base_y - 395), s["sub"], SANS(32, 400), (255, 255, 255, 235), anchor=anc)
    if s.get("stats"):
        if left_side:
            tot = sum(max(text_size(b, DISPLAY(130))[0], text_size(sm, SANS(28, 500))[0]) + 70 for b, sm in s["stats"]) - 70
            stat_row(d, s["stats"], base_y - 330, x + tot)
        else:
            stat_row(d, s["stats"], base_y - 330, x)
    if not TALL:
        draw(d, (W - 60, 60), f"{i:02d} / {n:02d}", SANS(26, 500), (255, 255, 255, 220), anchor="ra")
    return img


KINDS.update({"map": slide_map, "day": slide_day})


def reading_time(sl):
    """Seconds a slide stays on screen: time to see the photo plus time to read its words."""
    words = " ".join(str(sl.get(k, "")) for k in ("word", "kicker", "line", "title", "sub")) + " ".join(sl.get("lines", []))
    n = len(words.split())
    base = {"cover": 2.4, "end": 3.0}.get(sl["kind"], 1.5)
    return round(base + 0.26 * n, 1)


def set_format(tall):
    global W, H, TALL
    TALL = tall
    W, H = (1080, 1920) if tall else (1080, 1350)


def render(spec_path):
    """Renders the whole package: carousel 4:5, tall 9:16 frames, story picks and a reel."""
    spec_file = Path(spec_path).resolve()
    base = spec_file.parent
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    root = (base / spec["out"]).resolve()
    set_format(False)
    render_set(spec, base, root / "carousel")
    set_format(True)
    tall = render_set(spec, base, root / "tall")
    set_format(False)
    story_dir = root / "stories"
    story_dir.mkdir(parents=True, exist_ok=True)
    for k, idx in enumerate(spec.get("stories", [1, 2, len(spec["slides"])]), start=1):
        Image.open(tall[idx - 1]).save(story_dir / f"story_{k}.jpg", quality=92)
    durs = spec.get("reel_durations") or [reading_time(sl) for sl in spec["slides"]]
    reel = {"out": str(root / "reel.mp4"),
            "clips": [{"type": "photo", "src": str(p), "dur": d, "zoom": "in" if k % 2 == 0 else "out",
                       "amount": 0.06} for k, (p, d) in enumerate(zip(tall, durs))],
            "overlays": [], "crossfade": spec.get("crossfade", 0.6)}
    (root / "reel.json").write_text(json.dumps(reel, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.path.insert(0, str(Path(__file__).parent))
    import render_reel
    render_reel.render(str(root / "reel.json"))
    print("package:", root)


def render_set(spec, base, out):
    out.mkdir(parents=True, exist_ok=True)
    n = len(spec["slides"])
    paths = []
    for i, s in enumerate(spec["slides"], start=1):
        s = {**s, **s.get("tall", {})} if TALL else s
        img = KINDS[s["kind"]](s, base, i, n).convert("RGB")
        p = out / f"{i:02d}.jpg"
        img.save(p, quality=92)
        paths.append(p)
    tw, th = 216, round(216 * H / W)
    sheet = Image.new("RGB", (5 * tw, 2 * th), "white")
    for k, p in enumerate(paths):
        t = Image.open(p).resize((tw, th))
        sheet.paste(t, ((k % 5) * tw, (k // 5) * th))
    sheet.save(out / "sheet.jpg", quality=90)
    return paths


if __name__ == "__main__":
    render(sys.argv[1])
