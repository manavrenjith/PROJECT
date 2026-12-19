"""Shared target guard for all database/Qdrant writer scripts.

Prints a secret-free TARGET line and refuses non-local database/Qdrant writes.
For --yes runs (require_demo_db=True), also requires database name 'padam_demo'
unless overridden via --allow-db-name.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import urlparse

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402

_ALLOWED_LOCAL_HOSTS = {"localhost", "127.0.0.1"}
_FORBIDDEN_SUBSTRINGS = (
    "supabase",
    "neon.tech",
    "rds.amazonaws.com",
    "elephantsql",
    "render.com",
    "railway.app",
    "azure",
    "qdrant.io",
)


def _read_dotenv_value(key: str) -> Optional[str]:
    """Read a key from backend/.env if present (never prints values)."""
    env_path = _BACKEND_DIR / ".env"
    if not env_path.exists():
        return None
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == key:
            return v.strip().strip('"').strip("'")
    return None


def _resolve_urls(
    database_url: Optional[str],
    qdrant_url: Optional[str],
    app_env: Optional[str],
) -> Tuple[str, str, str]:
    settings = get_settings()

    eff_db = database_url if database_url is not None else settings.DATABASE_URL
    # If running from repo root (so Pydantic env_file=".env" missed backend/.env),
    # check backend/.env when DATABASE_URL is not explicitly set in process env.
    if (
        database_url is None
        and "DATABASE_URL" not in os.environ
        and eff_db == "sqlite+aiosqlite:///./ktu_dev.db"
    ):
        dotenv_db = _read_dotenv_value("DATABASE_URL")
        if dotenv_db:
            eff_db = dotenv_db

    eff_qdrant = qdrant_url if qdrant_url is not None else (settings.QDRANT_URL or "")
    if qdrant_url is None and "QDRANT_URL" not in os.environ and not eff_qdrant:
        dotenv_q = _read_dotenv_value("QDRANT_URL")
        if dotenv_q:
            eff_qdrant = dotenv_q

    eff_env = (app_env if app_env is not None else settings.APP_ENV or "").strip().lower()
    return eff_db.strip(), eff_qdrant.strip(), eff_env


def format_target_line(database_url: str, qdrant_url: str) -> Tuple[str, str, str, str]:
    """Return (target_line, db_host, db_name, qdrant_host) without credentials."""
    db_lower = (database_url or "").lower()
    if db_lower.startswith("sqlite"):
        db_path = database_url.split(":///", 1)[-1] if ":///" in database_url else ":memory:"
        db_label = f"sqlite:{db_path}"
        db_host = "sqlite"
        db_name = db_path
    else:
        parsed_db = urlparse(database_url.replace("+asyncpg", "").replace("+psycopg", ""))
        db_host = (parsed_db.hostname or "<empty>").strip()
        db_port = parsed_db.port or 5432
        db_name = (parsed_db.path or "").lstrip("/") or "<empty>"
        db_label = f"{db_host}:{db_port}/{db_name}"

    if not qdrant_url:
        q_label = "none"
        q_host = ""
    else:
        parsed_q = urlparse(qdrant_url)
        q_host = (parsed_q.hostname or "<empty>").strip()
        q_port = parsed_q.port or (443 if parsed_q.scheme == "https" else 6333)
        q_label = f"{q_host}:{q_port}"

    return f"TARGET: {db_label}, qdrant {q_label}", db_host, db_name, q_host


def guard_target(
    *,
    database_url: Optional[str] = None,
    qdrant_url: Optional[str] = None,
    write: bool = True,
    require_demo_db: bool = False,
    allow_db_name: Optional[str] = None,
    app_env: Optional[str] = None,
) -> str:
    """Print TARGET line and enforce local-only (and optional padam_demo) write guards."""
    eff_db, eff_qdrant, eff_env = _resolve_urls(database_url, qdrant_url, app_env)
    target_line, db_host, db_name, q_host = format_target_line(eff_db, eff_qdrant)
    print(target_line)

    if not write:
        return target_line

    if eff_env in {"production", "prod", "staging"}:
        raise RuntimeError(f"Refusing to write when APP_ENV='{eff_env}'.")

    if not eff_db:
        raise RuntimeError("Refusing to write: DATABASE_URL is empty.")

    db_lower = eff_db.lower()
    for bad in _FORBIDDEN_SUBSTRINGS:
        if bad in db_lower:
            raise RuntimeError(
                f"Refusing to write: DATABASE_URL contains forbidden cloud/production token '{bad}'."
            )

    if db_host == "sqlite":
        if eff_env != "test":
            expected = allow_db_name or "padam_demo"
            if require_demo_db and db_name != expected:
                raise RuntimeError(
                    f"Refusing to write to SQLite '{db_name}' outside test env without --allow-db-name."
                )
    else:
        if db_host.lower() not in _ALLOWED_LOCAL_HOSTS:
            raise RuntimeError(
                f"Refusing to write to non-local database host '{db_host}'."
            )
        if require_demo_db:
            expected_db = (allow_db_name or "padam_demo").strip()
            if db_name != expected_db:
                raise RuntimeError(
                    f"Refusing to write to database '{db_name}' (expected '{expected_db}'; "
                    "pass --allow-db-name to override)."
                )

    if eff_qdrant:
        q_lower = eff_qdrant.lower()
        for bad in _FORBIDDEN_SUBSTRINGS:
            if bad in q_lower:
                raise RuntimeError(
                    f"Refusing to write: QDRANT_URL contains forbidden cloud token '{bad}'."
                )
        if q_host.lower() not in _ALLOWED_LOCAL_HOSTS:
            raise RuntimeError(
                f"Refusing to write to non-local Qdrant host '{q_host}'."
            )

    return target_line
