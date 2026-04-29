"""Manual-loops visual source.

Picks a random .mp4 from `assets/manual_loops/` (optionally filtered by
filename prefix / bucket) and copies it into place for the visualize step.
Mirrors the `fetch_background_loop(...) -> Path` interface of
`visuals_fetch.py` so `main.py` can swap between sources without special
casing.

Rationale: user-generated Gemini/Veo clips are higher brand value than
Pexels stock, and reuse is free after the one-time generation cost.
"""
from __future__ import annotations

import random
import shutil
from pathlib import Path

from src import paths

LOOPS_DIR = paths.ASSETS / "manual_loops"


def pick_manual_loop(
    out_path: Path,
    bucket: str = "",
    seed: int | None = None,
) -> Path:
    """Copy a random `assets/manual_loops/*.mp4` to out_path and return it.

    If `bucket` is non-empty, restricts to files starting with `<bucket>_`
    (e.g. "cyberpunk" matches cyberpunk_01_neon_alley.mp4).
    If no matches, falls back to any mp4 in the folder.
    Raises FileNotFoundError if the folder has no mp4s at all.
    """
    candidates = sorted(LOOPS_DIR.glob("*.mp4"))
    if not candidates:
        raise FileNotFoundError(
            f"No mp4 loops in {LOOPS_DIR}. Drop files there or switch "
            f"`visuals.source` to 'pexels' in config.yaml."
        )

    filtered = [p for p in candidates if bucket and p.name.startswith(f"{bucket}_")]
    pool = filtered if filtered else candidates

    rng = random.Random(seed)
    chosen = rng.choice(pool)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(chosen, out_path)
    return out_path
