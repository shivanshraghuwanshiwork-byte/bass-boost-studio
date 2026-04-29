"""A/B test the boost chain on a vocal song (not EDM).

EDM/trap has low vocal content, so bass+vocal-dip interactions are hard to
hear. This script renders two 60-second previews of a cached vocal song
(default: Faded) — one with the main-config boost, one with the experimental
boost — so the user can hear which chain handles vocals better.

Source audio: research/samples/auto_learn/<song>/original.mp3 (already
downloaded by auto_learn). Copyrighted — these mp4s stay in output/ as A/B
tests; do NOT upload.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml
from rich import print as rprint

from src import paths
from src.boost import boost_track
from src.config import Boost, load_config
from src.library import License, Track
from src.mix import Chapter
from src.visuals_fetch import fetch_background_loop
from src.visualize import build_visual

HERE = Path(__file__).parent
EXPERIMENTAL_YAML = HERE / "experimental_pipeline.yaml"

# Default to Faded — clear vocals + clean mid-range, good stress test.
DEFAULT_SONG = HERE / "samples" / "auto_learn" / "faded" / "original.mp3"
CLIP_START_SEC = 30       # skip intro
CLIP_DURATION_SEC = 60


def _fake_track(mp3_path: Path) -> Track:
    """Wrap an arbitrary mp3 as a Track for the visualize pipeline."""
    return Track(
        path=mp3_path,
        title="Faded",
        artist="Alan Walker",
        genre="Dance",
        duration_sec=float(CLIP_DURATION_SEC),
        license=License(
            source="research_cache",
            license="research_only_do_not_upload",
            attribution_required=False,
            attribution_text="(A/B research clip — not for distribution)",
        ),
    )


def render_variant(
    *,
    label: str,
    boost_cfg: Boost,
    source_mp3: Path,
    out_mp4: Path,
    cfg,
) -> None:
    rprint(f"[cyan]{label}[/cyan] boost.low_shelf={boost_cfg.low_shelf_gain_db} "
           f"sub_synth={boost_cfg.sub_synth_gain_db} "
           f"mid_scoop={boost_cfg.mid_scoop_gain_db}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        trimmed = work / "trim.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-ss", str(CLIP_START_SEC), "-t", str(CLIP_DURATION_SEC),
             "-i", str(source_mp3), "-c:a", "libmp3lame", "-b:a", "192k", str(trimmed)],
            check=True,
        )

        boosted = work / "boosted.mp3"
        boost_track(trimmed, boosted, boost_cfg)

        bg_loop = fetch_background_loop(
            cfg.visuals.pexels_query,
            work / "bg_loop.mp4",
            min_duration_sec=cfg.visuals.min_clip_duration_sec,
        )

        track = _fake_track(trimmed)
        chapters = [Chapter(0.0, float(CLIP_DURATION_SEC), track)]

        build_visual(
            cfg=cfg,
            audio_path=boosted,
            chapters=chapters,
            video_title=f"AB — {label}",
            bg_video_path=bg_loop,
            out_path=out_mp4,
        )
        shutil.copy2(boosted, out_mp4.with_suffix(".mp3"))

    rprint(f"  [green]wrote[/green] {out_mp4}")


def main() -> None:
    paths.ensure_dirs()
    cfg = load_config()

    if not DEFAULT_SONG.exists():
        raise FileNotFoundError(
            f"{DEFAULT_SONG} missing — run `python -m research.auto_learn` first "
            f"to cache vocal songs."
        )

    # V1 = main config's boost (current production values).
    boost_v1 = cfg.boost

    # V2 = experimental yaml's boost.
    raw = yaml.safe_load(EXPERIMENTAL_YAML.read_text())
    boost_v2 = Boost(**raw["boost"])

    out_v1 = paths.OUTPUT / "AB_vocal_v1_previous.mp4"
    out_v2 = paths.OUTPUT / "AB_vocal_v2_experimental.mp4"

    render_variant(label="V1 previous", boost_cfg=boost_v1,
                   source_mp3=DEFAULT_SONG, out_mp4=out_v1, cfg=cfg)
    render_variant(label="V2 experimental", boost_cfg=boost_v2,
                   source_mp3=DEFAULT_SONG, out_mp4=out_v2, cfg=cfg)

    rprint(f"\n[bold]open these to A/B:[/bold]")
    rprint(f"  V1 (previous)     : {out_v1}")
    rprint(f"  V2 (experimental) : {out_v2}")


if __name__ == "__main__":
    main()
