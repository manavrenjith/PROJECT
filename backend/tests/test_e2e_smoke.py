"""Unit tests for scripts.e2e_smoke safety checks and SKIPPED-without-LLM contract."""

from pathlib import Path
import pytest

from app.core.config import Settings
from app.services.text_extractor import PDFTextExtractor
from scripts.e2e_smoke import (
    _has_llm_credentials,
    _read_providers_from_uvicorn_log,
    _with_rate_limit_backoff,
    run_smoke,
)
from scripts.ingest_demo_notes import build_synthetic_notes_pdf, ingest_demo_notes


def test_has_llm_credentials_checks_configured_provider():
    assert _has_llm_credentials(Settings(LLM_PROVIDER="gemini", GEMINI_API_KEY="")) is False
    assert _has_llm_credentials(Settings(LLM_PROVIDER="gemini", GEMINI_API_KEY="k-test")) is True
    assert _has_llm_credentials(Settings(LLM_PROVIDER="groq", GROQ_API_KEY="")) is False
    assert _has_llm_credentials(Settings(LLM_PROVIDER="groq", GROQ_API_KEY="g-test")) is True


@pytest.mark.asyncio
async def test_e2e_smoke_refuses_production_db():
    with pytest.raises(RuntimeError, match="Refusing"):
        await run_smoke(
            base_url="http://127.0.0.1:8000",
            email="demo_student_1@demo.padam.invalid",
            password="DemoOnlyPass123!",
            subject_code="CST401",
            with_llm=False,
            database_url="postgresql+asyncpg://user:pass@prod.supabase.co:5432/postgres",
        )


def test_build_synthetic_notes_pdf_extractable_for_demo_concepts():
    pdf_bytes = build_synthetic_notes_pdf()
    assert pdf_bytes.startswith(b"%PDF-1.4")
    extracted = PDFTextExtractor().extract_from_bytes(pdf_bytes)
    assert not extracted.is_empty
    assert extracted.total_pages == 5
    assert "A Star Search" in extracted.full_text
    assert "Alpha Beta Pruning" in extracted.full_text
    assert "Bayesian Networks" in extracted.full_text


@pytest.mark.asyncio
async def test_ingest_demo_notes_refuses_non_demo_and_missing_qdrant():
    with pytest.raises(RuntimeError, match="non-DEMO"):
        await ingest_demo_notes(
            subject_code="CST401",
            i_know_this_is_dev=True,
            database_url="sqlite+aiosqlite:///./dev_only.db",
            settings=Settings(APP_ENV="development", QDRANT_URL="http://127.0.0.1:6333"),
        )
    with pytest.raises(RuntimeError, match="QDRANT_URL"):
        await ingest_demo_notes(
            subject_code="DEMO101",
            i_know_this_is_dev=True,
            database_url="sqlite+aiosqlite:///./dev_only.db",
            settings=Settings(APP_ENV="development", QDRANT_URL=""),
        )


@pytest.mark.asyncio
async def test_smoke_rate_limit_backoff_retries_transient_429():
    calls = 0

    class FakeResp:
        def __init__(self, code: int):
            self.status_code = code

    async def flaky_call():
        nonlocal calls
        calls += 1
        return FakeResp(429 if calls < 3 else 200)

    res = await _with_rate_limit_backoff(
        flaky_call,
        is_retryable_result=lambda r: r.status_code == 429,
        delays=(0.0, 0.0, 0.0),
    )
    assert res.status_code == 200
    assert calls == 3


def test_read_providers_from_uvicorn_log_flags_mock(tmp_path: Path):
    log_p = tmp_path / "uvicorn.out.log"
    log_p.write_text("2026-12-09 [INFO] app.llm: Attempting response generation with provider 'groq'\n", encoding="utf-8")
    provs1, off1 = _read_providers_from_uvicorn_log(log_p, 0)
    assert provs1 == ["groq"]

    with log_p.open("a", encoding="utf-8") as fh:
        fh.write("2026-12-09 [WARNING] app.llm: All configured LLM providers failed; falling back to MockLLMProvider.\n")
        fh.write("2026-12-09 [INFO] app.exam_practice.service: Exam practice generated using LLM provider 'mock'.\n")
    provs2, _ = _read_providers_from_uvicorn_log(log_p, off1)
    assert "mock" in provs2


@pytest.mark.asyncio
async def test_startup_llm_warning_non_blocking_and_respects_test_env(caplog):
    import logging
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock, patch
    from app.main import warn_if_llm_misconfigured

    test_logger = logging.getLogger("test.startup.llm")

    # 1. APP_ENV=test -> no warning even with mock provider
    with caplog.at_level(logging.WARNING, logger="test.startup.llm"):
        await warn_if_llm_misconfigured(
            SimpleNamespace(APP_ENV="test", LLM_PROVIDER="mock"),
            test_logger,
        )
    assert len(caplog.records) == 0

    # 2. APP_ENV=development + mock provider -> 1 clear WARNING
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="test.startup.llm"):
        await warn_if_llm_misconfigured(
            SimpleNamespace(APP_ENV="development", LLM_PROVIDER="mock"),
            test_logger,
        )
    assert len(caplog.records) == 1
    assert "mock" in caplog.records[0].message.lower()

    # 3. APP_ENV=development + groq with missing model -> 1 clear WARNING, key never logged
    caplog.clear()
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {"data": [{"id": "qwen/qwen3-32b"}]}
    fake_client = MagicMock()
    fake_client.get = AsyncMock(return_value=fake_resp)
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=False)

    with patch("httpx.AsyncClient", return_value=fake_client):
        with caplog.at_level(logging.WARNING, logger="test.startup.llm"):
            await warn_if_llm_misconfigured(
                SimpleNamespace(
                    APP_ENV="development",
                    LLM_PROVIDER="groq",
                    GROQ_API_KEY="gsk_super_secret_do_not_log",
                    GROQ_MODEL="openai/gpt-oss-120b",
                ),
                test_logger,
            )
    assert len(caplog.records) == 1
    assert "openai/gpt-oss-120b" in caplog.records[0].message
    assert "gsk_super_secret_do_not_log" not in caplog.records[0].message

    # 4. APP_ENV=development + groq with available model -> 0 warnings
    caplog.clear()
    fake_resp.json.return_value = {"data": [{"id": "openai/gpt-oss-120b"}]}
    with patch("httpx.AsyncClient", return_value=fake_client):
        with caplog.at_level(logging.WARNING, logger="test.startup.llm"):
            await warn_if_llm_misconfigured(
                SimpleNamespace(
                    APP_ENV="development",
                    LLM_PROVIDER="groq",
                    GROQ_API_KEY="gsk_super_secret_do_not_log",
                    GROQ_MODEL="openai/gpt-oss-120b",
                ),
                test_logger,
            )
    assert len(caplog.records) == 0
