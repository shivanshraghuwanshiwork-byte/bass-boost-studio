"""Track selection + crossfaded concatenation.

For `mode: mix`, we select N tracks from the library, boost each one,
crossfade them together, and emit one long audio file along with a
chapter map (track boundaries → timestamps). The chapter map feeds both
the YouTube description (chapter timestamps) and the visualizer
(per-track lower-third banners).
"""
from __future__ import annotations

import random
import subprocess
from dataclasses import dataclass
from pathlib import Path

from rich import print as rprint

from src import library
from src.boost import boost_track
from src.config import Config
from src.library import Track


@dataclass(slots=True, frozen=True)
class Chapter:
    start_sec: float
    end_sec: float
    track: Track

    @property
    def label(self) -> str:
        return self.track.display


def select_tracks(cfg: Config) -> list[Track]:
    pool = list(library.iter_library(cfg.discovery.sources))
    if not pool:
        raise RuntimeError(
            "Library is empty. Run `python -m scripts.discover_refresh` first, "
            "or drop licensed tracks + sidecars into library/manual/."
        )
    n = cfg.video.mix_track_count if cfg.video.mode == "mix" else 1
    n = min(n, len(pool))
    random.shuffle(pool)
    return pool[:n]


def boost_all(tracks: list[Track], cfg: Config, work: Path) -> list[Path]:
    boosted: list[Path] = []
    for i, t in enumerate(tracks):
        out = work / f"boosted_{i:02d}{t.path.suffix}"
        rprint(f"  boost[{i+1}/{len(tracks)}] {t.display}")
        boost_track(t.path, out, cfg.boost)
        boosted.append(out)
    return boosted


def crossfade_concat(
    boosted: list[Path],
    tracks: list[Track],
    cfg: Config,
    out_path: Path,
) -> tuple[Path, list[Chapter]]:
    """Chain boosted tracks with acrossfade. Returns (audio_path, chapters)."""
    if len(boosted) == 1:
        # Single track — just copy, skip crossfade machinery.
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(boosted[0]),
             "-c:a", "libmp3lame", "-b:a", "192k", str(out_path)],
            check=True,
        )
        dur = tracks[0].duration_sec
        return out_path, [Chapter(0.0, dur, tracks[0])]

    xfade = cfg.video.mix_crossfade_sec
    # Build an ffmpeg filter_complex that chains acrossfade between consecutive inputs.
    # [0][1]acrossfade=d=X[a1]; [a1][2]acrossfade=d=X[a2]; ...
    inputs: list[str] = []
    for p in boosted:
        inputs += ["-i", str(p)]

    filter_parts = []
    prev_label = "[0:a]"
    for i in range(1, len(boosted)):
        out_label = f"[a{i}]"
        filter_parts.append(
            f"{prev_label}[{i}:a]acrossfade=d={xfade}:c1=tri:c2=tri{out_label}"
        )
        prev_label = out_label

    filter_complex = ";".join(filter_parts)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", prev_label,
        "-c:a", "libmp3lame", "-b:a", "192k",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)

    # Compute chapter timestamps accounting for crossfade overlap.
    chapters: list[Chapter] = []
    cursor = 0.0
    for i, t in enumerate(tracks):
        end = cursor + t.duration_sec
        chapters.append(Chapter(cursor, end, t))
        # Next track starts `xfade` seconds before the current ends.
        cursor = end - xfade if i < len(tracks) - 1 else end
    # Clamp last end to actual mix duration so rounding doesn't overshoot.
    return out_path, chapters


def build_mix(cfg: Config, work: Path) -> tuple[Path, list[Chapter]]:
    tracks = select_tracks(cfg)
    boosted = boost_all(tracks, cfg, work)
    mix_audio = work / "mix.mp3"
    return crossfade_concat(boosted, tracks, cfg, mix_audio)
