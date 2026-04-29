"""A/B test the boost chain across three genres: English pop, Bollywood, EDM.

Renders 3 songs × 2 versions = 6 mp4 clips (60 seconds each). Each pair uses
the IDENTICAL source slice, bg loop, and visualize pipeline — only the boost
chain differs. Output lands in `output/AB_genres/`.

Source mp3s are copyrighted research-only. These mp4s are A/B tests ONLY —
do NOT upload.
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

CLIP_DURATION_SEC = 60

SONGS = [
    {
        "label": "english_faded",
        "source": HERE / "samples" / "auto_learn" / "faded" / "original.mp3",
        "clip_start_sec": 30,      # skip intro
        "artist": "Alan Walker",
        "title": "Faded",
        "genre": "Dance",
    },
    {
        "label": "bollywood_tumhiho",
        "source": HERE / "samples" / "ab_songs" / "bollywood_tumhiho.mp3",
        "clip_start_sec": 20,
        "artist": "Arijit Singh",
        "title": "Tum Hi Ho",
        "genre": "Bollywood",
    },
    {
        "label": "edm_animals",
        "source": HERE / "samples" / "ab_songs" / "edm_animals.mp3",
        "clip_start_sec": 60,      # skip buildup, catch the drop
        "artist": "Martin Garrix",
        "title": "Animals",
        "genre": "EDM",
    },
]


def _fake_track(mp3_path: Path, song: dict) -> Track:
    return Track(
        path=mp3_path,
        title=song["title"],
        artist=song["artist"],
        genre=song["genre"],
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
    variant: str,
    boost_cfg: Boost,
    song: dict,
    out_mp4: Path,
    cfg,
) -> None:
    rprint(f"[cyan]{label} {variant}[/cyan] "
           f"low_shelf={boost_cfg.low_shelf_gain_db} "
           f"sub={boost_cfg.sub_synth_gain_db} "
           f"mid_scoop={boost_cfg.mid_scoop_gain_db}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        trimmed = work / "trim.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-ss", str(song["clip_start_sec"]), "-t", str(CLIP_DURATION_SEC),
             "-i", str(song["source"]), "-c:a", "libmp3lame", "-b:a", "192k", str(trimmed)],
            check=True,
        )

        boosted = work / "boosted.mp3"
        boost_track(trimmed, boosted, boost_cfg)

        bg_loop = fetch_background_loop(
            cfg.visuals.pexels_query,
            work / "bg_loop.mp4",
            min_duration_sec=cfg.visuals.min_clip_duration_sec,
        )

        track = _fake_track(trimmed, song)
        chapters = [Chapter(0.0, float(CLIP_DURATION_SEC), track)]

        build_visual(
            cfg=cfg,
            audio_path=boosted,
            chapters=chapters,
            video_title=f"{song['title']} — {variant}",
            bg_video_path=bg_loop,
            out_path=out_mp4,
        )
        shutil.copy2(boosted, out_mp4.with_suffix(".mp3"))

    rprint(f"  [green]wrote[/green] {out_mp4.name}")


def main() -> None:
    paths.ensure_dirs()
    cfg = load_config()

    out_dir = paths.OUTPUT / "AB_genres"
    out_dir.mkdir(exist_ok=True)

    # V1 = main config boost, V2 = experimental yaml boost.
    boost_v1 = cfg.boost
    raw = yaml.safe_load(EXPERIMENTAL_YAML.read_text())
    boost_v2 = Boost(**raw["boost"])

    results: list[Path] = []
    for song in SONGS:
        if not song["source"].exists():
            rprint(f"[red]SKIP {song['label']}: missing {song['source']}[/red]")
            continue

        for variant, boost_cfg in [("v1_previous", boost_v1), ("v2_experimental", boost_v2)]:
            out_mp4 = out_dir / f"{song['label']}_{variant}.mp4"
            render_variant(
                label=song["label"],
                variant=variant,
                boost_cfg=boost_cfg,
                song=song,
                out_mp4=out_mp4,
                cfg=cfg,
            )
            results.append(out_mp4)

    rprint(f"\n[bold]Rendered {len(results)} clips to {out_dir}/[/bold]")
    for r in results:
        rprint(f"  {r.name}")


if __name__ == "__main__":
    main()
