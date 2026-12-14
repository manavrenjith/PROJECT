from contextlib import asynccontextmanager
import logging
from typing import AsyncGenerator
from fastapi import FastAPI, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.core.config import get_settings, validate_production_config
from app.core.logging import (
    RequestLoggingMiddleware,
    request_id_ctx,
    setup_logging,
)
from app.core.security_headers import SecurityHeadersMiddleware
from app.db.session import close_database_connection
from app.schemas.health import HealthResponse, ReadinessResponse
from app.services.health import evaluate_system_health, evaluate_system_readiness
from app.services.llm.base import LLMProviderError


def _is_placeholder_secret(value: str) -> bool:
    clean = (value or "").strip()
    return (
        not clean
        or clean in {"changeme", "PASTE_YOUR_GROQ_KEY_HERE", "your-groq-api-key", "your-gemini-api-key"}
        or clean.startswith("your-")
        or clean.startswith("PASTE_")
    )


async def warn_if_llm_misconfigured(settings, logger: logging.Logger) -> None:
    """Log a single non-blocking WARNING at startup if the configured LLM provider/model
    cannot be confirmed available or will fall back to the mock provider.
    Skipped when APP_ENV == 'test'. Never logs secrets or raises.
    """
    if str(getattr(settings, "APP_ENV", "") or "").strip().lower() == "test":
        return

    try:
        import httpx

        provider = str(getattr(settings, "LLM_PROVIDER", "") or "").strip().lower()
        if provider == "mock" or provider not in ("gemini", "groq", "ollama"):
            logger.warning(
                "LLM startup warning: LLM_PROVIDER=%r will use or fall back to the mock provider.",
                provider,
            )
            return

        if provider == "groq":
            api_key = str(getattr(settings, "GROQ_API_KEY", "") or "").strip()
            model = str(getattr(settings, "GROQ_MODEL", "") or "").strip()
            if _is_placeholder_secret(api_key):
                logger.warning(
                    "LLM startup warning: LLM_PROVIDER=groq has no configured GROQ_API_KEY; requests may fall back to mock."
                )
                return
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get(
                        "https://api.groq.com/openai/v1/models",
                        headers={"Authorization": f"Bearer {api_key}"},
                    )
                if resp.status_code != 200:
                    logger.warning(
                        "LLM startup warning: Could not confirm Groq model '%s' availability (HTTP %s).",
                        model,
                        resp.status_code,
                    )
                    return
                data = resp.json().get("data") or []
                model_ids = {m.get("id") for m in data if isinstance(m, dict) and m.get("id")}
                if model and model not in model_ids:
                    logger.warning(
                        "LLM startup warning: Configured GROQ_MODEL '%s' was not found in Groq account models.",
                        model,
                    )
            except Exception as exc:
                logger.warning(
                    "LLM startup warning: Could not confirm Groq model '%s' availability (%s).",
                    model,
                    type(exc).__name__,
                )
            return

        if provider == "gemini":
            api_key = str(getattr(settings, "GEMINI_API_KEY", "") or "").strip()
            model = str(getattr(settings, "GEMINI_MODEL", "") or "").strip()
            if _is_placeholder_secret(api_key):
                logger.warning(
                    "LLM startup warning: LLM_PROVIDER=gemini has no configured GEMINI_API_KEY; requests may fall back to mock."
                )
                return
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model}",
                        params={"key": api_key},
                    )
                if resp.status_code != 200:
                    logger.warning(
                        "LLM startup warning: Could not confirm Gemini model '%s' availability (HTTP %s).",
                        model,
                        resp.status_code,
                    )
            except Exception as exc:
                logger.warning(
                    "LLM startup warning: Could not confirm Gemini model '%s' availability (%s).",
                    model,
                    type(exc).__name__,
                )
            return

        if provider == "ollama":
            base_url = str(getattr(settings, "OLLAMA_BASE_URL", "") or "http://localhost:11434").rstrip("/")
            model = str(getattr(settings, "OLLAMA_MODEL", "") or "").strip()
            try:
                async with httpx.AsyncClient(timeout=2.0) as client:
                    resp = await client.get(f"{base_url}/api/tags")
                if resp.status_code != 200:
                    logger.warning(
                        "LLM startup warning: Could not confirm Ollama model '%s' availability (HTTP %s).",
                        model,
                        resp.status_code,
                    )
                    return
                models = resp.json().get("models") or []
                names = {m.get("name") for m in models if isinstance(m, dict) and m.get("name")}
                if model and model not in names and f"{model}:latest" not in names:
                    logger.warning(
                        "LLM startup warning: Configured OLLAMA_MODEL '%s' was not found in local Ollama tags.",
                        model,
                    )
            except Exception as exc:
                logger.warning(
                    "LLM startup warning: Could not confirm Ollama model '%s' availability (%s).",
                    model,
                    type(exc).__name__,
                )
    except Exception as exc:
        logger.warning("LLM startup warning check skipped due to unexpected error (%s).", type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Lifespan context manager for startup and graceful shutdown tasks."""
    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    logger = logging.getLogger("app.lifecycle")
    logger.info(f"Starting {settings.APP_NAME} [Environment: {settings.APP_ENV}]")

    # Validate production configuration on startup
    validate_production_config(settings)

    # Non-blocking startup warning if LLM provider/model is unavailable or falls back to mock
    await warn_if_llm_misconfigured(settings, logger)

    # Ensure database schema is up-to-date (e.g. notifications table)
    try:
        from app.db.base import Base
        from app.db.session import engine
        import app.db.models  # noqa: F401
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except Exception as e:
        logger.warning(f"Database schema auto-check notice: {e}")

    # Pre-warm Embedding Service to eliminate cold-start inference lag
    try:
        from app.services.embedding import get_embedding_service
        import asyncio
        emb_service = get_embedding_service()
        await asyncio.to_thread(emb_service.generate_query_embedding, "KTU academic syllabus concepts")
        logger.info("SentenceTransformer embedding model pre-warmed successfully.")
    except Exception as emb_err:
        logger.warning(f"Embedding pre-warming notice: {emb_err}")

    yield

    logger.info("Shutting down application and terminating database connection pools...")
    await close_database_connection()
    logger.info("Cleanup complete. Application shutdown successfully.")


def create_application() -> FastAPI:
    """Factory creating and configuring the production FastAPI instance."""
    settings = get_settings()

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        docs_url="/docs" if settings.APP_ENV != "production" or settings.DEBUG else None,
        redoc_url="/redoc" if settings.APP_ENV != "production" or settings.DEBUG else None,
        openapi_url="/openapi.json" if settings.APP_ENV != "production" or settings.DEBUG else None,
        lifespan=lifespan,
    )

    # 1. Logging and Request ID Middleware
    app.add_middleware(RequestLoggingMiddleware)

    # 2. Security Headers Middleware
    app.add_middleware(SecurityHeadersMiddleware)

    # 3. CORS Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 4. Global Exception Handlers
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        req_id = request_id_ctx.get("-")
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.status_code,
                    "message": exc.detail,
                    "request_id": req_id,
                }
            },
            headers={"X-Request-ID": req_id, **(getattr(exc, "headers", None) or {})},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        req_id = request_id_ctx.get("-")
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "message": "Validation error in request parameters or body",
                    "details": jsonable_encoder(exc.errors()),
                    "request_id": req_id,
                }
            },
            headers={"X-Request-ID": req_id},
        )

    @app.exception_handler(SQLAlchemyError)
    async def sqlalchemy_exception_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        req_id = request_id_ctx.get("-")
        logger = logging.getLogger("app.db")
        logger.error(f"Database error during request {request.method} {request.url.path}: {exc}", exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": status.HTTP_500_INTERNAL_SERVER_ERROR,
                    "message": "A database error occurred. Please try again later.",
                    "request_id": req_id,
                }
            },
            headers={"X-Request-ID": req_id},
        )

    @app.exception_handler(LLMProviderError)
    async def llm_provider_exception_handler(request: Request, exc: LLMProviderError) -> JSONResponse:
        req_id = request_id_ctx.get("-")
        logger = logging.getLogger("app.llm")
        logger.error(f"External LLM Provider error: {exc}", exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error": {
                    "code": status.HTTP_503_SERVICE_UNAVAILABLE,
                    "message": "AI service temporarily unavailable. Please try again later.",
                    "request_id": req_id,
                }
            },
            headers={"X-Request-ID": req_id},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        req_id = request_id_ctx.get("-")
        logger = logging.getLogger("app.error")
        logger.error(f"Unhandled server error: {exc}", exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": status.HTTP_500_INTERNAL_SERVER_ERROR,
                    "message": "An unexpected error occurred. Please try again.",
                    "request_id": req_id,
                }
            },
            headers={"X-Request-ID": req_id},
        )

    # 5. Mount Routers
    app.include_router(api_router)

    # 6. Root and Health/Readiness Probes
    @app.get("/health", tags=["Health"], response_model=HealthResponse)
    async def root_health() -> HealthResponse:
        """Process liveness and database probe."""
        return await evaluate_system_health()

    @app.get("/ready", tags=["Health"], response_model=ReadinessResponse)
    async def root_ready(response: Response) -> ReadinessResponse:
        """Production dependency readiness probe."""
        is_ready, result = await evaluate_system_readiness()
        if not is_ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return result

    @app.get("/", tags=["Root"])
    async def root_status():
        return {
            "name": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "status": "running",
            "environment": settings.APP_ENV,
            "docs": "/docs" if settings.APP_ENV != "production" or settings.DEBUG else None,
        }

    return app


app = create_application()
