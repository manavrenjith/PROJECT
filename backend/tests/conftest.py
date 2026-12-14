import os
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Enforce test environment variables before any application imports
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-unit-testing-32-chars-long"
os.environ["QDRANT_URL"] = ""
os.environ["QDRANT_API_KEY"] = ""
os.environ["LLM_PROVIDER"] = "gemini"
os.environ["GEMINI_API_KEY"] = ""
os.environ["GROQ_API_KEY"] = ""

from app.core.config import get_settings  # noqa: E402
get_settings.cache_clear()

from app.db.base import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
import app.db.models  # noqa: F401, E402
from app.main import app  # noqa: E402
from app.services.bm25 import get_bm25_service  # noqa: E402


def pytest_configure(config):
    """Pytest hook executed before test collection to ensure complete environment isolation."""
    os.environ["APP_ENV"] = "test"
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
    os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-unit-testing-32-chars-long"
    os.environ["QDRANT_URL"] = ""
    os.environ["QDRANT_API_KEY"] = ""
    os.environ["LLM_PROVIDER"] = "gemini"
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["GROQ_API_KEY"] = ""
    get_settings.cache_clear()


@pytest_asyncio.fixture(autouse=True)
async def init_test_db():
    """Create all database tables for test execution and tear down cleanly.
    
    Includes an absolute safety guard preventing any test execution against
    live Supabase or PostgreSQL environments.
    """
    db_url_str = str(engine.url).lower()
    if "supabase" in db_url_str or "postgresql" in db_url_str:
        raise RuntimeError(
            f"FATAL SAFETY ABORT: Pytest detected non-test database URL ({db_url_str}). "
            "Automated tests are strictly forbidden from executing against the development or production database."
        )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    # Clean in-memory BM25 index after each test to prevent cross-test leakage
    try:
        bm25 = get_bm25_service()
        bm25.clear()
    except Exception:
        pass

    # Reset in-memory gamification singleton cache after dropping DB tables
    try:
        from app.services.gamification import get_gamification_service

        gamification = get_gamification_service()
        gamification._badges_seeded = False
        gamification._badges_cache.clear()
    except Exception:
        pass


@pytest_asyncio.fixture
async def async_client():
    """Async HTTP test client fixture bound to the FastAPI application."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
