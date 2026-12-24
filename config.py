"""Configuration and shared environment settings for Morning Briefing."""

import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import certifi
from dotenv import load_dotenv

KST = ZoneInfo("Asia/Seoul")


def kst_now() -> datetime:
    """Return current datetime in Asia/Seoul timezone."""
    return datetime.now(KST)

# Prevent curl_cffi SSL(77) error when certifi path contains non-ASCII characters on Windows
_ascii_ca = Path(tempfile.gettempdir()) / "morning_briefing_cacert.pem"
try:
    _src_ca = Path(certifi.where())
    if _src_ca.exists() and (not _ascii_ca.exists() or _ascii_ca.stat().st_size != _src_ca.stat().st_size):
        shutil.copyfile(_src_ca, _ascii_ca)
    os.environ.setdefault("CURL_CA_BUNDLE", str(_ascii_ca))
    os.environ.setdefault("SSL_CERT_FILE", str(_ascii_ca))
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(BASE_DIR / ".env", override=False)


def _clean_env(key: str, default: str = "") -> str:
    val = os.getenv(key, default)
    if val is None:
        return default
    val = val.strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        val = val[1:-1].strip()
    return val


# Google Auth / Drive / Sheets (Service Account preferred for zero-expiry; OAuth fallback)
GOOGLE_SERVICE_ACCOUNT_JSON = _clean_env("GOOGLE_SERVICE_ACCOUNT_JSON")
GOOGLE_CLIENT_ID = _clean_env("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = _clean_env("GOOGLE_CLIENT_SECRET")
GOOGLE_REFRESH_TOKEN = _clean_env("GOOGLE_REFRESH_TOKEN")
GOOGLE_DRIVE_FOLDER_ID = _clean_env("GOOGLE_DRIVE_FOLDER_ID")
GOOGLE_DRIVE_FILE_ID = _clean_env("GOOGLE_DRIVE_FILE_ID")
GOOGLE_SHEET_ID = _clean_env("GOOGLE_SHEET_ID")
GOOGLE_SHEET_RANGE = _clean_env("GOOGLE_SHEET_RANGE", "A:C") or "A:C"
BRIEFING_DRIVE_FILENAME = _clean_env("BRIEFING_DRIVE_FILENAME", "latest_briefing.md") or "latest_briefing.md"

# Optional financial / news API keys
FRED_API_KEY = _clean_env("FRED_API_KEY")
ECOS_API_KEY = _clean_env("ECOS_API_KEY")
FINNHUB_API_KEY = _clean_env("FINNHUB_API_KEY")
ALPHAVANTAGE_API_KEY = _clean_env("ALPHAVANTAGE_API_KEY")
NAVER_CLIENT_ID = _clean_env("NAVER_CLIENT_ID")
NAVER_CLIENT_SECRET = _clean_env("NAVER_CLIENT_SECRET")

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}
