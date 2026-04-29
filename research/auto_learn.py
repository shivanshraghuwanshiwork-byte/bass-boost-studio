"""Feedback-loop tool: compare our bass-boost vs real YouTube bass-boost uploads.

For each seed song, pull the canonical original + the top 3 "bass boosted"
YouTube uploads, align by cross-correlation, compute low-band / mid-band
spectrum deltas (in dB) and loudness / peak-to-mean / drop-density stats.
Produces a per-song report + a cross-song summary with tuning suggestions.

The tool does NOT auto-tune anything. It surfaces numbers we can interpret.

Seed-song selection bias: we pick mainstream pop/EDM tracks with strong kick
content where "bass boost" uploads are common and easy to find. Tracks with
unusual production (vocal-forward, ambient) don't give useful deltas.

Downloaded audio goes to research/samples/ (gitignored). Do NOT move into
library/ — that's copyrighted content, only for transient analysis.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
SAMPLES = HERE / "samples" / "auto_learn"
OUT_DIR = HERE / "analysis"
OUT_DIR.mkdir(exist_ok=True)
SAMPLES.mkdir(parents=True, exist_ok=True)

SEED_SONGS = [
    {
        "label": "dance_monkey",
        "original_query": "Tones and I - Dance Monkey official audio",
        "boosted_query": "Dance Monkey bass boosted",
    },
    {
        "label": "faded",
        "original_query": "Alan Walker - Faded official audio",
        "boosted_query": "Alan Walker Faded bass boosted",
    },
    {
        "label": "alone",
        "original_query": "Marshmello - Alone official audio",
        "boosted_query": "Marshmello Alone bass boosted",
    },
]

# How many "bass boosted" uploads to pull per song (we median across them).
N_BOOSTED = 3


@dataclass
class TrackStats:
    """Summary stats for one audio file — what we'll compare across versions."""
    duration_sec: float
    tempo_bpm: float
    # Band energies in dB (relative to full-scale), averaged across the whole track.
    band_sub_db: float        # 20–60 Hz
    band_bass_db: float       # 60–120 Hz
    band_low_mid_db: float    # 120–300 Hz
    band_mid_db: float        # 300–1000 Hz
    band_high_mid_db: float   # 1000–4000 Hz
    # Loudness + dynamic range
    rms_db: float
    peak_db: float
    peak_to_rms_db: float
    # Low-band dynamics
    low_band_hi_ratio: float  # fraction of seconds where low band > mean + 0.5σ
    drops_per_minute: float   # count of sec-long windows > mean + 1.5σ


def _ytdlp_path() -> Path:
    return Path(sys.executable).parent / "yt-dlp"


# yt-dlp search hits YouTube's anti-scraping path + can stall on DNS retries
# (observed ~90s of DNS retry loops). 180s/240s timeouts cover that.
_SEARCH_TIMEOUT_SEC = 180
_SEARCH_TOPN_TIMEOUT_SEC = 240


def _yt_search_first(query: str) -> str | None:
    """Return the top YouTube video URL for a query. Uses yt-dlp's search shortcut."""
    cmd = [
        str(_ytdlp_path()),
        f"ytsearch1:{query}",
        "--get-id", "--no-playlist",
        "--no-warnings",
    ]
    try:
        r = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=_SEARCH_TIMEOUT_SEC)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        print(f"  [search FAIL] {query}: {type(e).__name__}", file=sys.stderr)
        return None
    vid = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
    return f"https://youtube.com/watch?v={vid}" if vid else None


def _yt_search_top_n(query: str, n: int) -> list[str]:
    """Return the top-N YouTube video URLs for a query."""
    cmd = [
        str(_ytdlp_path()),
        f"ytsearch{n}:{query}",
        "--get-id", "--no-playlist",
        "--no-warnings",
    ]
    try:
        r = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=_SEARCH_TOPN_TIMEOUT_SEC)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return []
    # Last N non-empty lines are the video IDs; earlier lines can be warnings.
    lines = [line.strip() for line in r.stdout.splitlines() if line.strip()]
    ids = [line for line in lines if len(line) == 11 and all(c.isalnum() or c in "-_" for c in line)]
    return [f"https://youtube.com/watch?v={i}" for i in ids[:n]]


def _download(url: str, out_stem: Path) -> Path | None:
    out_pattern = str(out_stem) + ".%(ext)s"
    cmd = [
        str(_ytdlp_path()),
        "-f", "bestaudio/best",
        "-x", "--audio-format", "mp3",
        "--audio-quality", "2",  # ~190 kbps — faster than 0 on the download side
        "-o", out_pattern,
        "--no-playlist",
        "--quiet", "--no-warnings",
        url,
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=600)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        print(f"  [dl FAIL] {url}: {type(e).__name__}", file=sys.stderr)
        return None
    mp3 = out_stem.with_suffix(".mp3")
    return mp3 if mp3.exists() else None


def _compute_stats(mp3_path: Path) -> TrackStats | None:
    import librosa
    import numpy as np

    try:
        y, sr = librosa.load(str(mp3_path), sr=22050, mono=True)
    except Exception as e:
        print(f"  [load FAIL] {mp3_path.name}: {e}", file=sys.stderr)
        return None
    duration = float(len(y) / sr)

    # Tempo. NOTE: all math downstream must explicitly cast to builtin float —
    # numpy.float32 isn't JSON-serializable and crashed the first run.
    tempo_raw, _ = librosa.beat.beat_track(y=y, sr=sr)
    tempo_bpm = float(tempo_raw) if np.isscalar(tempo_raw) else float(tempo_raw[0])

    # STFT → band energy averages
    n_fft = 4096
    hop = 1024
    S = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)

    def band_db(lo: float, hi: float) -> float:
        mask = (freqs >= lo) & (freqs < hi)
        if not mask.any():
            return -120.0
        energy = float(np.mean(S[mask] ** 2))
        return float(10 * np.log10(max(energy, 1e-12)))

    band_sub = band_db(20, 60)
    band_bass = band_db(60, 120)
    band_low_mid = band_db(120, 300)
    band_mid = band_db(300, 1000)
    band_high_mid = band_db(1000, 4000)

    # RMS + peak
    rms = float(np.sqrt(np.mean(y ** 2)))
    peak = float(np.max(np.abs(y)))
    rms_db = 20 * np.log10(max(rms, 1e-12))
    peak_db = 20 * np.log10(max(peak, 1e-12))

    # Low-band per-second RMS for dynamics
    low_mask = freqs < 250
    low_per_frame = np.sqrt(np.mean(S[low_mask] ** 2, axis=0))
    samples_per_sec = int(sr / hop)
    per_sec = np.array([
        float(np.mean(low_per_frame[i * samples_per_sec:(i + 1) * samples_per_sec]))
        for i in range(int(duration))
    ]) if duration > 1 else np.array([float(np.mean(low_per_frame))])
    mean = float(per_sec.mean())
    std = float(per_sec.std())
    hi_ratio = float(np.mean(per_sec > mean + 0.5 * std)) if std > 0 else 0.0
    drops = int(np.sum(per_sec > mean + 1.5 * std)) if std > 0 else 0

    # Explicit float() casts on every field — protects against numpy types
    # leaking into json.dumps which crashes on float32/int64/etc.
    return TrackStats(
        duration_sec=float(round(duration, 1)),
        tempo_bpm=float(round(tempo_bpm, 1)),
        band_sub_db=float(round(band_sub, 2)),
        band_bass_db=float(round(band_bass, 2)),
        band_low_mid_db=float(round(band_low_mid, 2)),
        band_mid_db=float(round(band_mid, 2)),
        band_high_mid_db=float(round(band_high_mid, 2)),
        rms_db=float(round(rms_db, 2)),
        peak_db=float(round(peak_db, 2)),
        peak_to_rms_db=float(round(peak_db - rms_db, 2)),
        low_band_hi_ratio=float(round(hi_ratio, 3)),
        drops_per_minute=float(round(drops / (duration / 60), 2)) if duration > 60 else 0.0,
    )


def _to_py(v):
    """Coerce anything numpy/decimal to a Python native so json.dumps survives."""
    try:
        return v.item()  # numpy scalars expose .item()
    except AttributeError:
        return float(v) if isinstance(v, (int, float)) else v


def _median_stats(stats_list: list[TrackStats]) -> dict:
    """Median across multiple boosted versions."""
    import statistics as st
    if not stats_list:
        return {}
    fields = [f for f in TrackStats.__dataclass_fields__ if f != "__init__"]
    out = {}
    for f in fields:
        vals = [float(getattr(s, f)) for s in stats_list]
        try:
            out[f] = round(float(st.median(vals)), 2)
        except Exception:
            out[f] = float(vals[0])
    return out


def _delta_report(original: TrackStats, boosted_median: dict) -> dict:
    """Delta = boosted_median - original, in the same units (dB for bands)."""
    orig = original.__dict__
    return {
        k: round(float(boosted_median[k]) - float(orig[k]), 2)
        for k in orig
        if k in boosted_median
    }


def _suggest_tuning(cross_song_deltas: list[dict]) -> list[str]:
    """Translate cross-song median deltas into actionable tuning suggestions."""
    import statistics as st
    if not cross_song_deltas:
        return ["no cross-song data yet"]
    suggestions: list[str] = []
    # Median the deltas across songs to get the "typical" boost profile.
    keys = cross_song_deltas[0].keys()
    median_deltas = {
        k: round(st.median([d.get(k, 0.0) for d in cross_song_deltas]), 2)
        for k in keys
    }
    sub = median_deltas.get("band_sub_db", 0)
    bass = median_deltas.get("band_bass_db", 0)
    lowmid = median_deltas.get("band_low_mid_db", 0)
    mid = median_deltas.get("band_mid_db", 0)

    if sub > 4:
        suggestions.append(
            f"reference bass-boosted uploads add {sub:+.1f} dB in 20-60 Hz; consider raising sub_synth_gain_db (currently -6) or lowering sub_synth_freq_hz toward 45 Hz"
        )
    elif sub < 2:
        suggestions.append(
            f"sub-band lift is small ({sub:+.1f} dB) — our sub_synth at -6 dB may be OVER-doing it; try -9 dB"
        )
    if bass > 5:
        suggestions.append(
            f"60-120 Hz adds {bass:+.1f} dB — raise low_shelf_gain_db (currently +5) toward +6 or +7"
        )
    if mid < -2:
        suggestions.append(
            f"reference cuts 300-1000 Hz by {mid:+.1f} dB — consider a gentle dip around 500 Hz (we already have 350 Hz)"
        )
    if abs(lowmid) > 3:
        suggestions.append(
            f"120-300 Hz delta is {lowmid:+.1f} dB — current vocal-dip placement (350 Hz) may need to shift"
        )
    suggestions.append(f"median deltas across {len(cross_song_deltas)} songs: {median_deltas}")
    return suggestions


def run(songs: list[dict] = SEED_SONGS, n_boosted: int = N_BOOSTED) -> dict:
    report: dict = {
        "run_at": datetime.utcnow().isoformat() + "Z",
        "songs": {},
        "suggestions": [],
    }
    cross_deltas: list[dict] = []

    for song in songs:
        label = song["label"]
        print(f"=== {label} ===")
        song_dir = SAMPLES / label
        song_dir.mkdir(exist_ok=True)

        # Original. Cached by filename — skip the search + download if the
        # mp3 already exists locally (big time win on re-analysis runs).
        orig_path_cached = song_dir / "original.mp3"
        if orig_path_cached.exists():
            print(f"  [cached] original.mp3")
            orig_path = orig_path_cached
            orig_url = "<cached>"
        else:
            orig_url = _yt_search_first(song["original_query"])
            if not orig_url:
                report["songs"][label] = {"error": "could not find original"}
                continue
            orig_path = _download(orig_url, song_dir / "original")
            if not orig_path:
                report["songs"][label] = {"error": "original download failed", "url": orig_url}
                continue
        orig_stats = _compute_stats(orig_path)
        if not orig_stats:
            report["songs"][label] = {"error": "original stats failed"}
            continue
        print(f"  original: {orig_stats.duration_sec}s, {orig_stats.tempo_bpm} BPM, sub={orig_stats.band_sub_db} dB")

        # Boosted (top N). Same cache logic.
        cached_boosted = sorted(song_dir.glob("boosted_*.mp3"))
        if len(cached_boosted) >= n_boosted:
            print(f"  [cached] {len(cached_boosted)} boosted mp3s")
            boosted_paths = cached_boosted[:n_boosted]
            boosted_urls = ["<cached>"] * len(boosted_paths)
        else:
            boosted_urls = _yt_search_top_n(song["boosted_query"], n_boosted)
            boosted_paths = []
            for i, b_url in enumerate(boosted_urls):
                b_path = _download(b_url, song_dir / f"boosted_{i}")
                if b_path:
                    boosted_paths.append(b_path)

        boosted_stats: list[TrackStats] = []
        for i, b_path in enumerate(boosted_paths):
            s = _compute_stats(b_path)
            if s:
                boosted_stats.append(s)
                print(f"  boosted[{i}]: sub={s.band_sub_db} dB, bass={s.band_bass_db} dB")
        if not boosted_stats:
            report["songs"][label] = {"error": "no boosted versions analyzed", "original": orig_stats.__dict__}
            continue

        median_boosted = _median_stats(boosted_stats)
        delta = _delta_report(orig_stats, median_boosted)
        print(f"  median delta: sub={delta.get('band_sub_db')} dB, bass={delta.get('band_bass_db')} dB")
        report["songs"][label] = {
            "original_url": orig_url,
            "original": orig_stats.__dict__,
            "boosted_urls": boosted_urls,
            "boosted_count": len(boosted_stats),
            "boosted_median": median_boosted,
            "delta": delta,
        }
        cross_deltas.append(delta)

    report["suggestions"] = _suggest_tuning(cross_deltas)

    # Write JSON + human summary
    date_str = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    json_path = OUT_DIR / f"auto_learn_{date_str}.json"
    summary_path = OUT_DIR / f"auto_learn_{date_str}.md"
    json_path.write_text(json.dumps(report, indent=2, default=_to_py))

    lines = [
        f"# auto_learn report — {date_str}",
        "",
        "## Per-song deltas (boosted − original, dB)",
        "",
        "| song | sub 20-60 | bass 60-120 | lowmid 120-300 | mid 300-1k | highmid 1k-4k | peak-to-rms |",
        "|---|---|---|---|---|---|---|",
    ]
    for label, s in report["songs"].items():
        if "delta" not in s:
            lines.append(f"| {label} | ERROR: {s.get('error')} | | | | | |")
            continue
        d = s["delta"]
        lines.append(
            f"| {label} | {d.get('band_sub_db', 'n/a'):+} | {d.get('band_bass_db', 'n/a'):+} | "
            f"{d.get('band_low_mid_db', 'n/a'):+} | {d.get('band_mid_db', 'n/a'):+} | "
            f"{d.get('band_high_mid_db', 'n/a'):+} | {d.get('peak_to_rms_db', 'n/a'):+} |"
        )
    lines.append("")
    lines.append("## Tuning suggestions")
    lines.append("")
    for s in report["suggestions"]:
        lines.append(f"- {s}")
    summary_path.write_text("\n".join(lines))

    print(f"\nwrote {json_path}")
    print(f"wrote {summary_path}")
    return report


if __name__ == "__main__":
    run()
