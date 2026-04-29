"""Orchestrator: library -> mix -> visualize -> metadata -> thumbnail -> queue."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from rich import print as rprint

from src import paths
from src.config import load_config
from src.drops import detect_drop_regions
from src.metadata import generate as generate_metadata
from src.mix import build_mix
from src.review import queue as queue_entry
from src.sub_synth import SubSynthConfig, detect_kicks
from src.thumbnail import build as build_thumbnail
from src.visuals_fetch import fetch_background_loop
from src.visuals_manual import pick_manual_loop
from src.visualize import build_visual


def run_once() -> None:
    paths.ensure_dirs()
    cfg = load_config()
    rprint(f"[bold cyan]channel[/bold cyan] {cfg.channel.name} — mode={cfg.video.mode}")

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        rprint("[cyan]1/5[/cyan] building boosted mix...")
        audio, chapters = build_mix(cfg, work)
        rprint(f"  mix duration: {chapters[-1].end_sec:.1f}s across {len(chapters)} track(s)")

        rprint("[cyan]2/5[/cyan] generating metadata via Claude...")
        meta = generate_metadata(cfg, chapters)
        rprint(f"  title: {meta.title}")
        rprint(f"  thumbnail_title: {meta.thumbnail_title}")

        rprint("[cyan]3/5[/cyan] picking background loop + rendering video...")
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

        # Detect kicks + drops on the FINAL boosted mix for beat-synced visuals.
        kick_times: list[float] = []
        if cfg.titles.kick_pulse.enabled:
            kick_cfg = SubSynthConfig(
                freq_hz=cfg.boost.sub_synth_freq_hz,
                gain_db=cfg.boost.sub_synth_gain_db,
                detect_threshold_db=cfg.boost.sub_synth_detect_threshold_db,
            )
            kick_times = detect_kicks(audio, kick_cfg)
            rprint(f"  kick_pulse: {len(kick_times)} kicks detected")

        drop_regions = []
        if cfg.titles.drop_pulse.enabled:
            drop_regions = detect_drop_regions(audio)
            rprint(f"  drop_pulse: {len(drop_regions)} drops detected")

        video = work / "video.mp4"
        build_visual(
            cfg=cfg,
            audio_path=audio,
            chapters=chapters,
            video_title=meta.title,
            bg_video_path=bg_loop,
            out_path=video,
            kick_times=kick_times,
            drop_regions=drop_regions,
        )

        rprint("[cyan]4/5[/cyan] composing thumbnail...")
        thumb = work / "thumbnail.jpg"
        build_thumbnail(cfg, video, meta.thumbnail_title, thumb)

        rprint("[cyan]5/5[/cyan] queueing...")
        tracklist = [
            {
                "start_sec": c.start_sec,
                "end_sec": c.end_sec,
                "title": c.track.title,
                "artist": c.track.artist,
                "license": c.track.license.license,
                "source": c.track.license.source,
            }
            for c in chapters
        ]

        if cfg.pipeline.mode == "approve":
            entry = queue_entry(video, thumb, meta, tracklist)
            rprint(f"[green]queued[/green] {entry}")
        else:
            dest = paths.OUTPUT / f"{cfg.pipeline.output_prefix}_{_timestamp()}"
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(video, dest / "video.mp4")
            shutil.copy2(thumb, dest / "thumbnail.jpg")
            (dest / "title.txt").write_text(meta.title)
            (dest / "description.txt").write_text(meta.description)
            (dest / "tags.txt").write_text(", ".join(meta.tags))
            rprint(f"[green]wrote[/green] {dest}")


def _timestamp() -> str:
    from datetime import datetime
    return datetime.utcnow().strftime("%Y%m%d_%H%M%S")


if __name__ == "__main__":
    run_once()
