"""Trending-song discovery across YouTube, TikTok, and Instagram.

Reality check:
  - YouTube has an official `videos.list(chart=mostPopular, videoCategoryId=10)`
    endpoint that returns region-scoped trending music videos. We use it.
  - TikTok exposes no public trending-sounds API. The Creative Center is a
    web UI. Scraping it is brittle and against TOS for scale. We instead
    read `research/trending_tiktok.yaml` which you paste into from
    https://ads.tiktok.com/business/creativecenter/inspiration/popular/music/
  - Instagram Reels trending audio is not on the Graph API. We read
    `research/trending_instagram.yaml` — populate from Later.com's weekly
    trending-audio report or the in-app Reels creator studio.

Output: a markdown report at `research/trending/trending_<ts>.md` that
merges all three sources and cross-references them against the licensed
library, flagging which trending tracks we already have and which we need.

Usage:
    python -m research.trending                      # all sources, US region
    python -m research.trending --region IN          # India region
    python -m research.trending --yt-only            # skip manual YAML
    python -m research.trending --yt-count 50        # pull more from YouTube
"""
from __future__ import annotations

import argparse
import difflib
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml
from dotenv import load_dotenv
from rich import print as rprint

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.trending_web import fetch_all as fetch_web_all
from src import library
from src.paths import ENV_FILE

HERE = Path(__file__).parent
OUT_DIR = HERE / "trending"
OUT_DIR.mkdir(exist_ok=True)

TIKTOK_YAML = HERE / "trending_tiktok.yaml"
INSTAGRAM_YAML = HERE / "trending_instagram.yaml"


@dataclass
class TrendingTrack:
    source: str           # "youtube" | "tiktok" | "instagram"
    title: str
    artist: str
    url: str = ""
    views: int | None = None
    region: str = ""
    extra: dict = field(default_factory=dict)


def _yt_client():
    """Data API v3 client using the API key in .env (no OAuth needed for public data)."""
    from googleapiclient.discovery import build

    load_dotenv(ENV_FILE)
    api_key = os.getenv("YT_API_KEY")
    if not api_key:
        raise SystemExit("Missing YT_API_KEY in .env")
    return build("youtube", "v3", developerKey=api_key)


def fetch_youtube_trending(region: str, count: int) -> list[TrendingTrack]:
    """Hit /videos?chart=mostPopular&videoCategoryId=10 for the given region.

    videoCategoryId=10 is Music. Regions are ISO-3166-1 alpha-2 (US, GB, IN, ...).
    """
    yt = _yt_client()
    resp = yt.videos().list(
        part="snippet,statistics",
        chart="mostPopular",
        regionCode=region,
        videoCategoryId="10",
        maxResults=min(count, 50),
    ).execute()

    out: list[TrendingTrack] = []
    for item in resp.get("items", []):
        snip = item["snippet"]
        stats = item.get("statistics", {})
        title = snip.get("title", "").strip()
        artist = snip.get("channelTitle", "").strip()
        # Most music videos carry "Artist - Title (Official...)". Strip parentheticals
        # for cleaner library matching.
        clean_title = title.split("(")[0].strip()
        out.append(
            TrendingTrack(
                source="youtube",
                title=clean_title or title,
                artist=artist,
                url=f"https://youtu.be/{item['id']}",
                views=int(stats["viewCount"]) if "viewCount" in stats else None,
                region=region,
                extra={"published": snip.get("publishedAt", "")},
            )
        )
    return out


def load_manual_yaml(path: Path, source: str) -> list[TrendingTrack]:
    """Read trending_tiktok.yaml / trending_instagram.yaml.

    Schema:
        updated: 2026-04-29
        tracks:
          - title: "Song Title"
            artist: "Artist Name"
            url: "https://..."      # optional
            region: "US"            # optional
            views: 1200000          # optional
    """
    if not path.exists():
        rprint(f"[yellow]{source}: {path.name} not found — skipping (see file header for how to populate)[/yellow]")
        return []
    raw = yaml.safe_load(path.read_text()) or {}
    tracks = raw.get("tracks") or []
    out: list[TrendingTrack] = []
    for t in tracks:
        out.append(
            TrendingTrack(
                source=source,
                title=str(t.get("title", "")).strip(),
                artist=str(t.get("artist", "")).strip(),
                url=str(t.get("url", "")),
                views=t.get("views"),
                region=str(t.get("region", "")),
                extra={"notes": t.get("notes", "")},
            )
        )
    return out


def _library_titles() -> list[tuple[str, str]]:
    """(title, artist) pairs for everything in our licensed library."""
    return [(t.title, t.artist) for t in library.iter_library()]


def cross_reference(trending: list[TrendingTrack]) -> dict[str, dict]:
    """For each trending track, fuzzy-match title+artist against the library.

    Returns: { id -> {track, match: (lib_title, lib_artist, score) | None} }
    """
    lib = _library_titles()
    lib_keys = [f"{a} — {t}" for (t, a) in lib]

    result: dict[str, dict] = {}
    for i, tr in enumerate(trending):
        probe = f"{tr.artist} — {tr.title}"
        matches = difflib.get_close_matches(probe, lib_keys, n=1, cutoff=0.55)
        match = None
        if matches:
            idx = lib_keys.index(matches[0])
            t, a = lib[idx]
            score = difflib.SequenceMatcher(None, probe.lower(), matches[0].lower()).ratio()
            match = {"title": t, "artist": a, "score": round(score, 2)}
        result[str(i)] = {"track": asdict(tr), "match": match}
    return result


def render_report(
    yt: list[TrendingTrack],
    web: list[TrendingTrack],
    tt: list[TrendingTrack],
    ig: list[TrendingTrack],
    xref: dict[str, dict],
    region: str,
) -> str:
    """Markdown report. Cross-reference annotations indicate library coverage."""
    lines: list[str] = []
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines.append(f"# Trending Music Report — {ts}")
    lines.append(
        f"Region: `{region}` · YT: {len(yt)} · Web charts: {len(web)} · TikTok: {len(tt)} · Instagram: {len(ig)}"
    )
    lines.append("")
    lines.append(
        "> Cross-reference column shows fuzzy match against licensed `library/`. "
        "`in library` means we can already render a bass-boost for that track. "
        "`not found` means major-label or absent — likely unlicensable for this pipeline."
    )
    lines.append("")

    def section(header: str, tracks: list[TrendingTrack], offset: int) -> None:
        lines.append(f"## {header}")
        if not tracks:
            lines.append("_no entries_")
            lines.append("")
            return
        lines.append("| # | Title | Artist | Source | Views | Library Match | URL |")
        lines.append("|---|---|---|---|---|---|---|")
        for idx, tr in enumerate(tracks):
            i = str(offset + idx)
            match = xref[i]["match"]
            if match:
                match_cell = f"**in library** · {match['artist']} — {match['title']} ({match['score']})"
            else:
                match_cell = "_not found_"
            views = f"{tr.views:,}" if tr.views else "—"
            url_cell = f"[link]({tr.url})" if tr.url else "—"
            lines.append(
                f"| {idx+1} | {tr.title} | {tr.artist} | {tr.source} | {views} | {match_cell} | {url_cell} |"
            )
        lines.append("")

    section("YouTube — Music chart (official API)", yt, 0)
    section("Web charts — Apple Music + Billboard + kworb", web, len(yt))
    section("TikTok — Creative Center (manual paste)", tt, len(yt) + len(web))
    section("Instagram — Reels trending (manual paste)", ig, len(yt) + len(web) + len(tt))

    covered = sum(1 for v in xref.values() if v["match"])
    total = len(xref)
    lines.append("## Coverage")
    lines.append(f"- {covered}/{total} trending tracks are matched in the licensed library.")
    lines.append(
        "- For trending tracks NOT in the library, look for a licensed equivalent "
        "(search NCS / Pixabay / YT Audio Library for the same genre+bpm) before deciding to skip."
    )
    lines.append("")
    return "\n".join(lines)


def fetch_web_sources(region: str, limit: int) -> list[TrendingTrack]:
    """Apple Music RSS + Billboard + kworb Spotify — no auth, no API keys.

    These chart scrapes replace "Google-searching for trending songs": they
    ARE the canonical sources Google itself surfaces.
    """
    data = fetch_web_all(region, limit=limit)
    out: list[TrendingTrack] = []
    for source, tracks in data.items():
        for t in tracks:
            out.append(
                TrendingTrack(
                    source=source,
                    title=t.title,
                    artist=t.artist,
                    url=t.url,
                    views=None,
                    region=t.region,
                    extra={**t.extra, "rank": t.rank},
                )
            )
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default="US", help="ISO-3166-1 alpha-2 (US, GB, IN, ...)")
    parser.add_argument("--yt-count", type=int, default=25)
    parser.add_argument("--web-count", type=int, default=50, help="top N per web chart")
    parser.add_argument("--yt-only", action="store_true", help="skip web scrapes + manual YAML")
    parser.add_argument("--web-only", action="store_true", help="skip YouTube API + manual YAML")
    parser.add_argument("--no-web", action="store_true", help="skip web chart scrapes")
    parser.add_argument("--no-manual", action="store_true", help="skip TikTok/IG manual YAML files")
    parser.add_argument("--out", default=None, help="output path (defaults to research/trending/trending_<ts>.md)")
    args = parser.parse_args()

    yt: list[TrendingTrack] = []
    web: list[TrendingTrack] = []
    tt: list[TrendingTrack] = []
    ig: list[TrendingTrack] = []

    if not args.web_only:
        rprint(f"[cyan]YouTube — Music chart, region={args.region}, count={args.yt_count}[/cyan]")
        yt = fetch_youtube_trending(args.region, args.yt_count)
        rprint(f"  fetched {len(yt)} trending music videos")

    if not args.yt_only and not args.no_web:
        rprint(f"[cyan]Web charts — Apple Music + Billboard + kworb, region={args.region}[/cyan]")
        web = fetch_web_sources(args.region, args.web_count)
        by_source: dict[str, int] = {}
        for t in web:
            by_source[t.source] = by_source.get(t.source, 0) + 1
        rprint(f"  fetched {len(web)} total: {by_source}")

    if not args.yt_only and not args.web_only and not args.no_manual:
        rprint("[cyan]TikTok — reading manual YAML[/cyan]")
        tt = load_manual_yaml(TIKTOK_YAML, "tiktok")
        rprint(f"  loaded {len(tt)} entries from trending_tiktok.yaml")
        rprint("[cyan]Instagram — reading manual YAML[/cyan]")
        ig = load_manual_yaml(INSTAGRAM_YAML, "instagram")
        rprint(f"  loaded {len(ig)} entries from trending_instagram.yaml")

    rprint("[cyan]Cross-referencing against library/[/cyan]")
    xref = cross_reference(yt + web + tt + ig)
    covered = sum(1 for v in xref.values() if v["match"])
    rprint(f"  {covered}/{len(xref)} trending tracks match the licensed library")

    report = render_report(yt, web, tt, ig, xref, args.region)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = Path(args.out) if args.out else (OUT_DIR / f"trending_{args.region}_{ts}.md")
    out_path.write_text(report)
    rprint(f"[green]wrote[/green] {out_path}")


if __name__ == "__main__":
    main()
