"""Stream C — YouTube Data API v3 mining of bass-boost / car-music-mix videos.

Runs several search queries, collects the top-viewed results, fetches full
video metadata, and prints structural pattern stats (durations, n-grams,
channels, upload cadence) so we can copy what the MrSpidera-style genre does.

API quota: search.list = 100 units / call, videos.list = 1 unit / up-to-50 ids.
With 5 queries + 1 videos.list, budget is ~501 units (daily cap = 10,000).
"""
from __future__ import annotations

import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

HERE = Path(__file__).parent
OUT = HERE / "analysis" / "stream_c_yt_data.json"
OUT.parent.mkdir(exist_ok=True)

QUERIES = [
    "bass boosted mix",
    "car music mix 2025",
    "bass boosted songs",
    "punjabi bass boosted",
    "hindi bass boosted",
]
SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
STOP = set("the a an of in on to for and or with my your our you me i is are was "
          "be best new top 2024 2025 ft feat official video audio hd 4k".split())


def iso_to_sec(s: str) -> int:
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return 0
    h, mn, sc = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mn * 60 + sc


def search(key: str, q: str) -> tuple[list[str], dict | None]:
    r = requests.get(SEARCH_URL, params={
        "key": key, "part": "id", "q": q, "type": "video",
        "order": "viewCount", "maxResults": 25,
    }, timeout=30)
    if r.status_code != 200:
        return [], {"query": q, "status": r.status_code, "body": r.text[:400]}
    ids = [i["id"]["videoId"] for i in r.json().get("items", []) if i.get("id", {}).get("videoId")]
    return ids, None


def fetch_videos(key: str, ids: list[str]) -> tuple[list[dict], dict | None]:
    out: list[dict] = []
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        r = requests.get(VIDEOS_URL, params={
            "key": key, "id": ",".join(batch),
            "part": "snippet,contentDetails,statistics",
        }, timeout=30)
        if r.status_code != 200:
            return out, {"status": r.status_code, "body": r.text[:400]}
        for it in r.json().get("items", []):
            sn, cd, st = it["snippet"], it["contentDetails"], it.get("statistics", {})
            out.append({
                "video_id": it["id"],
                "title": sn.get("title"),
                "channel_title": sn.get("channelTitle"),
                "channel_id": sn.get("channelId"),
                "published_at": sn.get("publishedAt"),
                "duration_iso": cd.get("duration"),
                "duration_sec": iso_to_sec(cd.get("duration", "")),
                "view_count": int(st.get("viewCount", 0)),
                "like_count": int(st.get("likeCount", 0)) if "likeCount" in st else None,
                "comment_count": int(st.get("commentCount", 0)) if "commentCount" in st else None,
                "tags": sn.get("tags", []),
                "thumbnails": sn.get("thumbnails", {}),
            })
    return out, None


def ngrams(titles: list[str], n: int) -> list[tuple[str, int]]:
    c: Counter = Counter()
    for t in titles:
        toks = [w for w in re.findall(r"[A-Za-z0-9]+", (t or "").lower()) if w not in STOP]
        for i in range(len(toks) - n + 1):
            c[" ".join(toks[i:i + n])] += 1
    return c.most_common(10)


def upload_cadence(videos: list[dict]) -> dict[str, float]:
    per: dict[str, list[datetime]] = defaultdict(list)
    for v in videos:
        if v["published_at"]:
            per[v["channel_title"]].append(datetime.fromisoformat(v["published_at"].replace("Z", "+00:00")))
    out: dict[str, float] = {}
    for ch, dates in per.items():
        if len(dates) < 2:
            continue
        dates.sort()
        gaps = [(dates[i + 1] - dates[i]).total_seconds() / 86400 for i in range(len(dates) - 1)]
        out[ch] = round(statistics.median(gaps), 1)
    return out


def main() -> None:
    load_dotenv(HERE.parent / ".env")
    key = os.environ.get("YT_API_KEY")
    if not key:
        print("missing YT_API_KEY in .env", file=sys.stderr); sys.exit(1)

    per_query: dict[str, list[str]] = {}
    errors: list[dict] = []
    seen: list[str] = []
    seen_set: set[str] = set()
    for q in QUERIES:
        print(f"search: {q}")
        ids, err = search(key, q)
        if err:
            print(f"  ERROR {err}"); errors.append(err); continue
        per_query[q] = ids
        for vid in ids:
            if vid not in seen_set:
                seen_set.add(vid); seen.append(vid)

    top = seen[:50]
    print(f"fetching {len(top)} unique videos (of {len(seen)} deduped)...")
    videos, verr = fetch_videos(key, top)
    if verr:
        print(f"videos.list error: {verr}"); errors.append(verr)

    vmap = {v["video_id"]: v for v in videos}
    dur_by_q = {q: [vmap[i]["duration_sec"] for i in ids if i in vmap] for q, ids in per_query.items()}
    median_dur = {q: (round(statistics.median(ds)) if ds else None) for q, ds in dur_by_q.items()}
    ch_views: Counter = Counter()
    for v in videos:
        ch_views[v["channel_title"]] += v["view_count"]
    top_channels = ch_views.most_common(10)
    title_ngrams = {"bigrams": ngrams([v["title"] for v in videos], 2),
                    "trigrams": ngrams([v["title"] for v in videos], 3)}
    cadence = upload_cadence(videos)

    summary = {
        "queries": QUERIES, "unique_videos_seen": len(seen), "fetched": len(videos),
        "errors": errors, "median_duration_sec_by_query": median_dur,
        "top_title_ngrams": title_ngrams, "top_10_channels_by_cum_views": top_channels,
        "median_upload_gap_days_per_channel": cadence,
    }
    OUT.write_text(json.dumps({"summary": summary, "videos": videos, "per_query_ids": per_query},
                              indent=2, ensure_ascii=False))
    print(f"\nwrote {OUT}")
    print("\n=== SUMMARY ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
