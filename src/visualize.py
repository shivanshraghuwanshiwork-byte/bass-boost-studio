"""Render a video track that carries the audio.

Background: a single 10-30s 4K landscape clip from Pexels, looped for the
full mix duration via ffmpeg's `-stream_loop -1`. The old modes (static JPG
with ken-burns; full-width spectrum bars) are gone per `visual-tropes.md`:
static looks soft/amateur, bars across the bottom third are distracting.

Title burn-ins composited on top:
  - intro_card: full-screen title for the first N seconds (fades in/out)
  - corner_overlay: channel name persistent in one corner
  - track_lower_third: per-track "Artist — Title" banner at each chapter

Single ffmpeg `filter_complex` pass. Two passes (render base, then drawtext)
would double render time on a 60-minute mix.
"""
from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from src.config import Config
from src.mix import Chapter

# Truncate lower-third labels longer than this (fits within a 55%-of-frame box).
LOWER_THIRD_MAX_CHARS = 40


def _escape_drawtext(s: str) -> str:
    """Escape special chars for ffmpeg drawtext `text=` values.

    drawtext treats `:`, `\\`, `'`, `%`, and newlines specially.
    """
    return (
        s.replace("\\", r"\\\\")
         .replace(":", r"\:")
         .replace("'", r"\\'")
         .replace("%", r"\%")
         .replace(",", r"\,")
    )


def _hex_to_ffcolor(hex_color: str) -> str:
    """`#RRGGBB` -> `0xRRGGBB` for ffmpeg color args."""
    h = hex_color.lstrip("#")
    return f"0x{h.upper()}"


def _truncate(label: str, max_chars: int = LOWER_THIRD_MAX_CHARS) -> str:
    """Ellipsize long labels so they never overflow the lower-third box."""
    if len(label) <= max_chars:
        return label
    # Reserve one char for the ellipsis.
    return label[: max_chars - 1].rstrip() + "…"


def build_visual(
    *,
    cfg: Config,
    audio_path: Path,
    chapters: list[Chapter],
    video_title: str,
    bg_video_path: Path,
    out_path: Path,
    kick_times: list[float] | None = None,
    drop_regions: list | None = None,
) -> Path:
    """Render the final mp4 (video track + audio track) in one ffmpeg call.

    `bg_video_path` is a 10-30s landscape clip (from `visuals_fetch`) that
    ffmpeg loops via `-stream_loop -1` until the mix duration is hit.

    `kick_times` (seconds) drives the beat-synced brightness pulse when
    `cfg.titles.kick_pulse.enabled`. One entry per detected kick.
    """
    width = cfg.video.width
    height = cfg.video.height
    fps = cfg.video.fps

    # Total duration = end of last chapter. We cap ffmpeg at this exact value
    # so `-shortest` isn't our only guard against the looped bg running long.
    total_dur = chapters[-1].end_sec if chapters else 0.0

    if not bg_video_path.exists():
        raise FileNotFoundError(
            f"Background video loop not found at {bg_video_path}. "
            f"Check `visuals_fetch.fetch_background_loop` ran successfully."
        )

    # ---- Input 0: background video (looped) ; Input 1: audio ; Input 2: logo PNG (optional)
    inputs = [
        "-stream_loop", "-1", "-i", str(bg_video_path),
        "-i", str(audio_path),
    ]
    titles = cfg.titles
    logo_enabled = titles.enabled and titles.center_logo.enabled
    if logo_enabled:
        logo_path = Path(titles.center_logo.path)
        if not logo_path.is_absolute():
            from src import paths as _paths
            logo_path = _paths.ROOT / logo_path
        if logo_path.exists():
            inputs += ["-i", str(logo_path)]
        else:
            logo_enabled = False  # silently skip if the file is gone

    # ----- Build filter graph
    # 1. Scale/crop the background to target resolution. Set fps + yuv420p.
    base = (
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p,"
        f"eq=brightness=-0.05:saturation=1.1[vis]"
    )
    chain = [base]
    current = "[vis]"

    # 2. Drop-triggered zoom pulse (before logo so the logo stays anchored)
    if titles.enabled and titles.drop_pulse.enabled and drop_regions:
        chain.append(_drop_zoom_filter(cfg, drop_regions, width, height, current, "[v_zoom]"))
        current = "[v_zoom]"

    # 3. Beat-synced brightness pulse (kick-triggered flash)
    if titles.enabled and titles.kick_pulse.enabled and kick_times:
        chain.append(_kick_pulse_filter(cfg, kick_times, current, "[v_pulse]"))
        current = "[v_pulse]"

    # 4. Center logo overlay (composited before title card so intro card covers it)
    if logo_enabled:
        chain.append(_center_logo_filter(cfg, width, height, total_dur, current, "[2:v]", "[v_logo]"))
        current = "[v_logo]"

    # 5. Intro card
    if titles.enabled and titles.intro_card.enabled:
        chain.append(_intro_card_filter(cfg, video_title, width, height, current, "[v_intro]"))
        current = "[v_intro]"

    # 6. Corner channel overlay (persistent)
    if titles.enabled and titles.corner_overlay.enabled:
        chain.append(_corner_filter(cfg, current, "[v_corner]"))
        current = "[v_corner]"

    # 7. Per-track lower thirds (mix mode)
    if titles.enabled and titles.track_lower_third.enabled and len(chapters) > 1:
        chain.append(_lower_third_filter(cfg, chapters, current, "[v_final]"))
        current = "[v_final]"

    filter_complex = ";".join(chain)

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", current, "-map", "1:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-t", f"{total_dur:.3f}",
        "-shortest",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)
    return out_path


def _intro_card_filter(
    cfg: Config, title: str, width: int, height: int, in_label: str, out_label: str
) -> str:
    card = cfg.titles.intro_card
    font = shlex.quote(cfg.titles.font)[1:-1]  # strip outer single quotes
    color = _hex_to_ffcolor(card.color)
    dur = card.duration_sec

    # Word-wrap the title so drawtext doesn't overflow the 1920px frame. ffmpeg
    # drawtext is single-line; multi-line = stack N drawtext calls with y offsets.
    lines = _wrap_title(title, max_chars=26)
    line_h = int(card.size * 1.1)
    total_h = line_h * len(lines)
    # Literal pixel offset — avoids ffmpeg expr precedence surprises when the
    # y= expression is used across multiple drawtext calls.
    top_y_px = (cfg.video.height - total_h) // 2

    # Fade in 0..0.5s, hold, fade out last 0.5s.
    alpha_expr = (
        f"if(lt(t,0.5),t/0.5,"
        f"if(lt(t,{dur - 0.5}),1,"
        f"if(lt(t,{dur}),({dur}-t)/0.5,0)))"
    )
    # Use frame number `n` rather than timestamp `t` for the enable gate —
    # more robust when upstream filters rewrite PTS.
    gate = f"lt(n,{int(cfg.video.fps * dur)})"
    draw_box = (
        f"drawbox=x=0:y=0:w={width}:h={height}:color=black@0.55:t=fill:"
        f"enable='{gate}'"
    )
    parts = [draw_box]
    for i, line in enumerate(lines):
        y_px = top_y_px + i * line_h
        text = _escape_drawtext(line)
        parts.append(
            f"drawtext=fontfile='{font}':text='{text}':fontsize={card.size}:"
            f"fontcolor={color}:x=(w-text_w)/2:y={y_px}:"
            f"alpha='{alpha_expr}':enable='{gate}'"
        )
    return f"{in_label}{','.join(parts)}{out_label}"


def _wrap_title(title: str, max_chars: int) -> list[str]:
    """Greedy word-wrap so each line is <= max_chars. Keeps the title readable
    at 140px on a 1920px frame."""
    words = title.split()
    lines: list[str] = []
    current = ""
    for w in words:
        trial = f"{current} {w}".strip()
        if len(trial) <= max_chars:
            current = trial
        else:
            if current:
                lines.append(current)
            current = w
    if current:
        lines.append(current)
    return lines or [title]


def _corner_filter(cfg: Config, in_label: str, out_label: str) -> str:
    """Channel-name corner overlay.

    Historical bug: using `w-tw-{padding}` as the x expression clipped the
    text off the right edge on some ffmpeg builds (the expression was being
    evaluated with a stale `tw`). Use literal pixel offsets derived from
    `cfg.video.width` and reserve ~300px for the text bounding box.
    """
    co = cfg.titles.corner_overlay
    font = shlex.quote(cfg.titles.font)[1:-1]
    color = _hex_to_ffcolor(co.color)
    text = _escape_drawtext(cfg.channel.name)
    padding = co.padding_px
    video_w = cfg.video.width
    video_h = cfg.video.height
    # Reserved bounding-box width for the corner label. Covers ~15 chars of
    # channel name at size 36. If the name is wider, we accept a little slack
    # rather than risk clipping.
    reserved_w = 300
    # Reserved height — size + shadow + a bit of slack.
    reserved_h = co.size + 20

    match co.position:
        case "tl":
            x = padding
            y = padding
        case "tr":
            x = video_w - reserved_w - padding
            y = padding
        case "bl":
            x = padding
            y = video_h - reserved_h - padding
        case "br":
            x = video_w - reserved_w - padding
            y = video_h - reserved_h - padding
        case _:
            x = padding
            y = padding

    return (
        f"{in_label}drawtext=fontfile='{font}':text='{text}':fontsize={co.size}:"
        f"fontcolor={color}:x={x}:y={y}:"
        f"shadowcolor=black@0.6:shadowx=2:shadowy=2{out_label}"
    )


def _kick_pulse_filter(
    cfg: Config, kick_times: list[float], in_label: str, out_label: str
) -> str:
    """Brightness pulse on every detected kick.

    Generates a time-varying brightness offset via ffmpeg's `eq` filter with
    `eval=frame`. Each kick contributes a short exponential decay; we take
    the max across kicks so overlapping hits don't add up beyond the cap.

    At ~500 kicks the filter expression can get large (~30 KB) but ffmpeg
    handles it fine. If kick_times exceeds max_kicks, uniformly subsample
    so the visual pulse stays roughly one-per-real-kick but the filter
    expression stays bounded.
    """
    kp = cfg.titles.kick_pulse
    intensity = kp.intensity
    decay_sec = max(0.02, kp.decay_ms / 1000.0)

    # Subsample evenly if over max_kicks.
    if len(kick_times) > kp.max_kicks:
        step = len(kick_times) / kp.max_kicks
        sampled = [kick_times[int(i * step)] for i in range(kp.max_kicks)]
    else:
        sampled = list(kick_times)

    # For each kick t_k, brightness contribution at time t:
    #   intensity * exp(-(t - t_k) / tau)   if t >= t_k
    # We take the max over a narrow window (kicks can't overlap much
    # because decay is 100ms and min_gap is 80ms, so at most 1 active).
    # To keep the expression short, we chain `if(between(t, t_k, t_k+window))`
    # with the exponential term for each kick.
    #
    # The window is 3*decay — beyond that the contribution is <5%.
    window = 3 * decay_sec

    terms = []
    for k in sampled:
        # Skip kicks before 0 (shouldn't happen but defensive).
        if k < 0:
            continue
        # Per-kick: within window, emit the decaying exponential; else 0.
        # Using `between(t, k, k+window)` as the gate.
        terms.append(
            f"if(between(t,{k:.3f},{k + window:.3f}),"
            f"{intensity}*exp(-(t-{k:.3f})/{decay_sec:.3f}),0)"
        )

    # Sum them (safe because windows rarely overlap, and max overlap is 2).
    expr = "+".join(terms) if terms else "0"

    # eq's brightness is added to Y; range -1..1. We stack ON TOP of the
    # base -0.05 brightness (already applied in the base chain), so the
    # net brightness during a kick is ~(-0.05 + intensity).
    return (
        f"{in_label}eq=brightness='{expr}':eval=frame{out_label}"
    )


def _lower_third_filter(
    cfg: Config, chapters: list[Chapter], in_label: str, out_label: str
) -> str:
    """Chain one drawbox+drawtext pair per chapter, enabled during the banner window.

    Box width is a fixed 55% of frame width (per `visual-tropes.md`: lower-third
    must not exceed 60% of frame). Labels >40 chars get ellipsized so they fit
    inside the box.
    """
    lt = cfg.titles.track_lower_third
    font = shlex.quote(cfg.titles.font)[1:-1]
    color = _hex_to_ffcolor(lt.color)
    dur = lt.duration_sec
    box_alpha = lt.background_opacity

    video_w = cfg.video.width
    box_w = int(0.55 * video_w)
    box_h = lt.size + 20
    # Anchor the box at a fixed x=60, y derived from the bottom of the frame.
    # ffmpeg allows `h-N` inside drawbox expressions; keep that pattern for y
    # since `h` resolves to the output height and is stable within this filter.
    y_expr = f"h-{lt.size + 40}"
    text_y_expr = f"h-{lt.size + 30}"

    parts: list[str] = []
    for ch in chapters:
        start = ch.start_sec
        end = start + dur
        safe_label = _truncate(ch.label)
        text = _escape_drawtext(safe_label)
        parts.append(
            f"drawbox=x=60:y={y_expr}:w={box_w}:h={box_h}:"
            f"color=black@{box_alpha}:t=fill:"
            f"enable='between(t,{start},{end})'"
        )
        parts.append(
            f"drawtext=fontfile='{font}':text='{text}':fontsize={lt.size}:"
            f"fontcolor={color}:x=80:y={text_y_expr}:"
            f"enable='between(t,{start},{end})'"
        )

    return f"{in_label}{','.join(parts)}{out_label}"


def _center_logo_filter(
    cfg: Config, width: int, height: int, total_dur: float,
    bg_label: str, logo_label: str, out_label: str,
) -> str:
    """Composite the vinyl logo PNG over the background, centered.

    - Scaled to `size_ratio * height`.
    - Optional slow rotation at `rotate_deg_per_min`.
    - Opacity via format/colorchannelmixer.
    - Uses ffmpeg's `overlay` filter, input 2 is the logo stream.
    """
    cl = cfg.titles.center_logo
    logo_px = int(height * cl.size_ratio)
    # Rotate expression: `rotate=a=expr` where a is in radians. We drive it
    # by time so spin is consistent no matter the duration.
    rot_rad_per_sec = (cl.rotate_deg_per_min / 60.0) * 3.141592653589793 / 180.0
    if abs(rot_rad_per_sec) < 1e-6:
        logo_pre = (
            f"{logo_label}scale={logo_px}:{logo_px},"
            f"format=rgba,colorchannelmixer=aa={cl.opacity}[logo]"
        )
    else:
        # rotate filter needs the output to remain square; we keep size and
        # mask corners to transparent via ow/oh.
        logo_pre = (
            f"{logo_label}scale={logo_px}:{logo_px},"
            f"format=rgba,"
            f"rotate={rot_rad_per_sec:.6f}*t:c=none:ow=rotw(iw):oh=roth(ih),"
            f"colorchannelmixer=aa={cl.opacity}[logo]"
        )

    # Overlay at center: x=(W-w)/2, y=(H-h)/2
    overlay = f"{bg_label}[logo]overlay=(W-w)/2:(H-h)/2{out_label}"
    return logo_pre + ";" + overlay


def _drop_zoom_filter(
    cfg: Config, drop_regions: list, width: int, height: int,
    in_label: str, out_label: str,
) -> str:
    """Time-varying zoom pulse at each drop boundary.

    Uses `zoompan`, the proper ffmpeg filter for per-frame zoom. The zoom
    expression is a SUM of non-overlapping trapezoid pulses (drops don't
    overlap after merging in drops.py, so sum = max).

    zoompan evaluates `z` expr once per output frame and is reliable across
    ffmpeg versions (scale's eval=frame has historical quirks).
    """
    dp = cfg.titles.drop_pulse
    peak = dp.zoom_peak
    ri = dp.ramp_in_sec
    hold = dp.hold_sec
    ro = dp.ramp_out_sec

    # Build per-drop trapezoid terms — SUM them (drops don't overlap so this
    # equals max, and ffmpeg's expr `max` is binary-only anyway).
    # zoompan uses `on` for output frame number; we derive t = on / fps.
    fps = cfg.video.fps
    terms: list[str] = []
    for d in drop_regions[:200]:
        t0 = max(0.0, d.start_sec - ri)
        t1 = d.start_sec
        t2 = d.start_sec + hold
        t3 = d.start_sec + hold + ro
        # t is in seconds via on/fps. One compact trapezoid via nested ifs.
        terms.append(
            f"if(between(on/{fps},{t0:.3f},{t1:.3f}),(on/{fps}-{t0:.3f})/{max(0.001, t1 - t0):.3f},"
            f"if(between(on/{fps},{t1:.3f},{t2:.3f}),1,"
            f"if(between(on/{fps},{t2:.3f},{t3:.3f}),({t3:.3f}-on/{fps})/{max(0.001, t3 - t2):.3f},0)))"
        )
    env_expr = "+".join(terms) if terms else "0"

    # zoompan wants `z` as a multiplier on source. We want peak zoom during
    # drop, 1.0 otherwise: z = 1 + (peak-1) * envelope
    z_expr = f"(1+({peak:.4f}-1)*({env_expr}))"

    # `d=1` renders each input frame once. x/y keep the zoom centered.
    return (
        f"{in_label}zoompan="
        f"z='{z_expr}':d=1:"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"s={width}x{height}:fps={fps}"
        f"{out_label}"
    )
