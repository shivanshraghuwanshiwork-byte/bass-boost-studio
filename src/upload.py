"""Upload a queued entry to YouTube via Data API v3.

An entry directory on disk has:
    video.mp4, thumbnail.jpg, title.txt, description.txt, tags.txt, tracklist.json

Uploads as `public`, category "Music" (10), resumable chunked upload so large
video files survive transient network hiccups. Thumbnail is set after the
video insert completes. On success the entry is moved to `uploaded/<id>/`
with a `youtube_video_id.txt` breadcrumb.
"""
from __future__ import annotations

from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from src.paths import TOKEN_FILE, UPLOADED


def _yt_client():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    SCOPES = [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.readonly",
        "https://www.googleapis.com/auth/youtube.force-ssl",
    ]
    if not TOKEN_FILE.exists():
        raise SystemExit("Missing token.json. Run scripts/oauth_setup.py first.")
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)


def _read(entry_dir: Path, name: str) -> str:
    path = entry_dir / name
    return path.read_text().strip() if path.exists() else ""


def upload_video(entry_dir: Path, privacy: str = "public") -> str:
    video_path = entry_dir / "video.mp4"
    if not video_path.exists():
        raise FileNotFoundError(f"{video_path} not found")

    title = _read(entry_dir, "title.txt")
    description = _read(entry_dir, "description.txt")
    tags_raw = _read(entry_dir, "tags.txt")
    tags = [t.strip() for t in tags_raw.split(",") if t.strip()][:15]

    body = {
        "snippet": {
            "title": title[:95] or "Bass Boosted Mix",
            "description": description,
            "tags": tags,
            # 10 = Music. Right category for bass-boost mixes.
            "categoryId": "10",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    yt = _yt_client()
    media = MediaFileUpload(
        str(video_path), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4"
    )
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    last_pct = -1
    while response is None:
        status, response = request.next_chunk()
        if status:
            pct = int(status.progress() * 100)
            if pct != last_pct:
                print(f"  upload {pct}%")
                last_pct = pct

    video_id = response["id"]

    thumb = entry_dir / "thumbnail.jpg"
    if thumb.exists():
        try:
            yt.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg"),
            ).execute()
        except Exception as e:
            print(f"  [warn] thumbnail upload failed: {e}")

    UPLOADED.mkdir(parents=True, exist_ok=True)
    archive_dir = UPLOADED / entry_dir.name
    entry_dir.rename(archive_dir)
    (archive_dir / "youtube_video_id.txt").write_text(video_id)

    return video_id
