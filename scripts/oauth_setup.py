"""One-time Google OAuth flow for 808 Highway uploads.

    python scripts/oauth_setup.py

Produces credentials/token.json which auto-refreshes thereafter via
google-auth's creds.refresh(Request()). src/upload.py relies on that
auto-refresh and does NOT need to re-run this flow unless:

  - The SCOPES list below changes
  - The refresh token is revoked (manually, or because the OAuth consent
    screen is still in "Testing" mode — in that mode refresh tokens expire
    after 7 days. Set the consent screen to "In production" in Cloud Console
    to get long-lived refresh tokens.)

Re-running this script is idempotent and safe: if the stored token already
has all the requested scopes AND is valid (or refreshable), we return
without touching the browser.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from src.paths import CLIENT_SECRET, TOKEN_FILE

SCOPES: list[str] = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def _stored_scopes() -> set[str]:
    # Credentials.from_authorized_user_file echoes the SCOPES arg back as
    # creds.scopes — it does NOT report what's stored on disk. Read the raw
    # JSON to avoid the silent-no-op scope bug (see LRN-20260429-004).
    if not TOKEN_FILE.exists():
        return set()
    try:
        return set(json.loads(TOKEN_FILE.read_text()).get("scopes") or [])
    except (json.JSONDecodeError, OSError):
        return set()


def _run_consent_flow() -> Credentials:
    if not CLIENT_SECRET.exists():
        raise SystemExit(
            f"Missing {CLIENT_SECRET}. Copy client_secret.json from the "
            "Cloud Console OAuth Desktop client into credentials/."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    return flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
        include_granted_scopes="true",
    )


def get_credentials() -> Credentials:
    required = set(SCOPES)
    stored = _stored_scopes()
    missing = required - stored

    if TOKEN_FILE.exists() and missing:
        print(
            f"[oauth] stored token is missing required scopes.\n"
            f"[oauth]   granted on disk: {sorted(stored)}\n"
            f"[oauth]   required:        {sorted(required)}\n"
            f"[oauth]   missing:         {sorted(missing)}\n"
            "[oauth] launching browser consent flow to add them…"
        )
        creds = _run_consent_flow()
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(creds.to_json())
        return creds

    creds: Credentials | None = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json())
            return creds
        except RefreshError as e:
            print(f"[oauth] refresh failed: {e}. Falling back to browser consent…")
            creds = None

    print("[oauth] no usable token — launching browser consent flow…")
    creds = _run_consent_flow()
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json())
    return creds


def main() -> None:
    creds = get_credentials()
    youtube = build("youtube", "v3", credentials=creds)
    resp = youtube.channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        raise SystemExit(
            "Auth succeeded but no channel returned. Is a channel linked to this Google account?"
        )
    title = items[0]["snippet"]["title"]
    channel_id = items[0]["id"]
    print(f"Authenticated as: {title}  ({channel_id})")
    print(f"Token saved to:   {TOKEN_FILE}")
    print("Scopes granted:")
    for s in sorted(creds.scopes or []):
        print(f"  - {s}")
    missing = [s for s in SCOPES if s not in (creds.scopes or [])]
    if missing:
        print("\n[warn] These required scopes were NOT granted:")
        for s in missing:
            print(f"  - {s}")
        print("Re-run this script and grant them on the consent screen.")
        sys.exit(2)


if __name__ == "__main__":
    main()
