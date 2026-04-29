"""Scrape public trending-music charts — no API keys, no auth.

The premise: when people Google "trending songs this week," the top results
are always charts from Apple Music / Billboard / Spotify / Shazam. We hit
those sources directly instead of going through a search engine.

Sources:
  - Apple Music RSS — documented public JSON endpoint. Top N songs per country.
      https://rss.applemarketingtools.com/api/v2/<cc>/music/most-played/<n>/songs.json
  - Billboard Hot 100 — HTML scrape, US only. #1-100 with title/artist/rank.
      https://www.billboard.com/charts/hot-100/
  - kworb.net — aggregator of YouTube + Spotify + Shazam daily. HTML table.
      https://kworb.net/spotify/country/global_weekly.html
      https://kworb.net/youtube/insights/r_<cc>_daily.html

Returns TrendingTrack lists in the same shape as `research/trending.py` so
they can be merged with the YouTube-API + manual YAML sources.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@dataclass
class WebTrack:
    source: str              # "apple_music" | "billboard" | "kworb"
    rank: int
    title: str
    artist: str
    url: str = ""
    region: str = ""
    extra: dict = field(default_factory=dict)


USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
TIMEOUT = 20.0


def fetch_apple_music(region: str = "us", count: int = 50) -> list[WebTrack]:
    """Apple Music RSS feed — the easiest source. JSON, documented, always live.

    Supported countries: any ISO-3166-1 alpha-2 lowercased (us, gb, in, jp, ...).
    """
    url = (
        f"https://rss.applemarketingtools.com/api/v2/{region.lower()}/music/"
        f"most-played/{min(count, 100)}/songs.json"
    )
    resp = httpx.get(url, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    feed = resp.json()["feed"]
    results = feed.get("results", [])
    out: list[WebTrack] = []
    for i, item in enumerate(results, start=1):
        out.append(
            WebTrack(
                source="apple_music",
                rank=i,
                title=item.get("name", "").strip(),
                artist=item.get("artistName", "").strip(),
                url=item.get("url", ""),
                region=region.upper(),
                extra={
                    "genre": ", ".join(g.get("name", "") for g in item.get("genres", [])),
                    "release": item.get("releaseDate", ""),
                },
            )
        )
    return out


def fetch_billboard_hot100(limit: int = 50) -> list[WebTrack]:
    """Billboard Hot 100 — US-only. HTML scrape.

    Billboard updates the page structure every few months. The current layout
    uses `li.o-chart-results-list__item` wrappers; if Billboard changes it,
    this function logs and returns [] so the rest of the report still renders.
    """
    url = "https://www.billboard.com/charts/hot-100/"
    try:
        resp = httpx.get(url, headers=HEADERS, timeout=TIMEOUT, follow_redirects=True)
        resp.raise_for_status()
    except (httpx.HTTPError, httpx.TimeoutException) as e:
        print(f"[billboard] fetch failed: {e}", file=sys.stderr)
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    out: list[WebTrack] = []
    # Billboard's markup: each chart row is a <li class="o-chart-results-list__item">
    # with an <h3 id="title-of-a-story"> holding the track title and its sibling
    # <span> holding the artist.
    rows = soup.select("ul.o-chart-results-list-row li.o-chart-results-list__item h3#title-of-a-story")
    for i, h3 in enumerate(rows, start=1):
        if i > limit:
            break
        title = h3.get_text(strip=True)
        artist_el = h3.find_next("span")
        artist = artist_el.get_text(strip=True) if artist_el else ""
        if not title or not artist:
            continue
        out.append(
            WebTrack(
                source="billboard",
                rank=i,
                title=title,
                artist=artist,
                url="https://www.billboard.com/charts/hot-100/",
                region="US",
            )
        )
    if not out:
        # Fallback selector in case layout changed — try all h3s with "title" in id.
        rows = soup.select("h3[id*='title']")
        for i, h3 in enumerate(rows, start=1):
            if i > limit:
                break
            title = h3.get_text(strip=True)
            artist_el = h3.find_next("span")
            artist = artist_el.get_text(strip=True) if artist_el else ""
            if title and artist and len(title) < 120:
                out.append(WebTrack(
                    source="billboard", rank=i, title=title, artist=artist,
                    url=url, region="US",
                ))
    return out


# kworb uses country codes in its URL path. Some useful ones:
#   global_weekly | us_weekly | in_weekly | gb_weekly | jp_weekly | br_weekly
KWORB_SPOTIFY_URL = "https://kworb.net/spotify/country/{region}_weekly.html"


def fetch_kworb_spotify(region: str = "global", limit: int = 50) -> list[WebTrack]:
    """kworb.net Spotify weekly chart for a region. HTML table scrape.

    Columns: Pos, Artist - Title, Weeks, Peak, Streams, (weekly change).
    Region codes: `global`, `us`, `in`, `gb`, `br`, `de`, `jp`, `mx`, etc.
    """
    url = KWORB_SPOTIFY_URL.format(region=region.lower())
    try:
        resp = httpx.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
    except httpx.HTTPError as e:
        print(f"[kworb] fetch failed ({region}): {e}", file=sys.stderr)
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    table = soup.find("table")
    if not table:
        return []

    out: list[WebTrack] = []
    for row in table.select("tbody tr"):
        cells = row.find_all("td")
        if len(cells) < 3:
            continue
        rank_txt = cells[0].get_text(strip=True)
        try:
            rank = int(rank_txt)
        except ValueError:
            continue
        if rank > limit:
            break
        # kworb layout for the Artist+Title column: two <a> tags inside a <div>.
        #   <td class="text mp"><div>
        #     <a href=".../artist/<id>.html">Ella Langley</a> - <a href=".../track/<id>.html">Choosin' Texas</a>
        #   </div></td>
        # The first <a> is artist (href contains "/artist/"); the second is title
        # (href contains "/track/"). Use that split so we don't get confused by
        # featured-artist parentheticals or multiple <a> tags in collab rows.
        artist_title_cell = cells[2]  # cells: [Pos, P+, Artist and Title, ...]
        anchors = artist_title_cell.find_all("a")
        artist = title = ""
        track_id = ""
        for a in anchors:
            href = a.get("href", "")
            text = a.get_text(strip=True)
            if "/artist/" in href and not artist:
                artist = text
            elif "/track/" in href and not title:
                title = text
                # Extract the Spotify track ID from "../track/<ID>.html"
                track_id = href.rsplit("/", 1)[-1].replace(".html", "")
        if not (artist and title):
            continue

        spotify_url = f"https://open.spotify.com/track/{track_id}" if track_id else ""
        out.append(
            WebTrack(
                source="kworb",
                rank=rank,
                title=title,
                artist=artist,
                url=spotify_url,
                region=region.upper(),
                extra={"chart": f"kworb/spotify/{region}_weekly"},
            )
        )
    return out


def fetch_all(region: str = "us", limit: int = 50) -> dict[str, list[WebTrack]]:
    """Convenience: fetch all three sources for a region."""
    # kworb uses lowercase country code; Apple uses ISO; Billboard is US-only.
    result: dict[str, list[WebTrack]] = {}
    try:
        result["apple_music"] = fetch_apple_music(region, limit)
    except Exception as e:
        print(f"[apple_music] {e}", file=sys.stderr)
        result["apple_music"] = []
    if region.lower() == "us":
        result["billboard"] = fetch_billboard_hot100(limit)
    else:
        result["billboard"] = []
    result["kworb"] = fetch_kworb_spotify(region, limit)
    return result


if __name__ == "__main__":
    # Smoke test: print the top 10 from each source for the given region.
    region = sys.argv[1] if len(sys.argv) > 1 else "us"
    data = fetch_all(region, limit=10)
    for source, tracks in data.items():
        print(f"\n=== {source} ({region}) — {len(tracks)} tracks ===")
        for t in tracks[:10]:
            print(f"  {t.rank:3d}. {t.artist} — {t.title}")
