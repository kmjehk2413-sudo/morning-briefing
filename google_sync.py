"""Google Sheets portfolio reader and Google Drive briefing uploader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

import config
from chart_analyzer import normalize_ticker

SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
]

_HEADER_TOKENS = {
    "holdings",
    "holding",
    "보유종목",
    "보유 종목",
    "보유",
    "watchlist",
    "관심종목",
    "관심 종목",
    "관심",
    "keywords",
    "keyword",
    "키워드",
}


def has_service_account() -> bool:
    """Return True when GOOGLE_SERVICE_ACCOUNT_JSON is configured."""
    return bool(config.GOOGLE_SERVICE_ACCOUNT_JSON)


def has_oauth_credentials() -> bool:
    """Return True when either Service Account or OAuth refresh credentials are configured."""
    return has_service_account() or bool(
        config.GOOGLE_CLIENT_ID
        and config.GOOGLE_CLIENT_SECRET
        and config.GOOGLE_REFRESH_TOKEN
    )


def _load_service_account_info(raw_value: str) -> dict[str, Any]:
    candidate = raw_value.strip()
    if candidate.startswith("{"):
        return json.loads(candidate)
    path = Path(candidate)
    if not path.is_absolute():
        path = config.BASE_DIR / path
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    raise RuntimeError(
        "GOOGLE_SERVICE_ACCOUNT_JSON이 유효한 JSON 문자열도, 존재하는 파일 경로도 아닙니다."
    )


def _get_credentials() -> Any:
    if has_service_account():
        info = _load_service_account_info(config.GOOGLE_SERVICE_ACCOUNT_JSON)
        return service_account.Credentials.from_service_account_info(info, scopes=SCOPES)

    if config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET and config.GOOGLE_REFRESH_TOKEN:
        creds = Credentials(
            token=None,
            refresh_token=config.GOOGLE_REFRESH_TOKEN,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=config.GOOGLE_CLIENT_ID,
            client_secret=config.GOOGLE_CLIENT_SECRET,
            scopes=SCOPES,
        )
        creds.refresh(Request())
        return creds

    raise RuntimeError(
        "Google 인증 정보(GOOGLE_SERVICE_ACCOUNT_JSON 또는 OAuth 3종)가 설정되지 않았습니다."
    )


def _split_and_dedupe(cells: list[str], normalize_tickers: bool = False) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for raw in cells:
        for part in str(raw).split(","):
            val = part.strip()
            if not val:
                continue
            if normalize_tickers:
                val = normalize_ticker(val)
            if val not in seen:
                seen.add(val)
                items.append(val)
    return items


def load_portfolio_from_sheet(
    sheet_id: str | None = None,
    cell_range: str | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Read holdings (col A), watchlist (col B), and keywords (col C) from Google Sheets."""
    target_sheet_id = (sheet_id or config.GOOGLE_SHEET_ID).strip()
    if not target_sheet_id:
        raise ValueError("GOOGLE_SHEET_ID가 설정되지 않았습니다.")

    target_range = (cell_range or config.GOOGLE_SHEET_RANGE or "A:C").strip()
    creds = _get_credentials()
    service = build("sheets", "v4", credentials=creds, cache_discovery=False)
    result = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=target_sheet_id, range=target_range)
        .execute()
    )
    rows: list[list[Any]] = result.get("values", [])
    if not rows:
        return [], [], []

    first_row_lower = {str(c).strip().lower() for c in rows[0] if str(c).strip()}
    start_idx = 1 if (first_row_lower & _HEADER_TOKENS) else 0

    col_holdings: list[str] = []
    col_watchlist: list[str] = []
    col_keywords: list[str] = []

    for row in rows[start_idx:]:
        if len(row) >= 1 and str(row[0]).strip():
            col_holdings.append(str(row[0]))
        if len(row) >= 2 and str(row[1]).strip():
            col_watchlist.append(str(row[1]))
        if len(row) >= 3 and str(row[2]).strip():
            col_keywords.append(str(row[2]))

    return (
        _split_and_dedupe(col_holdings, normalize_tickers=True),
        _split_and_dedupe(col_watchlist, normalize_tickers=True),
        _split_and_dedupe(col_keywords, normalize_tickers=False),
    )


def _escape_drive_query(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _ensure_folder(drive_service: Any, folder_id: str | None, default_name: str = "MorningBriefing") -> str:
    target_id = (folder_id or config.GOOGLE_DRIVE_FOLDER_ID).strip()
    if target_id:
        return target_id

    q = (
        f"name = '{_escape_drive_query(default_name)}' "
        "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    resp = drive_service.files().list(q=q, spaces="drive", fields="files(id, name)", pageSize=1).execute()
    files = resp.get("files", [])
    if files:
        return str(files[0]["id"])

    created = (
        drive_service.files()
        .create(
            body={"name": default_name, "mimeType": "application/vnd.google-apps.folder"},
            fields="id",
        )
        .execute()
    )
    return str(created["id"])


def upload_briefing_to_drive(
    md_path: Path,
    filename: str | None = None,
    folder_id: str | None = None,
    file_id: str | None = None,
) -> dict[str, str]:
    """Update an existing Google Drive file in-place, or create inside target folder."""
    target_name = (filename or config.BRIEFING_DRIVE_FILENAME or md_path.name).strip()
    target_file_id = (file_id or config.GOOGLE_DRIVE_FILE_ID).strip()
    target_folder_id = (folder_id or config.GOOGLE_DRIVE_FOLDER_ID).strip()

    creds = _get_credentials()
    drive_service = build("drive", "v3", credentials=creds, cache_discovery=False)
    media = MediaFileUpload(str(md_path), mimetype="text/markdown", resumable=False)

    # Direct in-place update by known File ID (works with Service Account without quota issues)
    if target_file_id:
        updated = (
            drive_service.files()
            .update(fileId=target_file_id, media_body=media, fields="id, name, webViewLink")
            .execute()
        )
        return {
            "action": "updated",
            "file_id": str(updated.get("id", target_file_id)),
            "name": str(updated.get("name", target_name)),
            "folder_id": target_folder_id,
            "web_view_link": str(updated.get("webViewLink", "")),
        }

    resolved_folder_id = _ensure_folder(drive_service, target_folder_id)
    q = (
        f"name = '{_escape_drive_query(target_name)}' "
        f"and '{_escape_drive_query(resolved_folder_id)}' in parents and trashed = false"
    )
    resp = drive_service.files().list(q=q, spaces="drive", fields="files(id, name)", pageSize=1).execute()
    existing = resp.get("files", [])

    if existing:
        existing_id = str(existing[0]["id"])
        updated = (
            drive_service.files()
            .update(fileId=existing_id, media_body=media, fields="id, name, webViewLink")
            .execute()
        )
        return {
            "action": "updated",
            "file_id": str(updated.get("id", existing_id)),
            "name": str(updated.get("name", target_name)),
            "folder_id": resolved_folder_id,
            "web_view_link": str(updated.get("webViewLink", "")),
        }

    created = (
        drive_service.files()
        .create(
            body={"name": target_name, "parents": [resolved_folder_id]},
            media_body=media,
            fields="id, name, webViewLink",
        )
        .execute()
    )
    return {
        "action": "created",
        "file_id": str(created.get("id", "")),
        "name": str(created.get("name", target_name)),
        "folder_id": resolved_folder_id,
        "web_view_link": str(created.get("webViewLink", "")),
    }
