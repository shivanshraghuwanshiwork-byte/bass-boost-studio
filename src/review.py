"""Queue a rendered mix for review.

A review entry is a directory under `review_queue/` that contains everything
a publish step (manual or automated) needs: the mp4, the thumbnail jpg,
title.txt, description.txt, tags.txt.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from src import paths
from src.metadata import VideoMetadata


def queue(
    video_path: Path,
    thumbnail_path: Path,
    meta: VideoMetadata,
    tracklist: list[dict],
) -> Path:
    paths.ensure_dirs()
    slug = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    entry = paths.REVIEW_QUEUE / slug
    entry.mkdir(parents=True, exist_ok=True)

    shutil.copy2(video_path, entry / "video.mp4")
    shutil.copy2(thumbnail_path, entry / "thumbnail.jpg")
    (entry / "title.txt").write_text(meta.title)
    (entry / "description.txt").write_text(meta.description)
    (entry / "tags.txt").write_text(", ".join(meta.tags))
    (entry / "tracklist.json").write_text(json.dumps(tracklist, indent=2))
    return entry
