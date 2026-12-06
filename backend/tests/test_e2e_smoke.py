"""Unit tests for scripts.e2e_smoke safety checks and SKIPPED-without-LLM contract."""

import pytest

from app.core.config import Settings
from scripts.e2e_smoke import _has_llm_credentials, run_smoke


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
