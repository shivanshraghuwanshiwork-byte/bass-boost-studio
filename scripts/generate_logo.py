"""Generate a generic vinyl-disk channel logo PNG for the center overlay.

Renders a 512x512 PNG with transparent background at
`assets/channel_logo.png`. Mimics the reference channel style (concentric
rings + center dot) but stays brand-neutral so we can swap later.

Run once:
    python -m scripts.generate_logo
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from src import paths

OUT = paths.ROOT / "assets" / "channel_logo.png"
SIZE = 512
CENTER = SIZE // 2


def _arc(draw, radius, width, start_deg, end_deg, color):
    """Draw an arc on the circle of `radius`."""
    box = [
        CENTER - radius, CENTER - radius,
        CENTER + radius, CENTER + radius,
    ]
    draw.arc(box, start=start_deg, end=end_deg, fill=color, width=width)


def main() -> None:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    white = (255, 255, 255, 255)
    white_faded = (255, 255, 255, 200)

    # Outer heavy ring
    _arc(draw, radius=240, width=10, start_deg=0, end_deg=360, color=white)

    # Second ring — mostly complete, small gap
    _arc(draw, radius=200, width=4, start_deg=10, end_deg=350, color=white_faded)

    # Third ring — broken into 4 arcs (vinyl aesthetic)
    for start in (0, 90, 180, 270):
        _arc(draw, radius=170, width=3, start_deg=start + 5, end_deg=start + 80, color=white_faded)

    # Inner ring — very thin
    _arc(draw, radius=130, width=2, start_deg=20, end_deg=340, color=white_faded)

    # Tiny decorative dots on the third-ring radius
    for angle_deg in (45, 135, 225, 315):
        import math
        rad = math.radians(angle_deg)
        dx = CENTER + int(170 * math.cos(rad))
        dy = CENTER + int(170 * math.sin(rad))
        draw.ellipse([dx - 4, dy - 4, dx + 4, dy + 4], fill=white)

    # Solid white center disk
    draw.ellipse([CENTER - 70, CENTER - 70, CENTER + 70, CENTER + 70], fill=white)

    # Black pinhole at the very center (vinyl spindle)
    draw.ellipse([CENTER - 8, CENTER - 8, CENTER + 8, CENTER + 8], fill=(0, 0, 0, 255))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, "PNG")
    print(f"wrote {OUT} ({SIZE}x{SIZE})")


if __name__ == "__main__":
    main()
