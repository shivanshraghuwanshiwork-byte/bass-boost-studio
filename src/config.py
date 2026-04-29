"""Pydantic-validated runtime config loader.

Fails loudly at startup so downstream modules can rely on the types.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from src.paths import CONFIG_FILE, ENV_FILE


class Channel(BaseModel):
    name: str
    tagline: str
    footer: str


class Boost(BaseModel):
    """Parameters for the FFmpeg bass-boost chain (see `src/boost.py`).

    Matches the chain in `bass-envelope-patterns.md`:
      highpass -> equalizer (peak) -> bass (low shelf) -> aexciter (saturation)
      -> acompressor (parallel) -> acompressor (limiter) -> loudnorm
    """
    highpass_freq_hz: int = 35
    peak_freq_hz: int = 60
    peak_gain_db: float = 2.5
    peak_q: float = 1.2
    low_shelf_freq_hz: int = 85
    low_shelf_gain_db: float = 5
    exciter_amount: float = 0.4
    exciter_drive_db: float = 6
    exciter_freq_hz: int = 80
    parallel_threshold: float = 0.5
    parallel_ratio: float = 3
    limiter_threshold: float = 0.25
    limiter_ratio: float = 8
    loudnorm_i: float = -12
    loudnorm_tp: float = -1.0
    loudnorm_lra: float = 11

    # Mid-scoop — reference bass-boost uploads cut 300-1000 Hz by ~5-7 dB
    # (per auto_learn 2026-04-28). This contrast is what makes bass FEEL
    # louder without needing big sub gain. Set gain_db=0 to disable.
    mid_scoop_freq_hz: int = 700
    mid_scoop_gain_db: float = 0
    mid_scoop_q: float = 1.0

    # Sub-bass synthesis — generates a 50Hz sine layer on every kick hit.
    # This is what phones "feel" as chest thump. See `src/sub_synth.py`.
    sub_synth_enabled: bool = True
    sub_synth_freq_hz: float = 50.0
    sub_synth_gain_db: float = -6.0
    sub_synth_detect_threshold_db: float = 6.0

    # Drop-aware bass — pump extra bass ONLY during detected drop sections
    # (not all the time). Matches how reference bass-boost channels operate.
    # See `src/drops.py`.
    drop_boost_enabled: bool = False
    drop_boost_extra_db: float = 3.0    # extra bass gain during drops
    drop_boost_ramp_sec: float = 1.5    # smooth fade in/out around drops


class Video(BaseModel):
    width: int = 1920
    height: int = 1080
    fps: int = 30
    mode: Literal["single", "mix"] = "mix"
    mix_track_count: int = 1
    mix_crossfade_sec: float = 2


class Visuals(BaseModel):
    """Background-video source.

    `source=manual` picks a random mp4 from `assets/manual_loops/`.
      When source=manual, pexels_query is ignored.
    `source=pexels` queries the Pexels API using pexels_query.

    A `bucket` filter selects manual loops whose filename starts with
    `<bucket>_`. Leave empty to pick from all loops.
    """
    source: Literal["manual", "pexels"] = "manual"
    pexels_query: str = "night city driving 4k"
    min_clip_duration_sec: int = 10
    manual_bucket: str = ""   # e.g. "cyberpunk" -> matches cyberpunk_01_*.mp4


class Metadata(BaseModel):
    model: str = "claude-haiku-4-5-20251001"
    vibe_keywords: list[str] = Field(default_factory=list)
    max_tags: int = 15


class Thumbnail(BaseModel):
    title_font: str
    title_size: int = 120
    accent_color: str = "#00E5FF"
    frame_at_sec: int = 30


class IntroCard(BaseModel):
    enabled: bool = True
    duration_sec: float = 4
    size: int = 140
    color: str = "#FFFFFF"
    background: str = "blur"  # "black" | "blur" | hex


class CornerOverlay(BaseModel):
    enabled: bool = True
    size: int = 36
    color: str = "#00E5FF"
    position: Literal["tl", "tr", "bl", "br"] = "tr"
    padding_px: int = 30


class TrackLowerThird(BaseModel):
    enabled: bool = True
    duration_sec: float = 6
    size: int = 48
    color: str = "#FFFFFF"
    background_opacity: float = 0.55


class KickPulse(BaseModel):
    """Beat-synced brightness pulse — frame brightens on every detected kick.

    Uses the kick onset list from sub_synth to drive a ffmpeg `eq=brightness`
    curve. Adds the signature trance/EDM video feel where the visual reacts
    to the bass. See `~/.claude/skills/music-producer/` for rationale.
    """
    enabled: bool = False
    # Peak brightness boost on each kick (ffmpeg eq=brightness scale, 0.0-1.0).
    # 0.08 is subtle-visible; 0.15 is aggressive (can look gimmicky).
    intensity: float = 0.08
    # How fast the brightness decays after a kick (milliseconds).
    decay_ms: float = 120.0
    # Cap the number of kicks we bake in (filter_graph gets unwieldy past ~500).
    max_kicks: int = 500


class CenterLogo(BaseModel):
    """Vinyl-disk logo overlay centered on frame (reference car-music style).

    PNG at `path` is composited over the background loop at 50% of the
    smaller frame dimension, always visible, semi-transparent.
    """
    enabled: bool = True
    path: str = "assets/channel_logo.png"
    size_ratio: float = 0.35    # fraction of frame height
    opacity: float = 0.85
    # Slow rotation over the mix — degrees per minute. 0 = no spin.
    rotate_deg_per_min: float = 6.0


class DropPulse(BaseModel):
    """Zoom + motion-blur pulse that fires at the start of each detected drop.

    Reference channels use this to visually "hit" on the drop. Uses the
    drop regions from `src/drops.py`.
    """
    enabled: bool = True
    # Zoom bump peak (1.00 = no zoom, 1.05 = 5% zoom-in at drop peak).
    zoom_peak: float = 1.05
    # Ramp-in time (seconds) before the drop hits, ramp-out after.
    ramp_in_sec: float = 0.8
    hold_sec: float = 0.4
    ramp_out_sec: float = 1.2


class Titles(BaseModel):
    enabled: bool = True
    font: str
    intro_card: IntroCard = Field(default_factory=IntroCard)
    corner_overlay: CornerOverlay = Field(default_factory=CornerOverlay)
    track_lower_third: TrackLowerThird = Field(default_factory=TrackLowerThird)
    kick_pulse: KickPulse = Field(default_factory=KickPulse)
    center_logo: CenterLogo = Field(default_factory=CenterLogo)
    drop_pulse: DropPulse = Field(default_factory=DropPulse)


class Discovery(BaseModel):
    sources: list[Literal["ncs", "pixabay", "yt_audio_library"]] = Field(
        default_factory=lambda: ["ncs", "pixabay"]
    )
    max_new_per_source: int = 20
    preferred_genres: list[str] = Field(default_factory=list)


class Pipeline(BaseModel):
    mode: Literal["auto", "approve"] = "approve"
    output_prefix: str = "mix"


class Config(BaseModel):
    channel: Channel
    boost: Boost
    video: Video
    visuals: Visuals
    metadata: Metadata
    thumbnail: Thumbnail
    titles: Titles
    discovery: Discovery
    pipeline: Pipeline


def load_config(path: Path = CONFIG_FILE) -> Config:
    load_dotenv(ENV_FILE)
    with path.open() as fh:
        raw = yaml.safe_load(fh)
    return Config(**raw)
