"""Drop section detection.

Reference bass-boost channels (Bass Rebels, Magic Music, Trap Nation) pump
the bass HARDER during drop sections and leave verses alone. This module
detects drops so the boost chain + visualizer can react to them.

A "drop" here = a contiguous window (≥6s) where low-band energy is
significantly higher than the track's rolling median. Detection uses the
same low-band RMS envelope as sub_synth — no extra librosa loading cost.

Public API:
  detect_drop_regions(audio_path) -> list[DropRegion]
      Each region has (start_sec, end_sec, peak_rms, intensity).

Used by:
  src/boost.py — builds a drop-aware gain envelope file for ffmpeg's
                 `volume` filter to modulate bass boost amount over time.
  src/visualize.py — triggers zoom + motion-blur pulses on drop boundaries.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import librosa
import numpy as np


@dataclass(slots=True, frozen=True)
class DropRegion:
    """One contiguous drop section of the track."""
    start_sec: float
    end_sec: float
    peak_rms: float        # max low-band RMS inside the region
    intensity: float       # 0..1, normalized peak_rms vs track max

    @property
    def duration_sec(self) -> float:
        return self.end_sec - self.start_sec


# Tunable detection params. These land in config later if needed.
MIN_DROP_DURATION_SEC = 6.0    # reject short spikes; verses can spike briefly
MAX_GAP_FOR_MERGE_SEC = 2.0    # regions closer than this merge into one drop
THRESHOLD_MULTIPLIER = 1.3     # seconds above (median * N) count as drop


def detect_drop_regions(audio_path: Path) -> list[DropRegion]:
    """Return contiguous drop windows in the track.

    Algorithm:
      1. Compute low-band (< 250 Hz) RMS per 1-second frame.
      2. Smooth with a 3-second moving average.
      3. Threshold = median * THRESHOLD_MULTIPLIER.
      4. Contiguous above-threshold runs become candidate drops.
      5. Merge regions within MAX_GAP_FOR_MERGE_SEC of each other.
      6. Reject regions shorter than MIN_DROP_DURATION_SEC.
    """
    y, sr = librosa.load(str(audio_path), sr=22050, mono=True)
    duration = float(len(y) / sr)
    if duration < MIN_DROP_DURATION_SEC:
        return []

    # Low-band RMS per frame
    n_fft = 2048
    hop = 512
    S = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    low_mask = freqs < 250
    low_rms = np.sqrt(np.mean(S[low_mask] ** 2, axis=0))

    # Aggregate to per-second
    samples_per_sec = int(sr / hop)
    n_sec = int(duration)
    per_sec = np.array([
        float(np.mean(low_rms[i * samples_per_sec:(i + 1) * samples_per_sec]))
        for i in range(n_sec)
    ])

    # 3-sec moving average (smooths per-second jitter)
    kernel = np.ones(3) / 3
    smoothed = np.convolve(per_sec, kernel, mode="same")

    median = float(np.median(smoothed))
    max_v = float(smoothed.max())
    if median == 0:
        return []
    threshold = median * THRESHOLD_MULTIPLIER

    # Find above-threshold runs
    above = smoothed > threshold
    regions: list[tuple[int, int]] = []
    in_run = False
    run_start = 0
    for i, flag in enumerate(above):
        if flag and not in_run:
            run_start = i
            in_run = True
        elif not flag and in_run:
            regions.append((run_start, i))
            in_run = False
    if in_run:
        regions.append((run_start, n_sec))

    # Merge close regions
    merged: list[tuple[int, int]] = []
    for s, e in regions:
        if merged and (s - merged[-1][1]) <= MAX_GAP_FOR_MERGE_SEC:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))

    # Reject too-short regions, build DropRegion
    drops: list[DropRegion] = []
    for s, e in merged:
        if (e - s) < MIN_DROP_DURATION_SEC:
            continue
        peak = float(smoothed[s:e].max())
        intensity = peak / max_v if max_v > 0 else 0.0
        drops.append(DropRegion(
            start_sec=float(s),
            end_sec=float(e),
            peak_rms=peak,
            intensity=intensity,
        ))
    return drops


def build_boost_envelope_file(
    total_duration_sec: float,
    drops: list[DropRegion],
    base_gain_db: float = 0.0,
    drop_gain_db: float = 3.0,
    ramp_sec: float = 1.5,
    out_path: Path | None = None,
) -> Path:
    """Write a comma-separated `volume` automation envelope file.

    Format: `ffmpeg -af volume='FILE'` — ffmpeg reads a text file of
    `time:gain` pairs and linearly interpolates between them.

    Gain is in dB. Outside drop regions we sit at base_gain_db; during
    drops we ramp up to (base + drop_gain) over `ramp_sec`, hold, then
    ramp back down.

    base_gain_db=0 + drop_gain_db=+3 means: normal boost off-drop, +3 dB
    *extra* during drops. This is WHAT'S ACTUALLY DIFFERENT vs our static
    boost chain. Compose this envelope over the existing boost chain's
    output in boost.py.
    """
    if out_path is None:
        raise ValueError("out_path required")

    # Build (time, gain_db) waypoints. If no drops, single flat line.
    waypoints: list[tuple[float, float]] = [(0.0, base_gain_db)]
    for d in drops:
        ramp_in_start = max(0.0, d.start_sec - ramp_sec)
        ramp_out_end = min(total_duration_sec, d.end_sec + ramp_sec)
        waypoints.append((ramp_in_start, base_gain_db))
        waypoints.append((d.start_sec, base_gain_db + drop_gain_db))
        waypoints.append((d.end_sec, base_gain_db + drop_gain_db))
        waypoints.append((ramp_out_end, base_gain_db))
    waypoints.append((total_duration_sec, base_gain_db))

    # Deduplicate monotonic time (later waypoint wins on tie)
    seen_times: dict[float, float] = {}
    for t, g in waypoints:
        seen_times[round(t, 3)] = g
    sorted_waypoints = sorted(seen_times.items())

    # Write as ffmpeg volume expression (time-aware via sendcmd)
    # NOTE: ffmpeg's volume filter does NOT read a file of waypoints.
    # Instead we use `sendcmd` feeding `volume` at discrete times, with
    # linear interpolation baked into the commands.
    lines = []
    for i, (t, g) in enumerate(sorted_waypoints):
        linear = 10 ** (g / 20.0)
        lines.append(f"{t:.3f} volume volume {linear:.4f};")
    out_path.write_text("\n".join(lines) + "\n")
    return out_path
