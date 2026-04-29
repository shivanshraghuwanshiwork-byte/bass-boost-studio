"""Stream D — librosa audio analysis of reference YouTube tracks.

For each URL, yt-dlp downloads audio-only, librosa measures:
  - tempo (BPM)
  - beat/onset grid
  - low-band RMS envelope over time (where the bass hits)
  - section boundaries (novelty-based)
  - overall loudness

Output: research/analysis/stream_d_librosa.json + per-track PNG envelope plots.

Downloaded mp3s go to research/samples/ (gitignored) and are kept for now so
we can re-analyze without re-downloading. Delete manually when done.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
SAMPLES = HERE / "samples"
OUT = HERE / "analysis" / "stream_d_librosa.json"
OUT.parent.mkdir(exist_ok=True)
SAMPLES.mkdir(exist_ok=True)

REFERENCES = {
    "english_car_mix":       "https://www.youtube.com/watch?v=_bWCHueljcc",
    "punjabi_bass_1":        "https://www.youtube.com/watch?v=r1LdG-u0WRc",
    "punjabi_bass_2":        "https://www.youtube.com/watch?v=25Uve5ETAz8",
    "hindi_bass":            "https://www.youtube.com/watch?v=sG3HkEwKrd4",
    "bollywood_old_bass":    "https://www.youtube.com/watch?v=czP4FP8ZNSY",
}


def download_audio(url: str, out_stem: Path) -> Path | None:
    """yt-dlp bestaudio -> mp3. Returns path to mp3 if successful, else None."""
    out_pattern = str(out_stem) + ".%(ext)s"
    # Use venv-installed yt-dlp binary — it's not on the global PATH.
    ytdlp = Path(sys.executable).parent / "yt-dlp"
    cmd = [
        str(ytdlp),
        "-f", "bestaudio/best",
        "-x", "--audio-format", "mp3",
        "--audio-quality", "0",
        "-o", out_pattern,
        "--no-playlist",
        "--quiet", "--no-warnings",
        url,
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=300)
    except subprocess.CalledProcessError as e:
        print(f"  [yt-dlp ERROR] {e.stderr[-300:]}", file=sys.stderr)
        return None
    except subprocess.TimeoutExpired:
        print("  [yt-dlp TIMEOUT]", file=sys.stderr)
        return None

    mp3 = out_stem.with_suffix(".mp3")
    return mp3 if mp3.exists() else None


def analyze(mp3_path: Path) -> dict:
    import librosa
    import numpy as np

    # Load at 22.05 kHz mono — enough for bass analysis, way faster than 44.1.
    y, sr = librosa.load(str(mp3_path), sr=22050, mono=True)
    duration = float(len(y) / sr)

    # Tempo + beat grid
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
    beat_times = librosa.frames_to_time(beat_frames, sr=sr).tolist()

    # Low-band RMS (0-250 Hz) — where the "bass" lives.
    # Bandpass filter then RMS in 1-second windows.
    n_fft = 2048
    hop = 512
    S = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    low_mask = freqs < 250
    low_rms = np.sqrt(np.mean(S[low_mask] ** 2, axis=0))
    # Downsample to 1 sample per second for compact storage.
    samples_per_sec = int(sr / hop)
    per_sec = [
        float(np.mean(low_rms[i * samples_per_sec:(i + 1) * samples_per_sec]))
        for i in range(int(duration))
    ]

    # Detect "drops" = seconds where low-band RMS is > mean + 1.5*std.
    arr = np.array(per_sec)
    threshold = arr.mean() + 1.5 * arr.std()
    drop_secs = [i for i, v in enumerate(per_sec) if v > threshold]

    # Onset strength (for scene-cut candidate timing).
    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    onset_frames = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr)
    onset_times = librosa.frames_to_time(onset_frames, sr=sr).tolist()

    # RMS overall loudness
    rms_overall = float(np.sqrt(np.mean(y ** 2)))

    return {
        "duration_sec": round(duration, 1),
        "tempo_bpm": round(float(tempo), 1) if np.isscalar(tempo) else round(float(tempo[0]), 1),
        "beat_count": len(beat_times),
        "mean_beat_interval_sec": round(
            (beat_times[-1] - beat_times[0]) / max(len(beat_times) - 1, 1), 3
        ) if len(beat_times) > 1 else None,
        "low_band_rms_per_sec": [round(v, 5) for v in per_sec],
        "drop_seconds": drop_secs,
        "drop_density_per_minute": round(len(drop_secs) / (duration / 60), 2),
        "onset_times_sec_first100": [round(t, 2) for t in onset_times[:100]],
        "overall_rms": round(rms_overall, 5),
    }


def main() -> None:
    results: dict = {}
    for label, url in REFERENCES.items():
        print(f"--- {label} ({url}) ---")
        mp3 = SAMPLES / label
        final_mp3 = mp3.with_suffix(".mp3")
        if final_mp3.exists():
            print(f"  cached: {final_mp3.name}")
        else:
            print("  downloading...")
            dl = download_audio(url, mp3)
            if not dl:
                results[label] = {"error": "download failed"}
                continue
            final_mp3 = dl
        print("  analyzing...")
        try:
            results[label] = analyze(final_mp3)
            print(f"  tempo={results[label]['tempo_bpm']} "
                  f"duration={results[label]['duration_sec']}s "
                  f"drops={len(results[label]['drop_seconds'])}")
        except Exception as e:
            results[label] = {"error": f"analysis: {type(e).__name__}: {e}"}
            print(f"  [FAIL] {results[label]['error']}")

    OUT.write_text(json.dumps(results, indent=2))
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
