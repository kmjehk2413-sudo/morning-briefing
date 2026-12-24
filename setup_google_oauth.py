"""One-time interactive helper to generate a Google OAuth refresh token for Drive & Sheets."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

import config
import google_sync

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _build_client_config(client_id: str, client_secret: str) -> dict:
    return {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }


def _upsert_env_file(env_path: Path, updates: dict[str, str]) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = dict(updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            new_lines.append(f"{key}={remaining.pop(key)}")
        else:
            new_lines.append(line)

    for key, value in remaining.items():
        new_lines.append(f"{key}={value}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Google Drive & Sheets 연동용 OAuth Refresh Token 1회 발급 도우미"
    )
    parser.add_argument(
        "--client-secret-json",
        type=str,
        default="",
        help="Google Cloud Console에서 다운로드한 Desktop OAuth JSON 파일 경로",
    )
    parser.add_argument(
        "--save-env",
        action="store_true",
        help="발급받은 Client ID / Secret / Refresh Token을 로컬 .env 파일에 자동 저장",
    )
    args = parser.parse_args()

    if args.client_secret_json:
        json_path = Path(args.client_secret_json).expanduser().resolve()
        if not json_path.exists():
            print(f"[ERROR] 파일을 찾을 수 없습니다: {json_path}", file=sys.stderr)
            sys.exit(1)
        flow = InstalledAppFlow.from_client_secrets_file(str(json_path), google_sync.SCOPES)
    else:
        client_id = config.GOOGLE_CLIENT_ID or input("GOOGLE_CLIENT_ID 입력: ").strip()
        client_secret = config.GOOGLE_CLIENT_SECRET or input("GOOGLE_CLIENT_SECRET 입력: ").strip()
        if not client_id or not client_secret:
            print("[ERROR] GOOGLE_CLIENT_ID와 GOOGLE_CLIENT_SECRET이 필요합니다.", file=sys.stderr)
            sys.exit(1)
        flow = InstalledAppFlow.from_client_config(
            _build_client_config(client_id, client_secret),
            google_sync.SCOPES,
        )

    print("브라우저가 열리면 브리핑을 받을 Google 계정으로 로그인하고 권한을 허용해 주세요...")
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

    resolved_client_id = creds.client_id or ""
    resolved_client_secret = creds.client_secret or ""
    refresh_token = creds.refresh_token or ""

    if not refresh_token:
        print(
            "[ERROR] refresh_token을 받지 못했습니다. Google 계정 보안 설정에서 앱 권한을 삭제한 뒤 다시 시도해 주세요.",
            file=sys.stderr,
        )
        sys.exit(1)

    print("\n" + "=" * 60)
    print("발급 완료! 아래 3가지 값을 GitHub Secrets에 등록하세요:")
    print(f"GOOGLE_CLIENT_ID={resolved_client_id}")
    print(f"GOOGLE_CLIENT_SECRET={resolved_client_secret}")
    print(f"GOOGLE_REFRESH_TOKEN={refresh_token}")
    print("=" * 60)

    if args.save_env or os.getenv("SAVE_ENV", "").lower() == "true":
        env_path = config.BASE_DIR / ".env"
        _upsert_env_file(
            env_path,
            {
                "GOOGLE_CLIENT_ID": resolved_client_id,
                "GOOGLE_CLIENT_SECRET": resolved_client_secret,
                "GOOGLE_REFRESH_TOKEN": refresh_token,
            },
        )
        print(f"로컬 .env 저장 완료: {env_path}")


if __name__ == "__main__":
    main()
