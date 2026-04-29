"""Catalog scrapers for royalty-free sources.

Each scraper:
  - fetches a catalog listing
  - filters by `preferred_genres`
  - downloads new tracks (skips ones already in library/)
  - writes a license sidecar + a meta sidecar next to the audio file

We intentionally keep the scrapers conservative — low concurrency, honest
User-Agent, and we stop at `max_new_per_source` per refresh — so we don't
get IP-banned from the source catalogs.

NOTE: these scrapers depend on the public HTML structure of the source sites.
They WILL break when the sites redesign. That's fine — redesigns are rare
and the diff is always small. Treat a scraper failure as "go update the
selector, not rebuild the pipeline."
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from rich import print as rprint

from src import paths
from src.config import Config
from src.library import License, save_license, save_manifest

USER_AGENT = "Mozilla/5.0 (bass-boost-studio/0.1; +contact-the-maintainer)"
REQUEST_TIMEOUT = 30.0


@dataclass
class CatalogTrack:
    title: str
    artist: str
    genre: str
    download_url: str
    page_url: str


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]+", "", s).strip().replace(" ", "_")[:80]


def _existing_filenames(dir_: Path) -> set[str]:
    return {p.stem for p in dir_.glob("*") if p.is_file()}


def _download(url: str, dest: Path) -> None:
    with httpx.stream(
        "GET", url, timeout=REQUEST_TIMEOUT,
        headers={"User-Agent": USER_AGENT}, follow_redirects=True,
    ) as resp:
        resp.raise_for_status()
        with dest.open("wb") as fh:
            for chunk in resp.iter_bytes():
                fh.write(chunk)


# ---------------- NCS ----------------

NCS_BASE = "https://ncs.io"


NCS_MAX_PAGES_DEFAULT = 5


def _scrape_ncs_page(client: httpx.Client, page: int) -> list[CatalogTrack]:
    """Scrape one page of ncs.io/music-search. Returns [] on HTTP error or
    empty-table (end of pagination)."""
    url = f"{NCS_BASE}/music-search" + (f"?page={page}" if page > 1 else "")
    r = client.get(url, follow_redirects=True)
    if r.status_code != 200:
        rprint(f"[yellow]ncs page {page}: HTTP {r.status_code}[/yellow]")
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    tracks: list[CatalogTrack] = []
    for row in soup.select("table tbody tr"):
        play = row.select_one("a.player-play")
        if not play:
            continue
        title = play.get("data-track", "").strip()
        artist = play.get("data-artistraw", "").strip()
        genre = play.get("data-genre", "").strip()
        download_url = play.get("data-url", "").strip()
        if not (title and artist and download_url):
            continue
        slug_a = row.select_one('td a[href^="/"]:not([href^="/music-search"]):not([href="/"])')
        page_url = urljoin(NCS_BASE, slug_a["href"]) if slug_a and slug_a.has_attr("href") else f"{NCS_BASE}/music-search"
        tracks.append(
            CatalogTrack(
                title=title,
                artist=artist,
                genre=genre,
                download_url=download_url,
                page_url=page_url,
            )
        )
    return tracks


def scrape_ncs(cfg: Config, max_pages: int = NCS_MAX_PAGES_DEFAULT) -> list[CatalogTrack]:
    """Scrape N pages of ncs.io/music-search listing and dedupe by track id.

    Each row carries an `a.player-play` element with data-* attributes
    (track, artist, genre, url). Pagination is `?page=N`. Stops early if a
    page returns 0 tracks (end of catalog) OR returns the same tracks as a
    previous page (ncs falls back to page 1 on out-of-range requests).
    """
    all_tracks: list[CatalogTrack] = []
    seen_dl_urls: set[str] = set()
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT) as client:
        for page in range(1, max_pages + 1):
            page_tracks = _scrape_ncs_page(client, page)
            if not page_tracks:
                rprint(f"[dim]ncs page {page}: empty, stopping[/dim]")
                break
            new_on_page = [t for t in page_tracks if t.download_url not in seen_dl_urls]
            if not new_on_page:
                # NCS returned the same tracks as we already have → page param
                # clamped to 1 (end of pagination).
                rprint(f"[dim]ncs page {page}: duplicates only, stopping[/dim]")
                break
            seen_dl_urls.update(t.download_url for t in new_on_page)
            all_tracks.extend(new_on_page)
            rprint(f"[cyan]ncs[/cyan] page {page}: +{len(new_on_page)} tracks (total={len(all_tracks)})")
            # Be polite between pages
            if page < max_pages:
                time.sleep(1.0)
    return _filter_by_genre(all_tracks, cfg.discovery.preferred_genres)


def ingest_ncs(tracks: list[CatalogTrack], limit: int) -> int:
    existing = _existing_filenames(paths.LIBRARY_NCS)
    new = 0
    for t in tracks:
        if new >= limit:
            break
        fname = f"{_slug(t.artist)} - {_slug(t.title)} [{_slug(t.genre)}]"
        if fname in existing:
            continue
        dest = paths.LIBRARY_NCS / f"{fname}.mp3"
        try:
            _download(t.download_url, dest)
        except Exception as e:
            rprint(f"[red]ncs download failed for {t.title}: {e}[/red]")
            continue
        save_manifest(dest, title=t.title, artist=t.artist, genre=t.genre)
        save_license(
            dest,
            License(
                source="ncs",
                license="NCS-Creator-License",
                attribution_required=True,
                attribution_text=(
                    f"{t.artist} — {t.title} [NCS Release]\n"
                    f"Free to use under the NCS Creator License.\n"
                    f"Source: {t.page_url}"
                ),
                source_url=t.page_url,
            ),
        )
        new += 1
        time.sleep(1.0)  # be polite
    return new


# ---------------- Pixabay Music ----------------

PIXABAY_API_URL = "https://pixabay.com/api/videos/"  # Pixabay's public audio API
                                                      # historically has not been audio;
                                                      # keep direct-page scrape but wrapped in
                                                      # a browser-like session + on 403 we fall
                                                      # back to "skip source" with a clear hint.
PIXABAY_MUSIC_URL = "https://pixabay.com/music/search/"


def scrape_pixabay(cfg: Config) -> list[CatalogTrack]:
    """Pixabay serves music behind Cloudflare; unauthenticated GETs return 403.

    If `PIXABAY_API_KEY` is set in .env, we hit the public API. Otherwise the
    source is skipped with a clear hint — so the pipeline keeps working with
    NCS alone rather than silently returning 0 tracks.
    """
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not api_key:
        rprint(
            "[yellow]pixabay: skipped — set PIXABAY_API_KEY in .env "
            "(free signup at https://pixabay.com/api/docs/) to enable this source.[/yellow]"
        )
        return []

    tracks: list[CatalogTrack] = []
    # NOTE: Pixabay's documented public API covers images + videos but NOT music.
    # Music requires scraping or a partner agreement. Until that's resolved,
    # this branch is a stub that logs the situation loudly.
    rprint(
        "[yellow]pixabay: API key present but Pixabay has no public music API. "
        "Drop licensed tracks manually into library/manual/ (with license.json "
        "sidecars) or rely on NCS for now.[/yellow]"
    )
    return tracks


def ingest_pixabay(tracks: list[CatalogTrack], limit: int) -> int:
    existing = _existing_filenames(paths.LIBRARY_PIXABAY)
    new = 0
    for t in tracks:
        if new >= limit:
            break
        fname = f"{_slug(t.artist)} - {_slug(t.title)} [{_slug(t.genre)}]"
        if fname in existing:
            continue
        dest = paths.LIBRARY_PIXABAY / f"{fname}.mp3"
        try:
            _download(t.download_url, dest)
        except Exception as e:
            rprint(f"[red]pixabay download failed for {t.title}: {e}[/red]")
            continue
        save_manifest(dest, title=t.title, artist=t.artist, genre=t.genre)
        save_license(
            dest,
            License(
                source="pixabay",
                license="Pixabay-Content-License",
                attribution_required=False,
                attribution_text=(
                    f"{t.title} by Pixabay Music (CC0 / Pixabay Content License).\n"
                    f"Source: {t.page_url}"
                ),
                source_url=t.page_url,
            ),
        )
        new += 1
        time.sleep(1.0)
    return new


# ---------------- YouTube Audio Library (stub) ----------------

def scrape_yt_audio_library(cfg: Config) -> list[CatalogTrack]:
    """Stub. Google does not expose a public API for the Audio Library and
    the catalog is served behind auth. Until we decide to invest in a headless-
    browser scrape, drop files into library/manual/ with hand-written license
    sidecars.
    """
    return []


def ingest_yt_audio_library(tracks: list[CatalogTrack], limit: int) -> int:
    return 0


# ---------------- Filters + orchestration ----------------

def _filter_by_genre(tracks: list[CatalogTrack], preferred: list[str]) -> list[CatalogTrack]:
    if not preferred:
        return tracks
    wanted = {g.lower() for g in preferred}
    return [t for t in tracks if any(w in t.genre.lower() for w in wanted)] or tracks


def refresh(cfg: Config) -> dict[str, int]:
    """Run every enabled scraper. Returns {source: new_tracks_downloaded}."""
    paths.ensure_dirs()
    results: dict[str, int] = {}
    for source in cfg.discovery.sources:
        rprint(f"[cyan]discover[/cyan] {source}...")
        match source:
            case "ncs":
                catalog = scrape_ncs(cfg)
                results["ncs"] = ingest_ncs(catalog, cfg.discovery.max_new_per_source)
            case "pixabay":
                catalog = scrape_pixabay(cfg)
                results["pixabay"] = ingest_pixabay(catalog, cfg.discovery.max_new_per_source)
            case "yt_audio_library":
                catalog = scrape_yt_audio_library(cfg)
                results["yt_audio_library"] = ingest_yt_audio_library(
                    catalog, cfg.discovery.max_new_per_source
                )
    return results
