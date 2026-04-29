"""One-shot: pre-generate a small library of reusable Veo background loops.

Run ONCE per channel. After this succeeds, `assets/veo_loops/` holds 3-5 mp4
clips and every future mix can random-pick one with zero per-mix Veo cost.

Usage:
    pip install -e ".[veo]"
    export GEMINI_API_KEY=...
    python -m scripts.veo_prep

Estimated one-time cost at Veo 2 pricing (~$0.40/s * 8s * 5 prompts) ~= $16.
Re-running is idempotent — cached prompts do NOT re-bill.

The prompts below are opinionated starter set for the bass-boost / car-music
genre (see ~/.claude/skills/bass-boost-video-production/references/visual-tropes.md).
Edit PROMPTS to fit your channel's vibe before running.
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

from src import paths
from src.visuals_veo import generate_background_loop

LOOPS_DIR = paths.ASSETS / "veo_loops"

# (filename, prompt) — filename is stable so artwork / thumbnails can reference.
# Keep prompts concrete: camera motion, time-of-day, lighting, seamless-loop,
# and negative constraints (no text, no people, no logos) all matter.
PROMPTS: list[tuple[str, str]] = [
    (
        "cyberpunk_city.mp4",
        "cinematic cyberpunk Tokyo alley at night, neon signs reflecting on wet asphalt, "
        "slow dolly forward, atmospheric fog, shallow depth of field, seamless loop, "
        "no text, no people, no logos, 4k, 16:9",
    ),
    (
        "anime_night_drive.mp4",
        "anime-style POV night drive on an empty highway, neon city lights in the "
        "distance, rain on the windshield, soft bokeh streetlights, slow forward motion, "
        "seamless loop, no text, no people visible, no logos, 4k, 16:9",
    ),
    (
        "sunset_highway.mp4",
        "cinematic aerial drone shot over a coastal highway at golden hour, warm "
        "orange and pink sky, long shadows, slow forward tracking, film grain, "
        "seamless loop, no text, no people, no logos, 4k, 16:9",
    ),
    (
        "neon_club.mp4",
        "abstract neon club interior, slow-pulsing magenta and cyan lights, volumetric "
        "haze, mirror-ball reflections, slow rotating camera, seamless loop, no text, "
        "no people, no logos, 4k, 16:9",
    ),
    (
        "abstract_particles.mp4",
        "abstract glowing particles drifting through black space, deep blue and purple "
        "palette, subtle lens flares, slow camera drift, minimalist, seamless loop, "
        "no text, no people, no logos, 4k, 16:9",
    ),
]


def main() -> int:
    LOOPS_DIR.mkdir(parents=True, exist_ok=True)
    print(f"[veo_prep] Generating {len(PROMPTS)} loops into {LOOPS_DIR}")
    print("[veo_prep] Cached prompts will NOT re-bill. Safe to re-run.")

    failures: list[tuple[str, Exception]] = []
    for filename, prompt in PROMPTS:
        out = LOOPS_DIR / filename
        if out.exists() and out.stat().st_size > 0:
            print(f"  [skip] {filename} already exists")
            continue
        print(f"  [gen]  {filename} ...")
        try:
            generate_background_loop(prompt=prompt, out_path=out, duration_sec=8)
            print(f"  [ok]   {filename} -> {out}")
        except Exception as e:  # noqa: BLE001 — report and continue; partial success is useful
            traceback.print_exc()
            failures.append((filename, e))

    if failures:
        print(f"\n[veo_prep] {len(failures)} failure(s):", file=sys.stderr)
        for name, err in failures:
            print(f"  - {name}: {err}", file=sys.stderr)
        return 1

    print(f"\n[veo_prep] Done. {len(PROMPTS)} loops ready in {LOOPS_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
