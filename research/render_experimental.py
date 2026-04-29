"""Render a short preview using `experimental_pipeline.yaml` params.

Loads the experimental yaml, constructs an in-memory `Boost` config (NOT
touching the on-disk `config.yaml`), boosts one library track, muxes against
a background loop, writes to `research/previews/exp_<timestamp>.mp4`.

Use to A/B experimental params against the main pipeline without risking
the production config.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import yaml
from rich import print as rprint

from src import library, paths
from src.boost import boost_track
from src.config import Boost, load_config
from src.mix import Chapter
from src.thumbnail import build as build_thumbnail
from src.visuals_fetch import fetch_background_loop
from src.visualize import build_visual

HERE = Path(__file__).parent
EXPERIMENTAL_YAML = HERE / "experimental_pipeline.yaml"
PREVIEWS = HERE / "previews"
PREVIEWS.mkdir(exist_ok=True)


def _experimental_boost() -> Boost:
    raw = yaml.safe_load(EXPERIMENTAL_YAML.read_text())
    return Boost(**raw["boost"])


def _pick_track(cfg, name: str | None):
    pool = list(library.iter_library(cfg.discovery.sources))
    if not pool:
        raise RuntimeError("library empty — run scripts/discover_refresh first")
    if name:
        for t in pool:
            if name.lower() in t.display.lower():
                return t
        rprint(f"[yellow]track '{name}' not found, falling back to first[/yellow]")
    return pool[0]


def main() -> None:
    paths.ensure_dirs()
    cfg = load_config()                  # main config (for paths, visuals, etc.)
    exp_boost = _experimental_boost()    # override: just the boost chain
    raw = yaml.safe_load(EXPERIMENTAL_YAML.read_text())
    render_cfg = raw.get("render", {})
    duration = int(render_cfg.get("duration_sec", 30))
    track_name = render_cfg.get("track_name")
    # Optional: override which manual-loops bucket to draw the background from.
    # Useful for A/B'ing visual pairings (e.g. "train" vibe vs "car_pov" vibe)
    # without touching ../config.yaml.
    manual_bucket_override = render_cfg.get("manual_bucket")
    if manual_bucket_override is not None:
        cfg.visuals.manual_bucket = manual_bucket_override

    track = _pick_track(cfg, track_name)
    rprint(f"[cyan]experimental render[/cyan] {track.display} ({duration}s, bucket={cfg.visuals.manual_bucket or 'any'})")

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    out_video = PREVIEWS / f"exp_{ts}.mp4"

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        # Trim the source to `duration` seconds so we can iterate fast.
        trimmed = work / f"trim{track.path.suffix}"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-t", str(duration),
             "-i", str(track.path), "-c", "copy", str(trimmed)],
            check=True,
        )

        # Boost with EXPERIMENTAL params.
        boosted = work / "boosted.mp3"
        boost_track(trimmed, boosted, exp_boost)

        # Fetch bg loop per main config.
        bg_loop = fetch_background_loop(
            cfg.visuals.pexels_query,
            work / "bg_loop.mp4",
            min_duration_sec=cfg.visuals.min_clip_duration_sec,
        )

        chapters = [Chapter(0.0, float(duration), track)]
        build_visual(
            cfg=cfg,
            audio_path=boosted,
            chapters=chapters,
            video_title=f"EXPERIMENTAL — {ts}",
            bg_video_path=bg_loop,
            out_path=out_video,
        )
        # Copy a plain mp3 alongside for audio-only A/B.
        shutil.copy2(boosted, out_video.with_suffix(".mp3"))

    rprint(f"[green]wrote[/green] {out_video}")
    rprint(f"[green]wrote[/green] {out_video.with_suffix('.mp3')}")
    rprint(f"[dim]listen/compare, then edit experimental_pipeline.yaml and re-run[/dim]")


if __name__ == "__main__":
    main()
