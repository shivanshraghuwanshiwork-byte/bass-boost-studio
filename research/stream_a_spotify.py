"""Stream A — Spotify playlist mining.

Dump two user-provided playlists into structured JSON so we can mine
tracklist patterns, artist diversity, popularity scores, and release cadence.

audio-features / audio-analysis endpoints are deprecated for apps created
after 2024-11-27, so we skip them and rely on librosa (stream D) for BPM/drops.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from spotipy import Spotify
from spotipy.oauth2 import SpotifyClientCredentials

HERE = Path(__file__).parent
OUT = HERE / "analysis" / "stream_a_spotify.json"
OUT.parent.mkdir(exist_ok=True)

PLAYLISTS = {
    "english_bass": "6nuPhpPZembzemjMcZft04",
    "hindi_bass":   "5LnewvfJE67PMmdObmQxpb",
}


def extract_playlist(sp: Spotify, playlist_id: str) -> dict:
    """Pull playlist metadata + inline tracks in a single `/playlists/{id}` call.

    As of Nov 2024, Spotify restricted `/playlists/{id}/tracks` (the paginated
    items endpoint) to user-auth. Client-credentials apps still get tracks via
    the full-playlist endpoint, which returns items inline (first 100 page).
    For playlists >100 tracks we'd need the deprecated paginated path, so we
    cap at 100 and log a warning.
    """
    full = sp.playlist(playlist_id)
    meta = {
        "name": full.get("name"),
        "description": full.get("description"),
        "owner": (full.get("owner") or {}).get("display_name"),
        "followers": (full.get("followers") or {}).get("total"),
        "external_urls": full.get("external_urls"),
        "total_tracks": (full.get("tracks") or {}).get("total"),
    }
    tracks: list[dict] = []
    items = ((full.get("tracks") or {}).get("items")) or []
    for item in items:
        t = item.get("track") or {}
        if not t.get("id"):
            continue
        tracks.append({
            "id": t["id"],
            "name": t.get("name"),
            "duration_sec": round((t.get("duration_ms", 0)) / 1000, 1),
            "popularity": t.get("popularity"),
            "explicit": t.get("explicit"),
            "artists": [a["name"] for a in t.get("artists", [])],
            "album": (t.get("album") or {}).get("name"),
            "release_date": (t.get("album") or {}).get("release_date"),
            "added_at": item.get("added_at"),
        })
    if meta["total_tracks"] and meta["total_tracks"] > len(tracks):
        meta["_warning"] = (
            f"playlist has {meta['total_tracks']} tracks but only {len(tracks)} "
            f"fetched — Spotify restricts paginated /tracks endpoint to user-auth."
        )
    return {"meta": meta, "tracks": tracks}


def summarize(pl: dict) -> dict:
    tracks = pl["tracks"]
    if not tracks:
        return {"count": 0}
    durations = [t["duration_sec"] for t in tracks]
    pops = [t["popularity"] for t in tracks if t["popularity"] is not None]
    artists = [a for t in tracks for a in t["artists"]]
    return {
        "count": len(tracks),
        "total_minutes": round(sum(durations) / 60, 1),
        "mean_track_sec": round(sum(durations) / len(durations), 1),
        "mean_popularity": round(sum(pops) / len(pops), 1) if pops else None,
        "unique_artists": len(set(artists)),
        "top_5_artists_by_track_count": sorted(
            ({a: artists.count(a) for a in set(artists)}).items(),
            key=lambda kv: -kv[1],
        )[:5],
    }


def main() -> None:
    load_dotenv(HERE.parent / ".env")
    cid = os.environ.get("SPOTIFY_CLIENT_ID")
    cs = os.environ.get("SPOTIFY_CLIENT_SECRET")
    if not (cid and cs):
        print("missing SPOTIFY_CLIENT_ID or SPOTIFY_CLIENT_SECRET in .env", file=sys.stderr)
        sys.exit(1)
    sp = Spotify(auth_manager=SpotifyClientCredentials(client_id=cid, client_secret=cs))

    result: dict = {}
    for label, pid in PLAYLISTS.items():
        print(f"pulling {label}...")
        pl = extract_playlist(sp, pid)
        pl["_summary"] = summarize(pl)
        result[label] = pl
        print(f"  {pl['meta'].get('name')} — {pl['_summary']['count']} tracks")

    OUT.write_text(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
