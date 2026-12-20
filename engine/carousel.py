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
    s = max(W / img.width, H / img.height) * zoom
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x = round((img.width - W) * focus[0])
    y = round((img.height - H) * focus[1])
    return img.crop((x, y, x + W, y + H))


def grade(img):
    a = np.asarray(img.convert("RGB")).astype(np.float32)
    a[..., 0] *= 1.04
    a[..., 2] *= 0.95
    a = (a - 128) * 1.06 + 128
    rng = np.random.default_rng(7)
    a += rng.normal(0, 6.5, a.shape[:2])[..., None]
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
    L = Image.open(ROOT / "brand" / f"logo_{variant}.png").convert("RGBA")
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
        draw(d, (W / 2, (1400 if TALL else H - 150)), s["line"], SANS(34, 500), WHITE, anchor="ms")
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
    d = ImageDraw.Draw(img)
    caption(d, s["title"], s.get("sub", ""))
    counter(d, i, n)
    return img


def slide_end(s, base, i, n):
    img = grade(cover_crop(Image.open(base / s["src"]), s.get("focus", (0.5, 0.5))))
    img = img.filter(ImageFilter.GaussianBlur(3))
    img = Image.alpha_composite(img, Image.new("RGBA", (W, H), (15, 12, 10, 165)))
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
