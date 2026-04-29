"""Bass-boost audio processing via FFmpeg.

Chain (per `bass-envelope-patterns.md`, 2026-04-28):
    highpass (kills sub-rumble under ~35Hz)
      -> equalizer peak (gentle kick-body bump around 60Hz)
      -> bass low-shelf (+5dB @ 85Hz, halved from previous +8dB)
      -> asubboost (sub-bass saturation — low-freq harmonic enhancement
                    that makes bass "punch" on phone speakers)
      -> acompressor (parallel glue, 3:1)
      -> acompressor (fast limiter, 8:1, 1ms attack)
      -> loudnorm (broadcast-level normalization, last stage)

Note: the original plan was `aexciter`, but ffmpeg's aexciter is a high-band
harmonic enhancer (freq range 2000-12000 Hz — adds "air", not bass thump).
For low-end saturation we use `asubboost`, which is ffmpeg's dedicated
sub-bass enhancer (boost + decay + feedback knobs).

The previous chain used a static high-shelf cut (`treble`) — removed, because
research said to preserve mid/high clarity, not roll it off.

Loudnorm runs single-pass: two-pass is more accurate but doubles render time,
and ±1 LU drift won't matter on a YouTube compilation.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from src.config import Boost


def build_filter(boost: Boost) -> str:
    """Compose the FFmpeg audio filter chain string.

    V3 (2026-04-29): PARALLEL-BASS ARCHITECTURE.

    Previous versions ran full-band acompressor AFTER bass boost, which ducked
    vocals whenever kicks hit (user feedback: "vocals drop when bass hits").
    The fix: split the signal, compress ONLY the bass band, mix with the
    uncompressed dry path.

                  ┌─ [dry]  full-band, uncompressed (preserves vocal dynamics)
    [input] split ┤
                  └─ [bass] lowpass 250Hz → shelf +N dB → asubboost → compress

    Both branches are summed (amix), then limited + loudness-normalized.

    Parameter sourcing (soundtools.io research 2026-04-29):
      - Bass target band: 60-250 Hz (NOT sub-20 Hz)
      - +8 dB is the "sweet spot ceiling"; +15 dB is "extreme" — keep total
        lift under +8 dB across all boost stages combined.
      - Removed the stacked `equalizer f=60 +2.5` — redundant with `bass f=85`.
      - Vocal-clarity dip at 350 Hz stays, applied to the DRY branch only.
    """
    # Clamp the asubboost "boost" param: exciter_amount * 10 gives a 0-10 range.
    sub_boost = min(10.0, max(0.0, boost.exciter_amount * 10))

    # ---- Dry branch: preserve vocal clarity, no compression ------------------
    dry_chain = [
        f"highpass=f={boost.highpass_freq_hz}",
        # Small vocal dip at 350 Hz so vocals sit above the boosted bass.
        "equalizer=f=350:t=q:w=1.0:g=-2",
        # Optional mid-scoop (disabled by default — main config has gain_db=0).
        # When enabled via experimental yaml, still applied to dry only.
        *(
            [f"equalizer=f={boost.mid_scoop_freq_hz}:t=q:w={boost.mid_scoop_q}:g={boost.mid_scoop_gain_db}"]
            if boost.mid_scoop_gain_db != 0 else []
        ),
    ]

    # ---- Bass branch: everything ≤ ~250 Hz, boosted + compressed -------------
    # lowpass with a reasonable slope keeps bass energy in-band only.
    bass_chain = [
        f"highpass=f={boost.highpass_freq_hz}",
        # Steep-ish lowpass: 12dB/oct default is fine here.
        "lowpass=f=250",
        # Single clean shelf — no stacked peak/bass/asubboost overlap.
        f"bass=g={boost.low_shelf_gain_db}:f={boost.low_shelf_freq_hz}:width_type=h:w=0.8",
        # Harmonic enhancement on the sub band (adds perceived punch on phones).
        (
            f"asubboost=boost={sub_boost:.2f}:decay=0.4:feedback=0.3"
            f":cutoff={boost.exciter_freq_hz}"
        ),
        # Glue compressor — lives on the BASS branch only, never ducks vocals.
        (
            f"acompressor=threshold={boost.parallel_threshold}"
            f":ratio={boost.parallel_ratio}:attack=15:release=180:makeup=1"
        ),
    ]

    # ---- filter_complex graph (single ffmpeg -af can't branch, so we use
    # filter_complex semantics inside -af by quoting a complete graph). Use
    # `asplit` → two parallel chains → `amix`.
    dry = ",".join(dry_chain)
    bass = ",".join(bass_chain)

    graph = (
        f"asplit=2[dry_src][bass_src];"
        f"[dry_src]{dry}[dry];"
        f"[bass_src]{bass}[bass];"
        f"[dry][bass]amix=inputs=2:duration=longest:normalize=0,"
        # Brickwall limiter catches transients from the amix.
        f"acompressor=threshold={boost.limiter_threshold}"
        f":ratio={boost.limiter_ratio}:attack=1:release=50:makeup=1,"
        f"loudnorm=I={boost.loudnorm_i}:TP={boost.loudnorm_tp}:LRA={boost.loudnorm_lra}"
    )
    return graph


def boost_track(in_path: Path, out_path: Path, boost: Boost) -> Path:
    """Apply the boost chain. Two stages:

      1. (optional) Sub-bass synthesis — detect kicks via librosa, synthesize a
         50 Hz sine layer per kick, mix under the track. Creates a frequency
         range that doesn't exist in the source.
      2. FFmpeg EQ chain — highpass, kick-body peak, shelf, vocal dip,
         asubboost, parallel comp, limiter, loudnorm.

    Writes out_path as mp3 (192 kbps).
    """
    filter_input = in_path
    work_dir = out_path.parent
    sub_mixed: Path | None = None

    if boost.sub_synth_enabled:
        from src.sub_synth import (
            SubSynthConfig,
            mix_sub_into_track,
            synthesize_sub_layer,
        )
        sub_cfg = SubSynthConfig(
            freq_hz=boost.sub_synth_freq_hz,
            gain_db=boost.sub_synth_gain_db,
            detect_threshold_db=boost.sub_synth_detect_threshold_db,
        )
        sub_layer = work_dir / (out_path.stem + ".sub.wav")
        synthesize_sub_layer(in_path, sub_layer, sub_cfg)
        sub_mixed = work_dir / (out_path.stem + ".submixed.mp3")
        mix_sub_into_track(in_path, sub_layer, sub_mixed)
        filter_input = sub_mixed

    # The V3 chain uses asplit→amix, which isn't expressible with `-af`
    # (single-stream). Use `-filter_complex` so we can define the parallel
    # graph in one pass. Input label is [0:a]; output label is last filter.
    graph = build_filter(boost)
    # filter_complex needs the input label prefixed to the asplit.
    fc = f"[0:a]{graph}"
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(filter_input),
        "-filter_complex", fc,
        "-codec:a", "libmp3lame",
        "-b:a", "192k",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)

    # Clean up intermediate sub files — caller works in a tempdir anyway.
    if sub_mixed and sub_mixed.exists():
        sub_mixed.unlink(missing_ok=True)
        (work_dir / (out_path.stem + ".sub.wav")).unlink(missing_ok=True)

    return out_path
