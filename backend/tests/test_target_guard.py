"""Tests for shared writer-script target guard (backend/scripts/_target_guard.py)."""

import pytest

from scripts._target_guard import guard_target


def test_supabase_url_refused_on_write(capsys):
    with pytest.raises(RuntimeError, match="supabase"):
        guard_target(
            database_url="postgresql+asyncpg://postgres:secret_pw@db.xyz.supabase.co:5432/postgres",
            qdrant_url="http://127.0.0.1:6335",
            write=True,
            require_demo_db=True,
            app_env="development",
        )
    out = capsys.readouterr().out
    assert "TARGET: db.xyz.supabase.co:5432/postgres, qdrant 127.0.0.1:6335" in out
    assert "secret_pw" not in out


def test_localhost_wrong_db_name_refused_without_allow_flag(capsys):
    with pytest.raises(RuntimeError, match="padam_demo"):
        guard_target(
            database_url="postgresql+asyncpg://user:pw123@127.0.0.1:5432/ktu_other",
            qdrant_url="http://localhost:6335",
            write=True,
            require_demo_db=True,
            app_env="development",
        )
    out = capsys.readouterr().out
    assert "TARGET: 127.0.0.1:5432/ktu_other, qdrant localhost:6335" in out
    assert "pw123" not in out


def test_localhost_wrong_db_name_allowed_with_override(capsys):
    line = guard_target(
        database_url="postgresql+asyncpg://user:pw123@localhost:5432/custom_local",
        qdrant_url="http://127.0.0.1:6335",
        write=True,
        require_demo_db=True,
        allow_db_name="custom_local",
        app_env="development",
    )
    assert line == "TARGET: localhost:5432/custom_local, qdrant 127.0.0.1:6335"
    assert "pw123" not in line


def test_padam_demo_target_passes(capsys):
    line = guard_target(
        database_url="postgresql+asyncpg://padam_demo:padam_demo_local@127.0.0.1:5435/padam_demo",
        qdrant_url="http://127.0.0.1:6335",
        write=True,
        require_demo_db=True,
        app_env="development",
    )
    assert line == "TARGET: 127.0.0.1:5435/padam_demo, qdrant 127.0.0.1:6335"
    out = capsys.readouterr().out
    assert "TARGET: 127.0.0.1:5435/padam_demo, qdrant 127.0.0.1:6335" in out
    assert "padam_demo_local" not in out


def test_dry_run_prints_target_without_writing(capsys):
    line = guard_target(
        database_url="postgresql+asyncpg://postgres:pw@db.xyz.supabase.co:5432/postgres",
        qdrant_url="",
        write=False,
        require_demo_db=True,
        app_env="development",
    )
    assert line == "TARGET: db.xyz.supabase.co:5432/postgres, qdrant none"
    assert "pw" not in capsys.readouterr().out
