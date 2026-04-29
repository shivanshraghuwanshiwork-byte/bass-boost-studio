"""Claude-driven metadata generation.

Given the chapters (tracklist), asks Claude Haiku for a SEO-friendly title,
description prologue, and tag set. Then we programmatically append:
  - chapter timestamps (deterministic, not LLM)
  - full tracklist with mandatory attribution blocks (deterministic)
  - channel footer

Separating LLM content (creative bits) from deterministic content (legal
attribution, chapter markers) keeps us safe: Claude can't hallucinate an
incorrect artist name or skip a required credit line.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from anthropic import Anthropic

from src.config import Config
from src.mix import Chapter


@dataclass(slots=True)
class VideoMetadata:
    title: str
    thumbnail_title: str
    description: str
    tags: list[str] = field(default_factory=list)


SYSTEM_PROMPT = """You write YouTube metadata for a royalty-free bass-boosted \
music channel. Given a tracklist and mood keywords, return JSON:

{
  "title": "... up to 100 chars, punchy, contains key search phrases (SEO)",
  "thumbnail_title": "... 2-4 WORDS MAX, all caps feel, punchy — sits on the thumbnail",
  "description_prologue": "... 2-3 sentences describing the vibe; no emojis; no hype",
  "tags": ["15 lowercase tags, each <30 chars, comma-joined total <500 chars"]
}

The `title` is the full YouTube title (SEO, up to 100 chars). The \
`thumbnail_title` is a SEPARATE 2-4 word punchy phrase that will be rendered \
large on the thumbnail image — it must read clearly at 120x68 px. Good \
examples: "NIGHT DRIVE BASS", "CAR MUSIC 2026", "LATE NIGHT MIX". \
Never invent track names or artists. The title must reference the genre/mood \
given, not specific tracks. Avoid clickbait ('BEST EVER', '100%', 'ULTIMATE'). \
Return ONLY valid JSON."""


def _build_user_prompt(cfg: Config, chapters: list[Chapter]) -> str:
    tracklist = "\n".join(f"- {c.track.display} ({c.track.genre})" for c in chapters)
    vibes = ", ".join(cfg.metadata.vibe_keywords)
    return (
        f"Channel: {cfg.channel.name}\n"
        f"Tagline: {cfg.channel.tagline}\n"
        f"Mood keywords: {vibes}\n"
        f"Tracklist ({len(chapters)} tracks):\n{tracklist}\n"
    )


def _call_claude(cfg: Config, chapters: list[Chapter]) -> dict:
    client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resp = client.messages.create(
        model=cfg.metadata.model,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": _build_user_prompt(cfg, chapters)}],
    )
    text = "".join(block.text for block in resp.content if block.type == "text")
    text = text.strip()
    # Defensive: strip markdown fences if the model added them anyway.
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(text)


def _format_timestamp(sec: float) -> str:
    total = int(sec)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _chapter_block(chapters: list[Chapter]) -> str:
    # YouTube chapters: first must start at 0:00, minimum 3 chapters, each >=10s.
    lines = ["Tracklist / Chapters:"]
    for ch in chapters:
        lines.append(f"{_format_timestamp(ch.start_sec)} {ch.track.display}")
    return "\n".join(lines)


def _attribution_block(chapters: list[Chapter]) -> str:
    seen: set[str] = set()
    lines = ["— Music licenses —"]
    for ch in chapters:
        lic = ch.track.license
        key = (lic.source, ch.track.artist, ch.track.title)
        sig = "|".join(key)
        if sig in seen:
            continue
        seen.add(sig)
        lines.append(lic.attribution_text)
        lines.append("")
    return "\n".join(lines).rstrip()


def generate(cfg: Config, chapters: list[Chapter]) -> VideoMetadata:
    llm = _call_claude(cfg, chapters)

    # Truncate tags to YouTube's 500-char joined limit.
    tags_raw = [t.strip().lower() for t in llm.get("tags", []) if t.strip()]
    tags: list[str] = []
    joined = 0
    for t in tags_raw[: cfg.metadata.max_tags]:
        delta = len(t) + (1 if tags else 0)  # + comma
        if joined + delta > 480:  # leave slack
            break
        tags.append(t)
        joined += delta

    description = "\n\n".join([
        llm["description_prologue"].strip(),
        _chapter_block(chapters),
        _attribution_block(chapters),
        cfg.channel.footer.strip(),
    ])

    # thumbnail_title: keep it short. If Claude ignored the 2-4 word rule,
    # truncate to the first 4 words rather than passing a full sentence onto
    # the thumbnail (which would violate the 3-4 word rule in
    # `thumbnail-formulas.md`).
    raw_thumb = (llm.get("thumbnail_title") or llm["title"]).strip()
    thumb_words = raw_thumb.split()
    thumbnail_title = " ".join(thumb_words[:4]) if thumb_words else raw_thumb[:40]

    return VideoMetadata(
        title=llm["title"].strip()[:100],
        thumbnail_title=thumbnail_title,
        description=description,
        tags=tags,
    )
