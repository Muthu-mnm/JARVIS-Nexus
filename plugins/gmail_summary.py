"""JARVIS plugin: Gmail daily morning summary on first open each day."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import threading

from core import gemini

PLUGIN = {
    "name": "gmail_summary",
    "description": (
        "Connects to Gmail (read-only) and summarizes recent/unread emails from the last 24 hours. "
        "Also runs automatically once each morning when JARVIS opens."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "force": {
                "type": "BOOLEAN",
                "description": "If true, fetch and summarize today's emails even if already summarized today.",
            },
            "max_emails": {
                "type": "INTEGER",
                "description": "Maximum number of recent emails to summarize (default 15).",
            },
        },
    },
}

_BASE_DIR = Path(__file__).resolve().parent.parent
_CONFIG_DIR = _BASE_DIR / "config"
_CREDS_FILE = _CONFIG_DIR / "gmail_credentials.json"
_TOKEN_FILE = _CONFIG_DIR / "gmail_token.json"
_STATE_FILE = _CONFIG_DIR / "gmail_summary_state.json"
_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def _already_summarized_today() -> bool:
    if not _STATE_FILE.exists():
        return False
    try:
        data = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
        return data.get("last_date") == date.today().isoformat()
    except Exception:
        return False


def _mark_summarized_today() -> None:
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(
        json.dumps({"last_date": date.today().isoformat()}, indent=2),
        encoding="utf-8",
    )


def _get_gmail_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if _TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(_TOKEN_FILE), _SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not _CREDS_FILE.exists():
                raise FileNotFoundError(
                    f"Missing Gmail OAuth client file at {_CREDS_FILE}. "
                    "Download OAuth Desktop credentials JSON from Google Cloud Console and save it there."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(_CREDS_FILE), _SCOPES)
            creds = flow.run_local_server(port=0)
        _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        _TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _fetch_and_summarize(max_emails: int = 15, player=None) -> str:
    service = _get_gmail_service()
    res = (
        service.users()
        .messages()
        .list(userId="me", q="newer_than:1d", maxResults=max_emails)
        .execute()
    )
    messages = res.get("messages", [])
    if not messages:
        summary = "No new emails in the last 24 hours."
        _mark_summarized_today()
        if player:
            player.show_content("Morning Gmail Summary", summary)
        return summary

    snippets: list[str] = []
    for m in messages:
        msg = (
            service.users()
            .messages()
            .get(
                userId="me",
                id=m["id"],
                format="metadata",
                metadataHeaders=["From", "Subject", "Date"],
            )
            .execute()
        )
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        sender = headers.get("From", "Unknown")
        subject = headers.get("Subject", "(No subject)")
        snippet = msg.get("snippet", "")
        snippets.append(f"- From: {sender} | Subject: {subject} | Snippet: {snippet}")

    prompt = (
        "Summarize these emails from the last 24 hours into a concise, scannable morning briefing. "
        "Group by urgent/actionable items first, then general updates:\n\n"
        + "\n".join(snippets)
    )
    summary = gemini.text(prompt, tier=gemini.FAST) or "\n".join(snippets[:8])
    _mark_summarized_today()
    if player:
        player.show_content("Morning Gmail Summary", summary)
    return summary


def check_morning_summary(player=None) -> None:
    """Run once per day in the background when JARVIS opens."""
    if _already_summarized_today() or not _CREDS_FILE.exists():
        return

    def _worker():
        try:
            _fetch_and_summarize(max_emails=15, player=player)
        except Exception as e:
            if player:
                player.write_log(f"[Gmail] Morning summary skipped: {e}")

    threading.Thread(target=_worker, daemon=True).start()


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    force = bool(params.get("force", False))
    max_emails = int(params.get("max_emails", 15) or 15)

    if not force and _already_summarized_today():
        return "Today's Gmail summary has already been generated. Pass force=true to refresh."

    if not _CREDS_FILE.exists():
        return (
            f"Gmail is not connected yet. Place your Google OAuth Desktop credentials JSON at "
            f"{_CREDS_FILE}, then ask me to summarize your Gmail."
        )

    def _worker():
        try:
            _fetch_and_summarize(max_emails=max_emails, player=player)
        except Exception as e:
            if player:
                player.write_log(f"[Gmail] Summary failed: {e}")

    threading.Thread(target=_worker, daemon=True).start()
    return "Fetching and summarizing your recent Gmail messages now."
