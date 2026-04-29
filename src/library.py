"""Track library — licensed-only.

Each audio file on disk carries a sidecar `<basename>.license.json` that
documents where the file came from, what license applies, and how to credit
the artist. The pipeline refuses to render any track that lacks a sidecar.

This is the core guarantee that keeps us in "build-to-earn" territory.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from src import paths

AUDIO_EXTS = (".mp3", ".wav", ".flac", ".m4a", ".ogg")


@dataclass(slots=True, frozen=True)
class License:
    source: str                 # "ncs" | "pixabay" | "yt_audio_library" | "manual"
    license: str                # e.g. "NCS-Creator-License"
    attribution_required: bool
    attribution_text: str       # pre-formatted credit block for the description
    source_url: str = ""        # link back to the track page


@dataclass(slots=True, frozen=True)
class Track:
    path: Path
    title: str
    artist: str
    genre: str
    duration_sec: float
    license: License

    @property
    def display(self) -> str:
        return f"{self.artist} — {self.title}"


def sidecar_for(audio_path: Path) -> Path:
    return audio_path.with_suffix(audio_path.suffix + ".license.json")


def load_license(audio_path: Path) -> License:
    path = sidecar_for(audio_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Missing license sidecar for {audio_path.name}. Every track must "
            f"declare its license at {path.name}."
        )
    raw = json.loads(path.read_text())
    return License(
        source=raw["source"],
        license=raw["license"],
        attribution_required=bool(raw.get("attribution_required", True)),
        attribution_text=raw["attribution_text"],
        source_url=raw.get("source_url", ""),
    )


def save_license(audio_path: Path, lic: License) -> None:
    sidecar_for(audio_path).write_text(
        json.dumps(
            {
                "source": lic.source,
                "license": lic.license,
                "attribution_required": lic.attribution_required,
                "attribution_text": lic.attribution_text,
                "source_url": lic.source_url,
            },
            indent=2,
        )
    )


def _probe_duration(path: Path) -> float:
    """Cheap duration read via mutagen — avoids shelling to ffprobe for each track."""
    from mutagen import File as MutagenFile

    mf = MutagenFile(path)
    if mf is None or mf.info is None:
        return 0.0
    return float(mf.info.length)


def _parse_manifest(audio_path: Path) -> tuple[str, str, str]:
    """Title/artist/genre live in a sibling manifest or are inferred from filename.

    Convention for filenames written by the scraper:
        "<Artist> - <Title> [<Genre>].mp3"
    For tracks without a manifest, the filename is best-effort parsed.
    """
    manifest = audio_path.with_suffix(audio_path.suffix + ".meta.json")
    if manifest.exists():
        raw = json.loads(manifest.read_text())
        return raw.get("title", audio_path.stem), raw.get("artist", "Unknown"), raw.get("genre", "")

    name = audio_path.stem
    artist, title, genre = "Unknown", name, ""
    if " - " in name:
        artist, rest = name.split(" - ", 1)
        if rest.endswith("]") and "[" in rest:
            title, genre_part = rest.rsplit("[", 1)
            title = title.strip()
            genre = genre_part.rstrip("]").strip()
        else:
            title = rest.strip()
    return title, artist, genre


def save_manifest(audio_path: Path, title: str, artist: str, genre: str) -> None:
    audio_path.with_suffix(audio_path.suffix + ".meta.json").write_text(
        json.dumps({"title": title, "artist": artist, "genre": genre}, indent=2)
    )


def load_track(audio_path: Path) -> Track:
    lic = load_license(audio_path)
    title, artist, genre = _parse_manifest(audio_path)
    return Track(
        path=audio_path,
        title=title,
        artist=artist,
        genre=genre,
        duration_sec=_probe_duration(audio_path),
        license=lic,
    )


def iter_library(sources: Iterable[str] | None = None) -> Iterable[Track]:
    """Walk library/ and yield every track that has a valid license sidecar."""
    src_dirs = {
        "ncs": paths.LIBRARY_NCS,
        "pixabay": paths.LIBRARY_PIXABAY,
        "manual": paths.LIBRARY_MANUAL,
        "yt_audio_library": paths.LIBRARY_YT,
    }
    wanted = set(sources) if sources else set(src_dirs.keys())
    for key, d in src_dirs.items():
        if key not in wanted or not d.exists():
            continue
        for ext in AUDIO_EXTS:
            for audio in sorted(d.glob(f"*{ext}")):
                try:
                    yield load_track(audio)
                except FileNotFoundError as e:
                    # Skip files that don't have the required sidecar. Log to stderr
                    # so missing-license tracks are visible but don't halt discovery.
                    print(f"[library] skipping {audio.name}: {e}")
