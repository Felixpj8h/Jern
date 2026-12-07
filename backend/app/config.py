"""Settings read from the environment when the app starts.

Other modules read these as `config.NAME` when they run, rather than copying
them at import, so a test can change a setting with monkeypatch.
"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")
DB_PATH = Path(__file__).resolve().parent.parent / "workout_tracker.db"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")


# Fail closed: an unset APP_ENV means production. Development relaxes cookie,
# origin and docs settings, so it must be requested explicitly.
APP_ENV = os.getenv("APP_ENV", "").strip().lower() or "production"
if APP_ENV not in {"development", "production"}:
    raise RuntimeError(f"APP_ENV must be 'development' or 'production', not {APP_ENV!r}")
DOCS_ENABLED = os.getenv("ENABLE_API_DOCS", "true" if APP_ENV == "development" else "false").strip().lower() == "true"


configured_origins = [value.strip().rstrip("/") for value in os.getenv("ALLOWED_ORIGINS", "").split(",") if value.strip()]
development_origin_regex = (
    r"https?://(?:localhost|127\.0\.0\.1|10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|"
    r"172\.(?:1[6-9]|2\d|3[0-1])(?:\.\d{1,3}){2}|[a-z0-9-]+\.trycloudflare\.com)(?::\d+)?$"
    if APP_ENV == "development" else None
)


def check_production_origins() -> None:
    """Refuse to start in production unless PUBLIC_ORIGIN and ALLOWED_ORIGINS are exact HTTPS origins."""
    origin = urlsplit(os.getenv("PUBLIC_ORIGIN", ""))
    if origin.scheme != "https" or not origin.hostname or origin.username or origin.password or origin.path or origin.query or origin.fragment:
        raise RuntimeError("PUBLIC_ORIGIN must be an HTTPS origin without a path")
    for value in configured_origins:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
            raise RuntimeError("Production ALLOWED_ORIGINS must contain exact HTTPS origins")
