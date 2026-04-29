"""Google Veo 2 — generate a custom landscape background loop for the video.

Alternative to `visuals_fetch.py` (Pexels). Pexels is free but constrained to
whatever stock footage exists; Veo lets us generate on-brand, channel-specific
loops (e.g. "cyberpunk Tokyo alley, neon reflections, slow dolly, seamless
loop") that no competitor has.

Cost model: Veo 2 is pay-per-second (~$0.35-0.50/sec at time of writing). A
single 8s clip is ~$3-4. The `scripts/veo_prep.py` workflow generates 3-5
reusable loops once per channel (~$15-30 total) and then every mix picks a
cached clip — so per-video cost is ~$0.

Interface mirrors `visuals_fetch.fetch_background_loop` deliberately so
`main.py` can swap between them based on a config flag.

TODO(main.py): The other agent's `src/config.py` / `config.yaml` needs to add
a `visuals.source: pexels | veo` field (and `visuals.veo_prompt: str`). Once
present, `main.py` should branch:

    if cfg.visuals.source == "veo":
        visuals_veo.generate_background_loop(cfg.visuals.veo_prompt, loop_path)
    else:
        visuals_fetch.fetch_background_loop(cfg.visuals.pexels_query, loop_path)

Expected config block:

    visuals:
      source: veo              # pexels | veo
      pexels_query: "night drive neon 4k"
      veo_prompt: "cinematic cyberpunk city street at night, neon reflections on wet asphalt, slow camera dolly forward, seamless loop, no text, no people, no logos"
      veo_duration_sec: 8      # 5-8 per Veo 2 limits

Requires:
    pip install -e ".[veo]"         # installs google-genai
    export GEMINI_API_KEY=...        # get one at https://aistudio.google.com/apikey

See docs/VEO_SETUP.md for pricing and watermark disclosure.
"""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

from src import paths

# Cache lives under research/ not assets/ because these are generated artifacts
# tied to a specific prompt — treat them as experiment outputs until promoted
# to assets/veo_loops/ via scripts/veo_prep.py.
CACHE_DIR = paths.ROOT / "research" / "veo_cache"

# Veo 2 is the visual-only model (no audio) at 720p-4K, 5-8s. Veo 3 / 3-Fast
# bundle audio which we don't need — we mux our bass-boosted audio separately.
VEO_MODEL = "veo-2.0-generate-001"

# Poll cap — Veo ops typically finish in 60-180s but can spike. 5 min is
# generous; beyond that something's wrong and we should fail loud.
POLL_TIMEOUT_SEC = 300
POLL_INTERVAL_SEC = 10


def _cache_path(prompt: str, duration_sec: int) -> Path:
    """Hash the prompt+duration so identical re-runs hit the cache.

    Including duration in the key prevents a 5s cached clip from being served
    when the caller asked for 8s.
    """
    key_material = f"{prompt.strip()}|{duration_sec}"
    key = hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"{key}.mp4"


def generate_background_loop(
    prompt: str,
    out_path: Path,
    duration_sec: int = 8,
) -> Path:
    """Generate a Veo 2 landscape clip for `prompt` and save to `out_path`.

    Cached by sha256(prompt|duration) under `research/veo_cache/` — repeat
    prompts reuse the same file and do NOT hit the API again. This matters
    because Veo is ~$0.40/s and we do NOT want to burn dollars on every dev
    iteration.

    Args:
        prompt: Natural-language scene description. Include "seamless loop",
            "no text", "no people", "no logos" unless you want them.
        out_path: Destination mp4 path. Parent dirs created if missing.
        duration_sec: 5-8 (Veo 2 limits). Default 8 for max re-use.

    Returns:
        `out_path` after the mp4 is written.

    Raises:
        RuntimeError: GEMINI_API_KEY missing, safety rejection, poll timeout,
            or the op completed with no video payload.
        ImportError: google-genai not installed (user needs `pip install -e ".[veo]"`).
    """
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY not set. Get one at https://aistudio.google.com/apikey "
            "and add it to .env, or export it before running."
        )

    if not (5 <= duration_sec <= 8):
        raise ValueError(
            f"duration_sec={duration_sec} out of Veo 2 range (5-8 seconds)."
        )

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cached = _cache_path(prompt, duration_sec)
    if cached.exists() and cached.stat().st_size > 0:
        _copy_bytes(cached, out_path)
        return out_path

    # Import lazily so users who never enable Veo don't pay the import cost
    # (and don't hit ImportError on a fresh clone with no optional deps).
    try:
        from google import genai  # type: ignore[import-not-found]
    except ImportError as e:
        raise ImportError(
            "google-genai not installed. Run: pip install -e \".[veo]\""
        ) from e

    client = genai.Client(api_key=api_key)

    # Veo SDK has churned recently; verify exact kwargs against
    # https://ai.google.dev/gemini-api/docs/video if this starts 400ing.
    op = client.models.generate_videos(
        model=VEO_MODEL,
        prompt=prompt,
        config={
            "aspect_ratio": "16:9",
            "duration_seconds": duration_sec,
            # "person_generation": "dont_allow",  # uncomment if channel needs no-people
        },
    )

    deadline = time.monotonic() + POLL_TIMEOUT_SEC
    while not getattr(op, "done", False):
        if time.monotonic() > deadline:
            raise RuntimeError(
                f"Veo generation timed out after {POLL_TIMEOUT_SEC}s for prompt={prompt!r}"
            )
        time.sleep(POLL_INTERVAL_SEC)
        # SDK pattern: re-fetch the op to refresh `.done` / `.response`.
        op = client.operations.get(op)

    # Safety filter / error surface — shape varies across SDK versions, so we
    # check both the `error` field and a missing response defensively.
    err = getattr(op, "error", None)
    if err:
        raise RuntimeError(
            f"Veo rejected prompt (likely safety filter). prompt={prompt!r} error={err}"
        )

    response = getattr(op, "response", None)
    videos = getattr(response, "generated_videos", None) if response else None
    if not videos:
        raise RuntimeError(
            f"Veo op completed with no video payload. prompt={prompt!r}. "
            f"Check SDK version against https://ai.google.dev/gemini-api/docs/video"
        )

    video = videos[0].video
    # Preferred path: SDK exposes a download helper that streams to disk.
    # Fallback path: raw bytes on the object. Handle both because the SDK has
    # changed this API between 0.2.x and 0.3.x.
    downloaded = False
    if hasattr(client, "files") and hasattr(video, "uri") and video.uri:
        try:
            client.files.download(file=video, path=str(cached))
            downloaded = True
        except Exception:  # noqa: BLE001 — fall through to bytes path
            pass
    if not downloaded:
        raw = getattr(video, "video_bytes", None) or getattr(video, "bytes_", None)
        if raw:
            cached.write_bytes(raw)
            downloaded = True
    if not downloaded:
        raise RuntimeError(
            f"Veo video object had no .uri download path and no raw bytes. "
            f"SDK shape may have changed — inspect: {video!r}"
        )

    _copy_bytes(cached, out_path)
    return out_path


def _copy_bytes(src: Path, dst: Path) -> None:
    """Small cp helper — mirrors visuals_fetch._copy_bytes for consistency."""
    with src.open("rb") as rf, dst.open("wb") as wf:
        while True:
            chunk = rf.read(1 << 16)
            if not chunk:
                break
            wf.write(chunk)
