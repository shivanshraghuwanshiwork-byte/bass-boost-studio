"""Synthesize a sub-bass layer from kick-drum onsets.

Bass-boost channels pump a 40-60 Hz sine *underneath* the mix — an octave
below the kick fundamental — that gives phones the chest-thump feel they
can't produce from the original mix alone. Static EQ can't create this
because the frequencies don't exist in the source.

Algorithm:
  1. Detect onset times where the low-band RMS spikes (kicks).
  2. For each kick, place an exponentially-decaying 50 Hz sine (ADSR).
  3. Low-pass the resulting layer to kill harmonics above 100 Hz.
  4. Mix into the original audio at the configured wet level.

The sub layer is synthesized once per track, cached as a sidecar .sub.wav
next to the boosted mp3 so re-renders don't recompute.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf


@dataclass(slots=True, frozen=True)
class SubSynthConfig:
    """Tunable knobs for the sub-bass synth stage."""
    freq_hz: float = 50.0          # sine fundamental (40-60 Hz works best)
    gain_db: float = -6.0          # final mix level of the sub layer
    attack_ms: float = 2.0         # snappy click onset — punchier kick on
                                    # headphones (user: "very good" on Animals).
    decay_ms: float = 100.0        # tight tail — no boomy sustain between hits.
    onset_min_gap_ms: float = 80.0 # reject double-detected onsets closer than this
    low_band_cutoff_hz: float = 180.0  # onset detection lives in this band
    detect_threshold_db: float = 6.0   # peak must exceed rolling-mean+Nsigma in dB
    lowpass_cutoff_hz: float = 100.0   # post-synth LPF kills synth harmonics


def _db_to_lin(db: float) -> float:
    return 10 ** (db / 20.0)


def _detect_kicks(y: np.ndarray, sr: int, cfg: SubSynthConfig) -> list[float]:
    """Return kick-onset times (seconds) via low-band onset strength.

    librosa.onset.onset_detect on the full spectrum over-fires on hi-hats and
    snares. We bandpass first (< low_band_cutoff_hz) so onsets are whatever
    drove the low-band — kicks, 808s, sub-drops.
    """
    # Crude time-domain bandpass via STFT zero-out. Faster than IIR for batch.
    n_fft = 2048
    hop = 512
    S = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    mask = freqs < cfg.low_band_cutoff_hz
    low_band = S[mask].sum(axis=0)

    onset_env = librosa.onset.onset_strength(S=low_band[np.newaxis, :], sr=sr, hop_length=hop)
    # `onset_detect` returns frame indices; delta corresponds to detect_threshold_db.
    frames = librosa.onset.onset_detect(
        onset_envelope=onset_env,
        sr=sr,
        hop_length=hop,
        delta=_db_to_lin(cfg.detect_threshold_db) * 0.01,  # scale to typical strength range
        wait=int(cfg.onset_min_gap_ms / 1000 * sr / hop),
    )
    times = librosa.frames_to_time(frames, sr=sr, hop_length=hop).tolist()
    return times


def _adsr_envelope(
    duration_samples: int, sr: int, attack_ms: float, decay_ms: float
) -> np.ndarray:
    """Generate an attack-decay envelope. No sustain, no release — we want the
    sine to behave like a kick: quick attack, exponential decay, gone."""
    attack_n = max(1, int(attack_ms * sr / 1000))
    decay_n = max(1, int(decay_ms * sr / 1000))
    env = np.zeros(duration_samples, dtype=np.float32)
    # Attack: linear ramp 0 -> 1
    end_attack = min(attack_n, duration_samples)
    env[:end_attack] = np.linspace(0.0, 1.0, end_attack, endpoint=False)
    # Decay: exponential 1 -> 0 (tau = decay_n / 3 to reach ~5% at decay_n)
    end_decay = min(end_attack + decay_n, duration_samples)
    if end_decay > end_attack:
        t = np.arange(end_decay - end_attack)
        env[end_attack:end_decay] = np.exp(-3.0 * t / (end_decay - end_attack))
    return env


def _lowpass(signal: np.ndarray, sr: int, cutoff_hz: float) -> np.ndarray:
    """Simple single-pole lowpass. Good enough to kill sine harmonics above
    the cutoff without needing scipy."""
    # y[n] = alpha * x[n] + (1-alpha) * y[n-1]
    rc = 1.0 / (2 * np.pi * cutoff_hz)
    dt = 1.0 / sr
    alpha = dt / (rc + dt)
    out = np.zeros_like(signal)
    acc = 0.0
    for i, x in enumerate(signal):
        acc = alpha * x + (1 - alpha) * acc
        out[i] = acc
    return out


def detect_kicks(audio_path: Path, cfg: SubSynthConfig = SubSynthConfig()) -> list[float]:
    """Public helper — returns kick onset times (seconds) without synthesizing.

    visualize.py uses this to drive beat-synced visual effects (brightness
    pulse, zoom punch). Separated from synthesize_sub_layer so callers that
    only need timestamps don't pay for the synth pass.
    """
    y, sr = librosa.load(str(audio_path), sr=44100, mono=True)
    return _detect_kicks(y, sr, cfg)


def synthesize_sub_layer(
    audio_path: Path,
    out_path: Path,
    cfg: SubSynthConfig = SubSynthConfig(),
) -> Path:
    """Generate the sub-bass layer as a WAV alongside the audio file.

    Returns the path to the synthesized WAV. Re-reads the audio, detects kicks,
    lays down sine hits, writes out a mono WAV at the source sample rate.
    """
    y, sr = librosa.load(str(audio_path), sr=44100, mono=True)
    total_samples = len(y)

    kick_times = _detect_kicks(y, sr, cfg)
    if not kick_times:
        # Nothing to do — write silence, caller will mix into original.
        silence = np.zeros(total_samples, dtype=np.float32)
        sf.write(str(out_path), silence, sr, subtype="PCM_16")
        return out_path

    sub = np.zeros(total_samples, dtype=np.float32)

    # Each kick: place a 50 Hz sine with ADSR envelope.
    hit_duration_samples = int((cfg.attack_ms + cfg.decay_ms) * sr / 1000)
    env = _adsr_envelope(hit_duration_samples, sr, cfg.attack_ms, cfg.decay_ms)
    t_hit = np.arange(hit_duration_samples) / sr
    sine = np.sin(2 * np.pi * cfg.freq_hz * t_hit).astype(np.float32)
    hit = sine * env

    for k_time in kick_times:
        start = int(k_time * sr)
        end = start + hit_duration_samples
        if end > total_samples:
            end = total_samples
            hit_trimmed = hit[: end - start]
            sub[start:end] += hit_trimmed
        else:
            sub[start:end] += hit

    # Kill any sine harmonics above 100 Hz so the sub layer stays clean.
    sub = _lowpass(sub, sr, cfg.lowpass_cutoff_hz)

    # Normalize to target gain (dB relative to 1.0 full-scale).
    peak = float(np.max(np.abs(sub)))
    if peak > 0:
        sub = sub * (_db_to_lin(cfg.gain_db) / peak)

    sf.write(str(out_path), sub, sr, subtype="PCM_16")
    return out_path


def mix_sub_into_track(
    original_audio_path: Path,
    sub_wav_path: Path,
    out_path: Path,
) -> Path:
    """Mix the sub layer into the original via FFmpeg amix.

    FFmpeg handles sample-rate / codec conversion for us. `amix` with
    `duration=first` clamps the output to the original track's length.
    """
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(original_audio_path),
        "-i", str(sub_wav_path),
        "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first:normalize=0",
        "-codec:a", "libmp3lame",
        "-b:a", "192k",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)
    return out_path
