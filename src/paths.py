"""Canonical filesystem layout for bass-boost-studio.

Everything anchors off the project root so the tool runs from any cwd.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LIBRARY = ROOT / "library"
LIBRARY_NCS = LIBRARY / "ncs"
LIBRARY_PIXABAY = LIBRARY / "pixabay"
LIBRARY_MANUAL = LIBRARY / "manual"
LIBRARY_YT = LIBRARY / "yt_audio_library"

OUTPUT = ROOT / "output"
REVIEW_QUEUE = ROOT / "review_queue"
ASSETS = ROOT / "assets"
CREDENTIALS = ROOT / "credentials"

CONFIG_FILE = ROOT / "config.yaml"
ENV_FILE = ROOT / ".env"

CLIENT_SECRET = CREDENTIALS / "client_secret.json"
TOKEN_FILE = CREDENTIALS / "token.json"
UPLOADED = ROOT / "uploaded"


def ensure_dirs() -> None:
    for d in (
        LIBRARY_NCS,
        LIBRARY_PIXABAY,
        LIBRARY_MANUAL,
        LIBRARY_YT,
        OUTPUT,
        REVIEW_QUEUE,
        ASSETS / "images",
        ASSETS / "fonts",
        CREDENTIALS,
    ):
        d.mkdir(parents=True, exist_ok=True)
