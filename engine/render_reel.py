"""Render a 1080x1920 reel from a JSON spec.

    python engine/render_reel.py examples/madeira_photos.json

Spec (paths are relative to the spec file):
{
  "out": "out/madeira.mp4",
  "clips": [
    {"type": "photo", "src": "p0.jpg", "dur": 1.6, "zoom": "in", "focus_y": 0.4},
    {"type": "video", "src": "trip.mp4", "start": 8.0, "end": 10.0, "zoom": 0.12, "focus_y": 0.29}
  ],
  "overlays": [
    {"kind": "headline", "lines": [{"text": "POV:", "accent": true}, {"text": "..."}],
     "start": 0.2, "end": 5.9, "y": 200, "anim": "slide"},
    {"kind": "card", "text": "...", "highlight": false, "start": 0.8, "end": 8.1, "y": 880, "anim": "slide"},
    {"kind": "emoji", "char": "🤩", "start": 6.25, "end": 8.1, "x": 10, "y": 1180, "anim": "drop"},
    {"kind": "endcard", "title": "איטליה", "subtitle": "...", "start": 8.7, "y": 250, "anim": "rise"}
  ],
  "audio": {"src": "music.mp3", "start": 0}      # or {"from_video": 0} or omitted for silence
}
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import overlays as ov  # noqa: E402

Image.MAX_IMAGE_PIXELS = None
W, H = ov.W, ov.BRAND["video"]["height"]
FPS = ov.BRAND["video"]["fps"]
SAFE = ov.SAFE
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p"]


def run(cmd: list[str]) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *cmd], check=True)


def cover(img: Image.Image, focus_y: float) -> Image.Image:
    """Scale to cover 1080x1920 and crop, keeping `focus_y` (0=top, 1=bottom) in frame."""
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x = (img.width - W) // 2
    y = round((img.height - H) * focus_y)
    return img.crop((x, y, x + W, y + H))


def zoom_filter(amount: float, dur: float, direction: str) -> str:
    p = f"t/{dur}" if direction == "in" else f"(1-t/{dur})"
    return (f"scale=w='trunc({W}*(1+{amount}*{p})/2)*2':h=-2:eval=frame,"
            f"crop={W}:{H}:x='(iw-{W})/2':y='(ih-{H})/2',setsar=1")


def render_clip(c: dict, base: Path, i: int, work: Path) -> Path:
    out = work / f"seg{i:02d}.mp4"
    fy = c.get("focus_y", 0.5)
    if c["type"] == "photo":
        dur = c["dur"]
        still = work / f"still{i:02d}.jpg"
        cover(Image.open(base / c["src"]).convert("RGB"), fy).save(still, quality=95)
        zf = zoom_filter(c.get("amount", 0.10), dur, c.get("zoom", "in"))
        run(["-loop", "1", "-t", str(dur), "-i", str(still), "-vf", f"{zf},fps={FPS}", "-an", *ENC, str(out)])
    else:
        dur = c["end"] - c["start"]
        fit = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
               f"crop={W}:{H}:x='(iw-{W})/2':y='(ih-{H})*{fy}',setsar=1")
        vf = fit + ("," + zoom_filter(c["zoom"], dur, "in") if c.get("zoom") else "")
        run(["-ss", str(c["start"]), "-t", str(dur), "-i", str(base / c["src"]),
             "-vf", f"{vf},fps={FPS}", "-an", *ENC, str(out)])
    return out


def anim_xy(o: dict) -> tuple[str, str]:
    x, y, st = o.get("x", 0), o.get("y", 0), o["start"]
    a = o.get("anim", "slide")
    if a == "slide":
        return f"'{x}+max(0,90-(t-{st})*360)'", str(y)
    if a == "drop":
        return str(x), f"'{y}+max(0,300-(t-{st})*2000)'"
    if a == "rise":
        return str(x), f"'{y}+max(0,80-(t-{st})*200)'"
    return str(x), str(y)


def check_safe_zone(o: dict, img: Image.Image) -> list[str]:
    bbox = img.getbbox()
    if not bbox:
        return []
    y0, y1 = o.get("y", 0) + bbox[1], o.get("y", 0) + bbox[3]
    x1 = o.get("x", 0) + bbox[2]
    name = o.get("text") or o.get("title") or o["kind"]
    issues = []
    if y1 > SAFE["bottom"]:
        issues.append(f"'{name}' ends at y={y1}, below the safe line {SAFE['bottom']}")
    if y0 < SAFE["top"] - 60 and o["kind"] != "endcard":
        issues.append(f"'{name}' starts at y={y0}, above the safe top {SAFE['top']}")
    if x1 > W - SAFE["right_margin"] + 110:
        issues.append(f"'{name}' reaches x={x1}, into the right-side buttons")
    return issues


def render(spec_path: str) -> Path:
    spec_file = Path(spec_path).resolve()
    base = spec_file.parent
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    out = (base / spec["out"]).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="reel_"))
    try:
        segs = [render_clip(c, base, i, work) for i, c in enumerate(spec["clips"])]
        total = sum(c["dur"] if c["type"] == "photo" else c["end"] - c["start"] for c in spec["clips"])
        xf = spec.get("crossfade", 0)
        if xf and len(segs) > 1:
            # soft dissolve between clips; each transition shortens the total by xf
            durs = [c["dur"] if c["type"] == "photo" else c["end"] - c["start"] for c in spec["clips"]]
            ins, chain, last, t = [], [], "0:v", 0.0
            for s_ in segs:
                ins += ["-i", str(s_)]
            for k in range(1, len(segs)):
                t += durs[k - 1] - xf
                lab = f"x{k}"
                chain.append(f"[{last}][{k}:v]xfade=transition=fade:duration={xf}:offset={t:.3f}[{lab}]")
                last = lab
            total = sum(durs) - xf * (len(segs) - 1)
            run([*ins, "-filter_complex", ";".join(chain), "-map", f"[{last}]", *ENC, str(work / "base.mp4")])
        else:
            (work / "list.txt").write_text("".join(f"file '{s}'\n" for s in segs))
            run(["-f", "concat", "-safe", "0", "-i", str(work / "list.txt"), "-c", "copy", str(work / "base.mp4")])

        inputs, chains, warnings = ["-i", str(work / "base.mp4")], [], []
        last = "0:v"
        for k, o in enumerate(spec.get("overlays", []), start=1):
            img = ov.build(o)
            warnings += check_safe_zone(o, img)
            png = work / f"ov{k:02d}.png"
            img.save(png)
            inputs += ["-loop", "1", "-i", str(png)]
            st, en = o["start"], o.get("end", total)
            fades = f"fade=in:st={st}:d=0.25:alpha=1"
            if en < total:
                fades += f",fade=out:st={en}:d=0.3:alpha=1"
            x, y = anim_xy(o)
            chains.append(f"[{k}:v]format=rgba,{fades}[o{k}]")
            chains.append(f"[{last}][o{k}]overlay=x={x}:y={y}:enable='between(t,{st},{en + 0.3})'"
                          + (":shortest=1" if k == 1 else "") + f"[v{k}]")
            last = f"v{k}"

        audio = spec.get("audio")
        amap = []
        n = len(spec.get("overlays", [])) + 1
        if audio and "src" in audio:
            inputs += ["-ss", str(audio.get("start", 0)), "-i", str(base / audio["src"])]
            amap = [f"{n}:a"]
        elif audio and "from_video" in audio:
            c = spec["clips"][audio["from_video"]]
            inputs += ["-ss", str(c["start"]), "-i", str(base / c["src"])]
            amap = [f"{n}:a"]
        if amap:
            chains.append(f"[{amap[0]}]atrim=0:{total},asetpts=PTS-STARTPTS,"
                          f"afade=t=out:st={max(0, total - 1.2)}:d=1.2[aout]")
            amaps = ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
        else:
            inputs += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
            amaps = ["-map", f"{n}:a", "-c:a", "aac", "-b:a", "128k"]

        graph = ";".join(chains) if chains else "[0:v]null[v0]"
        vout = f"[{last}]" if chains else "[v0]"
        run([*inputs, "-filter_complex", graph, "-map", vout, *amaps,
             "-t", f"{total:.2f}", *ENC, "-movflags", "+faststart", str(out)])
        for w in warnings:
            print("SAFE-ZONE WARNING:", w)
        print(f"done: {out} ({total:.1f}s)")
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    render(sys.argv[1])
