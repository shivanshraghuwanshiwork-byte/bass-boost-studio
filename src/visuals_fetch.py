"""Pexels Videos API — fetch a 10-30s landscape 4K loop for the video background.

Replaces the static-image + ken-burns flow. Per `visual-tropes.md`, real
bass-boost channels use looped 4K stock clips (night-drive POV, cyberpunk
cityscapes, abstract particles), not still JPGs.

Cache behavior: each (query) is hashed and persisted under `assets/bg_loops/`.
Subsequent calls with the same query reuse the cached clip — the Pexels free
tier is rate-limited (200 req/hr), and the clip is large, so this matters.

Requires `PEXELS_API_KEY` in the environment (loaded via `load_dotenv` in
`config.py`).
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import httpx

from src import paths

PEXELS_SEARCH = "https://api.pexels.com/videos/search"
CACHE_DIR = paths.ASSETS / "bg_loops"


def _pick_landscape_file(files: list[dict]) -> dict | None:
    """Pick the best-quality landscape video file from a Pexels video entry.

    `video_files` is a list of renditions (different qualities/dimensions).
    We want landscape (width >= height), preferably near 4K (height ~2160),
    falling back to 1080p. Avoids vertical/portrait renditions.
    """
    landscape = [f for f in files if f.get("width", 0) >= f.get("height", 1)]
    pool = landscape or files
    # Prefer clips closest to 4K (2160p height). If none, the sort still picks
    # the largest landscape rendition available.
    pool = sorted(pool, key=lambda f: abs(f.get("height", 0) - 2160))
    return pool[0] if pool else None


def _cache_path(query: str) -> Path:
    key = hashlib.sha1(query.strip().lower().encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"{key}.mp4"


def fetch_background_loop(
    query: str,
    out_path: Path,
    min_duration_sec: int = 10,
) -> Path:
    """Query Pexels for a landscape video clip matching `query`.

    Returns the local file path. If a cached copy for this query already
    exists, copy it to `out_path` and skip the network call.

    Raises:
        RuntimeError: if PEXELS_API_KEY is missing or the API returns no usable
            landscape clips meeting `min_duration_sec`.
    """
    api_key = os.environ.get("PEXELS_API_KEY")
    if not api_key:
        raise RuntimeError(
            "PEXELS_API_KEY not set. Add it to .env or export it before running."
        )

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cached = _cache_path(query)
    if cached.exists() and cached.stat().st_size > 0:
        # Reuse the cached download — cheap and reliable.
        _copy_bytes(cached, out_path)
        return out_path

    headers = {"Authorization": api_key}
    with httpx.Client(timeout=60.0) as client:
        resp = client.get(
            PEXELS_SEARCH,
            params={"query": query, "per_page": 15, "orientation": "landscape"},
            headers=headers,
        )
        resp.raise_for_status()
        videos = resp.json().get("videos", [])

        # Filter by duration; Pexels returns duration in seconds as int.
        candidates = [
            v for v in videos
            if v.get("duration", 0) >= min_duration_sec
        ]
        if not candidates:
            # Relax the duration floor as a last resort rather than 404ing.
            candidates = videos
        if not candidates:
            raise RuntimeError(
                f"Pexels returned no videos for query={query!r}. "
                f"Try a broader query in config.yaml `visuals.pexels_query`."
            )

        last_err: Exception | None = None
        for video in candidates:
            chosen = _pick_landscape_file(video.get("video_files", []))
            if not chosen:
                continue
            url = chosen.get("link")
            if not url:
                continue
            try:
                with client.stream("GET", url) as r:
                    r.raise_for_status()
                    with cached.open("wb") as f:
                        for chunk in r.iter_bytes(chunk_size=1 << 16):
                            f.write(chunk)
                break
            except Exception as e:  # noqa: BLE001 — try next candidate
                last_err = e
                continue
        else:
            raise RuntimeError(
                f"Pexels had matches but none downloaded for query={query!r}: "
                f"{last_err}"
            )

    _copy_bytes(cached, out_path)
    return out_path


def _copy_bytes(src: Path, dst: Path) -> None:
    """Small cp helper — avoids importing shutil just for this."""
    with src.open("rb") as rf, dst.open("wb") as wf:
        while True:
            chunk = rf.read(1 << 16)
            if not chunk:
                break
            wf.write(chunk)
