"""Magazine-style reel: the approved carousel design (engine/carousel.py), in motion.

Every slide is rendered twice in 9:16: with its text (F) and without it (B). The background
drifts with a slow, smooth zoom (sub-pixel, OpenCV), the text layer (F where it differs from B)
rises and fades in, and slides cross-dissolve. Optional music: cuts snap to its beats (librosa).

Usage: python3 engine/mag_reel.py examples/<spec>.json
Spec = a carousel spec plus an optional "reel" block:
  "reel": {"music": "media/music/track.mp3", "music_start": 0, "beat_sync": true,
           "durations": [..], "crossfade": 0.35, "zoom": 0.05, "out": "../out/x_reel.mp4"}
Design rules: DESIGN.md. Never use the legacy overlays in render_reel.py.
"""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import carousel as C  # noqa: E402

FPS = 30
TEXT_KEYS = {"word": "", "title": "", "sub": "", "kicker": None, "line": None, "cta": None, "lines": []}


def ease(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def render_pair(s, base, i, n):
    s = {**s, **s.get("tall", {})}
    f = C.KINDS[s["kind"]](s, base, i, n).convert("RGB")
    stripped = {**s, **{k: v for k, v in TEXT_KEYS.items() if k in s}, "swipe": False}
    b = C.KINDS[s["kind"]](stripped, base, i, n).convert("RGB")
    F = cv2.cvtColor(np.asarray(f), cv2.COLOR_RGB2BGR)
    B = cv2.cvtColor(np.asarray(b), cv2.COLOR_RGB2BGR)
    d = cv2.absdiff(F, B).max(axis=2).astype(np.float32)
    m = np.clip((d - 8) / 40, 0, 1)
    m = cv2.dilate(m, np.ones((3, 3), np.uint8))
    m = cv2.GaussianBlur(m, (5, 5), 0)
    return F, B, m


def zoom(img, s, fx, fy):
    h, w = img.shape[:2]
    cx, cy = fx * w, fy * h
    M = np.float32([[s, 0, cx - s * cx], [0, s, cy - s * cy]])
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def slide_frames(F, B, m, dur, amount, direction, focus, text_rise=46):
    n = int(round(dur * FPS))
    m3 = m[..., None]
    for k in range(n):
        t = k / FPS
        p = t / dur
        s = 1 + amount * (ease(p) if direction == "in" else 1 - ease(p))
        bg = zoom(B, s, *focus).astype(np.float32)
        r = ease((t - 0.12) / 0.5)
        dy = int(round((1 - r) * text_rise))
        Ft, mt = F, m3
        if dy:
            Ft = np.roll(F, dy, axis=0)
            mt = np.roll(m3, dy, axis=0)
        a = mt * r
        yield (bg * (1 - a) + Ft.astype(np.float32) * a).astype(np.uint8)


def beat_durations(music, start, mins, total_hint):
    import librosa
    y, sr = librosa.load(music, offset=start, duration=total_hint + 8, mono=True)
    _, beats = librosa.beat.beat_track(y=y, sr=sr)
    times = librosa.frames_to_time(beats, sr=sr)
    out, t0 = [], 0.0
    for mn in mins:
        nxt = [b for b in times if b >= t0 + mn]
        t1 = nxt[0] if nxt else t0 + mn
        out.append(round(t1 - t0, 3))
        t0 = t1
    return out


def render(spec_path):
    spec_file = Path(spec_path).resolve()
    base = spec_file.parent
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    R = spec.get("reel", {})
    out = (base / R.get("out", spec["out"].rstrip("/") + "_reel.mp4")).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    C.set_format(True)
    slides = spec["slides"]
    n = len(slides)
    xf = R.get("crossfade", 0.35)
    mins = R.get("durations") or [C.reading_time(s) for s in slides]
    music = (base / R["music"]) if R.get("music") else None
    durs = beat_durations(str(music), R.get("music_start", 0), mins, sum(mins)) if music and R.get("beat_sync", True) else mins
    amount = R.get("zoom", 0.05)

    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{C.W}x{C.H}",
           "-r", str(FPS), "-i", "-"]
    total = sum(durs)
    if music:
        cmd += ["-ss", str(R.get("music_start", 0)), "-i", str(music),
                "-af", f"afade=t=in:d=0.4,afade=t=out:st={max(0, total - 1.5):.2f}:d=1.5", "-map", "0:v", "-map", "1:a"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a"]
    cmd += ["-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    tail = []  # extra frames of the previous slide, blended into the start of the next one
    for i, (s, d) in enumerate(zip(slides, durs), start=1):
        F, B, m = render_pair(s, base, i, n)
        focus = tuple(s.get("motion_focus", s.get("focus", (0.5, 0.5))))
        direction = s.get("motion", "in" if i % 2 else "out")
        amt = s.get("motion_amount", amount * (0.6 if s["kind"] == "cover" else 1))
        main = int(round(d * FPS))
        extra = int(round(xf * FPS)) if i < n else 0
        nxt = []
        for k, fr in enumerate(slide_frames(F, B, m, (main + extra) / FPS, amt, direction, focus)):
            if k < len(tail):
                w = (k + 1) / (len(tail) + 1)
                fr = cv2.addWeighted(tail[k], 1 - w, fr, w, 0)
            if k >= main:
                nxt.append(fr)
            else:
                proc.stdin.write(fr.tobytes())
        tail = nxt
    proc.stdin.close()
    proc.wait()
    print(f"done: {out} ({total:.1f}s, cuts {[round(x, 2) for x in durs]})")
    return out


if __name__ == "__main__":
    render(sys.argv[1])
