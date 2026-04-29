"""Walk review_queue/ and upload approved entries to YouTube.

Usage:
  python scripts/approve.py                # interactive walkthrough of queue
  python scripts/approve.py <entry_id>     # upload a specific entry
  python scripts/approve.py <entry_id> --reject    # reject instead

Uploads are PUBLIC by default. Use --unlisted to stage first.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich import print as rprint
from rich.prompt import Prompt

from src import paths
from src.upload import upload_video


def _reject(entry_dir: Path) -> None:
    rejected = paths.ROOT / "rejected"
    rejected.mkdir(exist_ok=True)
    shutil.move(str(entry_dir), str(rejected / entry_dir.name))
    rprint("  [red]rejected[/red]")


def _approve(entry_dir: Path, privacy: str) -> None:
    title = (entry_dir / "title.txt").read_text().strip() if (entry_dir / "title.txt").exists() else entry_dir.name
    rprint(f"  [cyan]uploading[/cyan] ({privacy}) — {title}")
    video_id = upload_video(entry_dir, privacy=privacy)
    rprint(f"  [green]uploaded[/green]  https://youtu.be/{video_id}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("entry_id", nargs="?", help="specific queue entry id")
    parser.add_argument("--reject", action="store_true")
    parser.add_argument(
        "--unlisted",
        action="store_true",
        help="upload as unlisted instead of public (default is public)",
    )
    args = parser.parse_args()

    paths.ensure_dirs()
    privacy = "unlisted" if args.unlisted else "public"

    if args.entry_id:
        entry_dir = paths.REVIEW_QUEUE / args.entry_id
        if not entry_dir.exists():
            raise SystemExit(f"no such queue entry: {args.entry_id}")
        if args.reject:
            _reject(entry_dir)
        else:
            _approve(entry_dir, privacy)
        return

    entries = sorted(p for p in paths.REVIEW_QUEUE.iterdir() if p.is_dir())
    if not entries:
        rprint("[yellow]no entries in review_queue/[/yellow]")
        return

    for entry in entries:
        title = (entry / "title.txt").read_text().strip() if (entry / "title.txt").exists() else entry.name
        rprint(f"\n[bold cyan]{entry.name}[/bold cyan]  {title}")
        rprint(f"  video: {entry / 'video.mp4'}")
        rprint(f"  thumb: {entry / 'thumbnail.jpg'}")
        choice = Prompt.ask("action", choices=["a", "r", "s"], default="s")
        if choice == "a":
            _approve(entry, privacy)
        elif choice == "r":
            _reject(entry)
        else:
            rprint("  [dim]skipped[/dim]")


if __name__ == "__main__":
    main()
