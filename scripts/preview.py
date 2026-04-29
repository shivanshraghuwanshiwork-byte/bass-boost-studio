"""Render a 15-second preview of the current config.

Picks one track, boosts a 15s slice, and renders the visual — useful for
iterating on config tweaks without waiting for a full 60-minute mix render.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from rich import print as rprint

from src import library, paths
from src.boost import boost_track
from src.config import load_config
from src.mix import Chapter
from src.thumbnail import build as build_thumbnail
from src.visuals_fetch import fetch_background_loop
from src.visuals_manual import pick_manual_loop
from src.drops import detect_drop_regions
from src.sub_synth import SubSynthConfig, detect_kicks
from src.visualize import build_visual


def main() -> None:
    paths.ensure_dirs()
    cfg = load_config()

    pool = list(library.iter_library(cfg.discovery.sources))
    if not pool:
        rprint("[red]library is empty — run scripts/discover_refresh.py first[/red]")
        return
    track = pool[0]
    rprint(f"[cyan]preview[/cyan] {track.display}")

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        trimmed = work / f"trim{track.path.suffix}"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-t", "15",
             "-i", str(track.path), "-c", "copy", str(trimmed)],
            check=True,
        )
        boosted = work / "boosted.mp3"
        boost_track(trimmed, boosted, cfg.boost)

        if cfg.visuals.source == "manual":
            bg_loop = pick_manual_loop(
                work / "bg_loop.mp4",
                bucket=cfg.visuals.manual_bucket,
            )
            rprint(f"  manual loop: {bg_loop.name}")
        else:
            bg_loop = fetch_background_loop(
                cfg.visuals.pexels_query,
                work / "bg_loop.mp4",
                min_duration_sec=cfg.visuals.min_clip_duration_sec,
            )

        chapters = [Chapter(0.0, 15.0, track)]
        video = paths.OUTPUT / "preview.mp4"

        kick_times: list[float] = []
        if cfg.titles.kick_pulse.enabled:
            kick_cfg = SubSynthConfig(
                freq_hz=cfg.boost.sub_synth_freq_hz,
                gain_db=cfg.boost.sub_synth_gain_db,
                detect_threshold_db=cfg.boost.sub_synth_detect_threshold_db,
            )
            kick_times = detect_kicks(boosted, kick_cfg)
            rprint(f"  kick_pulse: {len(kick_times)} kicks detected")

        drop_regions = []
        if cfg.titles.drop_pulse.enabled:
            drop_regions = detect_drop_regions(boosted)
            rprint(f"  drop_pulse: {len(drop_regions)} drops detected")

        build_visual(
            cfg=cfg,
            audio_path=boosted,
            chapters=chapters,
            video_title="Bass Boost Studio — Preview",
            bg_video_path=bg_loop,
            out_path=video,
            kick_times=kick_times,
            drop_regions=drop_regions,
        )
        thumb = paths.OUTPUT / "preview_thumbnail.jpg"
        build_thumbnail(cfg, video, "PREVIEW", thumb)
        rprint(f"[green]wrote[/green] {video}\n[green]wrote[/green] {thumb}")


if __name__ == "__main__":
    main()
