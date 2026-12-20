"""Brand overlays (PNG layers) for Botz reels.

Each function returns a transparent RGBA image that is `width` px wide.
The renderer places it at x=0 and the spec's y.
Hebrew is shaped by Pillow's raqm layout, so no bidi reordering is applied here.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BRAND = json.loads((ROOT / "brand" / "brand.json").read_text(encoding="utf-8"))
W = BRAND["video"]["width"]
SAFE = BRAND["video"]["safe_zone"]
ACCENT = tuple(BRAND["colors"]["accent"]) + (255,)
DARK = tuple(BRAND["colors"]["dark"]) + (255,)
WHITE = (255, 255, 255, 255)


@lru_cache(maxsize=None)
def font(size: int, weight: int = 800) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(ROOT / BRAND["fonts"]["main"]), size)
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    return f


def direction(s: str) -> str:
    """'ltr' when the first letter is Latin (e.g. 'POV:'), otherwise 'rtl'."""
    for ch in s:
        if ch.isalpha():
            return "ltr" if ch.isascii() else "rtl"
    return "rtl"


def measure(d: ImageDraw.ImageDraw, s: str, f) -> tuple[int, int, int]:
    b = d.textbbox((0, 0), s, font=f, direction=direction(s))
    return b[2] - b[0], b[3] - b[1], b[1]


def draw_text(d, xy, s, f, fill):
    d.text(xy, s, font=f, fill=fill, direction=direction(s))


def _check(d, x, y, s, color, width=12):
    d.line([(x, y + s * 0.55), (x + s * 0.38, y + s * 0.9), (x + s, y + s * 0.1)],
           fill=color, width=width, joint="curve")


def headline(lines: list[dict]) -> Image.Image:
    """Stacked right-aligned boxes. lines: [{"text": "POV:", "accent": true}, {"text": "..."}]"""
    img = Image.new("RGBA", (W, 140 * len(lines) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    y = 10
    right = W - SAFE["right_margin"] + 100  # headline may sit closer to the edge than cards
    for ln in lines:
        f = font(ln.get("size", 92), 900)
        w, h, off = measure(d, ln["text"], f)
        x = right - 22 - w
        d.rectangle([x - 22, y + off - 12, right, y + off + h + 16], fill=ACCENT if ln.get("accent") else DARK)
        draw_text(d, (x, y), ln["text"], f, WHITE)
        y += h + 44
    return img


def card(text: str, highlight: bool = False, check: bool = True) -> Image.Image:
    """A to-do style card spanning the safe width, with an optional drawn checkmark."""
    img = Image.new("RGBA", (W, 130), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = font(52 if highlight else 62, 800)
    bg, fg = (ACCENT, WHITE) if highlight else ((255, 255, 255, 235), DARK)
    x0, x1 = 80, W - SAFE["right_margin"]
    d.rounded_rectangle([x0, 8, x1, 120], radius=22, fill=bg)
    w, h, off = measure(d, text, f)
    draw_text(d, (x1 - 40 - w, 64 - off - h / 2), text, f, fg)
    if check:
        _check(d, x0 + 40, 36, 56, fg if highlight else ACCENT)
    return img


def label(text: str, accent: bool = False, size: int = 64) -> Image.Image:
    """A single caption box, right-aligned inside the safe zone."""
    img = Image.new("RGBA", (W, size * 2 + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = font(size, 800)
    w, h, off = measure(d, text, f)
    right = W - SAFE["right_margin"]
    x = right - 26 - w
    d.rounded_rectangle([x - 26, 10, right, 10 + h + 44], radius=18, fill=ACCENT if accent else DARK)
    draw_text(d, (x, 10 + 22 - off), text, f, WHITE)
    return img


def emoji(char: str, size: int = 260, rotate: float = -12) -> Image.Image:
    f = ImageFont.truetype(BRAND["fonts"]["emoji"], 109)  # Noto Color Emoji only renders at 109
    img = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((10, 10), char, font=f, embedded_color=True)
    return img.resize((size, size), Image.LANCZOS).rotate(rotate, expand=True)


def endcard(title: str, subtitle: str = "", site: str | None = None) -> Image.Image:
    """Dark panel: logo on a white badge, destination title, sub-line, site."""
    site = BRAND["site"] if site is None else site
    img = Image.new("RGBA", (W, 420), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([70, 0, W - 70, 400], radius=36, fill=DARK[:3] + (225,))
    logo = Image.open(ROOT / BRAND["logo"]).convert("RGBA")
    lw = 250
    logo = logo.resize((lw, int(logo.height * lw / logo.width)), Image.LANCZOS)
    bx, by = 100, (400 - logo.height - 40) // 2
    d.rounded_rectangle([bx, by, bx + lw + 40, by + logo.height + 40], radius=24, fill=WHITE)
    img.alpha_composite(logo, (bx + 20, by + 20))
    cx = (bx + lw + 40 + W - 70) / 2
    rows = [(title, font(100, 900), 40, ACCENT)]
    if subtitle:
        rows.append((subtitle, font(44 if len(subtitle) < 34 else 36, 600), 185, WHITE))
    if site:
        rows.append((site, font(40, 700), 285, WHITE))
    for s, f, y, c in rows:
        w, h, off = measure(d, s, f)
        draw_text(d, (cx - w / 2, y), s, f, c)
    return img


BUILDERS = {
    "headline": lambda o: headline(o["lines"]),
    "card": lambda o: card(o["text"], o.get("highlight", False), o.get("check", True)),
    "label": lambda o: label(o["text"], o.get("accent", False), o.get("size", 64)),
    "emoji": lambda o: emoji(o["char"], o.get("size", 260), o.get("rotate", -12)),
    "endcard": lambda o: endcard(o["title"], o.get("subtitle", ""), o.get("site")),
}


def build(o: dict) -> Image.Image:
    return BUILDERS[o["kind"]](o)
