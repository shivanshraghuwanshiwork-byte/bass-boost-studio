"""Thumbnail composer — extract a frame from the finished video, tint it,
and overlay a short thumbnail title.

We use the finished video as the thumbnail source so the thumbnail matches
the visual vibe of the clip. `frame_at_sec` is tuned to land somewhere past
the intro card.

The title drawn here is `meta.thumbnail_title` (2-4 words, per
`thumbnail-formulas.md`), NOT the full SEO title — a 9-word SEO title is
unreadable at 120x68 px in the YouTube sidebar.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.config import Config


def _probe_duration(path: Path) -> float:
    import subprocess as sp
    r = sp.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip() or 0.0)


def _extract_frame(video_path: Path, sec: int, out: Path) -> None:
    # If the requested seek is past the clip length (e.g. 30s seek on a 15s
    # preview), fall back to the clip midpoint so the thumbnail step never
    # silently produces zero frames.
    target = float(sec)
    dur = _probe_duration(video_path)
    if dur and target >= dur:
        target = max(0.0, dur / 2)
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-ss", f"{target:.2f}", "-i", str(video_path),
            "-frames:v", "1", "-q:v", "2",
            str(out),
        ],
        check=True,
    )


def _wrap_to_fit(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    words = text.split()
    lines, current = [], ""
    for w in words:
        trial = f"{current} {w}".strip()
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = w
    if current:
        lines.append(current)
    return lines


def build(cfg: Config, video_path: Path, title: str, out_path: Path) -> Path:
    work_frame = out_path.with_suffix(".raw.jpg")
    _extract_frame(video_path, cfg.thumbnail.frame_at_sec, work_frame)

    img = Image.open(work_frame).convert("RGB")
    img = img.resize((1280, 720), Image.Resampling.LANCZOS)

    # Punch up contrast + blur for readability.
    blurred = img.filter(ImageFilter.GaussianBlur(radius=2))
    img = Image.blend(img, blurred, 0.3)

    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    # Darken bottom half behind title.
    draw.rectangle([(0, 300), (1280, 720)], fill=(0, 0, 0, 140))

    font = ImageFont.truetype(cfg.thumbnail.title_font, cfg.thumbnail.title_size)
    lines = _wrap_to_fit(draw, title.upper(), font, max_width=1180)

    # Stack lines bottom-up.
    line_h = cfg.thumbnail.title_size + 10
    total_h = line_h * len(lines)
    start_y = 720 - 60 - total_h

    accent = _hex_to_rgb(cfg.thumbnail.accent_color)
    for i, line in enumerate(lines):
        y = start_y + i * line_h
        x = (1280 - int(draw.textlength(line, font=font))) // 2
        # Stroke for legibility
        draw.text((x, y), line, font=font, fill="white", stroke_width=4, stroke_fill="black")
        # Accent underline on the last line.
        if i == len(lines) - 1:
            w = int(draw.textlength(line, font=font))
            draw.rectangle([(x, y + line_h - 6), (x + w, y + line_h - 2)], fill=accent)

    final = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    final.save(out_path, "JPEG", quality=92)
    work_frame.unlink(missing_ok=True)
    return out_path


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
