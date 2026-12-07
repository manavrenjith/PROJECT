"""Unit tests for scripts.e2e_smoke safety checks and SKIPPED-without-LLM contract."""

import pytest

from app.core.config import Settings
from app.services.text_extractor import PDFTextExtractor
from scripts.e2e_smoke import _has_llm_credentials, _with_rate_limit_backoff, run_smoke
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
    assert extracted.total_pages == 2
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
