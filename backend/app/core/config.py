import json
from functools import lru_cache
from typing import Any, Dict, List, Optional, Union
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Production application settings loaded from environment or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application
    APP_ENV: str = Field(default="development", description="Environment: development, staging, production, test")
    APP_NAME: str = Field(default="KTU AI Academic Assistant Backend", description="Service application name")
    APP_VERSION: str = Field(default="1.0.0", description="Semantic application version")
    DEBUG: bool = Field(default=False, description="Debug mode flag")

    # Server Binding
    HOST: str = Field(default="0.0.0.0", description="Host address to bind")
    PORT: int = Field(default=8000, description="Port number to bind, supports $PORT in cloud environments")

    # Database
    DATABASE_URL: str = Field(
        default="sqlite+aiosqlite:///./ktu_dev.db",
        description="Async SQLAlchemy database connection URL (postgresql+asyncpg://... or sqlite+aiosqlite:///...)",
    )
    DATABASE_POOL_SIZE: int = Field(default=10, description="Database connection pool size")
    DATABASE_MAX_OVERFLOW: int = Field(default=20, description="Max overflow connections beyond pool size")
    DATABASE_POOL_TIMEOUT: int = Field(default=30, description="Pool connection acquisition timeout in seconds")
    DATABASE_POOL_RECYCLE: int = Field(default=1800, description="Database connection recycling interval in seconds (default 1800s / 30m)")

    # Rate Limiting
    RATE_LIMIT_ENABLED: bool = Field(default=True, description="Enable API rate limiting")
    RATE_LIMIT_REQUESTS_PER_MINUTE: int = Field(default=60, description="Default max requests per minute")
    RATE_LIMIT_EXPENSIVE_PER_MINUTE: int = Field(default=20, description="Max requests per minute for expensive operations")
    ALLOW_WILDCARD_CORS_PROD: bool = Field(default=False, description="Explicit override to allow wildcard CORS in production")

    # Security & JWT
    JWT_SECRET_KEY: str = Field(
        default="dev-secret-key-for-local-testing-only-replace-in-prod-12345",
        description="Secret key for signing and validating JWT tokens",
    )
    JWT_ALGORITHM: str = Field(default="HS256", description="Algorithm used to sign JWTs")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, description="Access token expiration window in minutes")

    # CORS
    CORS_ORIGINS: Union[List[str], str] = Field(
        default=["http://localhost:5173", "http://localhost:3000", "http://127.0.0.1:5173"],
        description="Allowed CORS origins as list or comma-separated string",
    )

    # Logging
    LOG_LEVEL: str = Field(default="INFO", description="Application log level (DEBUG, INFO, WARNING, ERROR, CRITICAL)")

    # Cloud Object Storage (S3 / MinIO / Cloudflare R2 / Supabase)
    STORAGE_BUCKET: str = Field(
        default="ktu-documents",
        description="Cloud object storage target bucket name",
    )
    STORAGE_ENDPOINT: Optional[str] = Field(
        default=None,
        description="Custom cloud storage endpoint URL (e.g., https://s3.amazonaws.com or MinIO or R2)",
    )
    STORAGE_ACCESS_KEY: Optional[str] = Field(
        default=None,
        description="Access key ID for cloud object storage",
    )
    STORAGE_SECRET_KEY: Optional[str] = Field(
        default=None,
        description="Secret access key for cloud object storage",
    )
    STORAGE_REGION: str = Field(
        default="us-east-1",
        description="Cloud object storage region",
    )

    # Supabase Direct Storage (Fallback / Direct REST integration)
    SUPABASE_URL: Optional[str] = Field(
        default=None,
        description="Supabase project URL",
    )
    SUPABASE_BUCKET: Optional[str] = Field(
        default=None,
        description="Supabase storage bucket name override",
    )
    SUPABASE_SERVICE_KEY: Optional[str] = Field(
        default=None,
        description="Supabase service role key for admin storage operations",
    )

    # Document upload limits
    MAX_FILE_SIZE_BYTES: int = Field(
        default=50 * 1024 * 1024,
        description="Maximum allowed document upload size in bytes (default 50MB)",
    )

    # Phase 4A - RAG & Vector Database
    EMBEDDING_MODEL_NAME: str = Field(
        default="BAAI/bge-small-en-v1.5",
        description="Pretrained sentence-transformers embedding model name or path",
    )
    QDRANT_URL: Optional[str] = Field(
        default=None,
        description="Qdrant Cloud or local cluster URL",
    )
    QDRANT_API_KEY: Optional[str] = Field(
        default=None,
        description="API key for Qdrant Cloud",
    )
    QDRANT_COLLECTION_NAME: str = Field(
        default="ktu_s7_knowledge",
        description="Target Qdrant vector collection name",
    )
    CHUNK_SIZE: int = Field(
        default=800,
        description="Target chunk character size for text splitter",
    )
    CHUNK_OVERLAP: int = Field(
        default=150,
        description="Overlap character count between consecutive chunks",
    )

    # Phase 4B - Hybrid Retrieval & Search
    RETRIEVAL_DEFAULT_TOP_K: int = Field(
        default=5,
        description="Default number of search results retrieved",
    )
    RETRIEVAL_VECTOR_WEIGHT: float = Field(
        default=0.7,
        description="Default weight for vector search score in hybrid fusion (0.0 to 1.0)",
    )
    RETRIEVAL_BM25_WEIGHT: float = Field(
        default=0.3,
        description="Default weight for BM25 keyword search score in hybrid fusion (0.0 to 1.0)",
    )

    # Phase 5.2 - Retrieval Relevance Validation & Grounding
    RETRIEVAL_MIN_SCORE: float = Field(
        default=0.50,
        description="Minimum hybrid relevance score required for a chunk to be accepted",
    )
    RETRIEVAL_MIN_RESULTS: int = Field(
        default=1,
        description="Minimum number of validated chunks required to invoke the LLM",
    )
    RETRIEVAL_MAX_CONTEXT_CHUNKS: int = Field(
        default=4,
        description="Maximum number of validated chunks sent in the LLM context",
    )
    GROUNDING_EXCLUDE_DOCUMENT_TYPES: str = Field(
        default="syllabus,pyq,question_paper",
        description="Comma-separated document_type values excluded from non-PYQ grounding retrieval",
    )

    @property
    def excluded_grounding_document_types(self) -> List[str]:
        """Return normalized lowercase document_type exclusions for non-PYQ grounding."""
        return [
            item.strip().lower()
            for item in (self.GROUNDING_EXCLUDE_DOCUMENT_TYPES or "").split(",")
            if item.strip()
        ]

    # Phase 5 - LLM Integration & Chat Assistant
    LLM_PROVIDER: str = Field(
        default="gemini",
        description="Active LLM provider: 'gemini', 'groq', 'ollama', or 'mock'",
    )
    GEMINI_API_KEY: Optional[str] = Field(
        default=None,
        description="Google Gemini API key",
    )
    GEMINI_MODEL: str = Field(
        default="gemini-3.1-flash-lite",
        description="Gemini model name (e.g. gemini-3.1-flash-lite, gemini-3-flash-preview)",
    )
    GROQ_API_KEY: Optional[str] = Field(
        default=None,
        description="Groq API key for Llama model fallback",
    )
    GROQ_MODEL: str = Field(
        default="llama-3.3-70b-versatile",
        description="Groq model name (e.g. llama-3.3-70b-versatile, llama-3.1-8b-instant)",
    )
    OLLAMA_BASE_URL: str = Field(
        default="http://localhost:11434",
        description="Ollama local server endpoint URL",
    )
    OLLAMA_MODEL: str = Field(
        default="llama3",
        description="Ollama local model name",
    )
    LLM_TEMPERATURE: float = Field(
        default=0.3,
        description="Sampling temperature for academic reasoning",
    )
    LLM_MAX_TOKENS: int = Field(
        default=4096,
        description="Maximum tokens for LLM completion",
    )

    # Phase 6C - Quiz & Knowledge Check Engine
    QUIZ_DEFAULT_QUESTION_COUNT: int = Field(
        default=5,
        description="Default number of questions in an AI knowledge check",
    )
    QUIZ_DEFAULT_ESTIMATED_MINUTES: int = Field(
        default=15,
        description="Default estimated completion time in minutes",
    )
    QUIZ_PASSING_PERCENTAGE: float = Field(
        default=70.0,
        description="Percentage threshold below which a topic is identified as needing review",
    )
    QUIZ_SHORT_ANSWER_PASS_SCORE: float = Field(
        default=0.6,
        description="Minimum score threshold for short answers to be marked correct",
    )
    DAILY_TASK_PASSING_THRESHOLD: float = Field(
        default=70.0,
        description="Minimum score percentage required to pass a daily task verification test",
    )
    DAILY_TASK_VERIFICATION_QUESTION_COUNT: int = Field(
        default=5,
        description="Default number of questions in a daily task verification test",
    )

    # Phase 6E - Adaptive Learning & Study Planning
    ADAPTIVE_RECENT_DAYS: int = Field(
        default=3,
        description="Threshold in days to classify learning activity as recent",
    )
    ADAPTIVE_AGING_DAYS: int = Field(
        default=14,
        description="Threshold in days to classify learning activity as aging before it is marked old",
    )
    ADAPTIVE_DEFAULT_MINUTES: int = Field(
        default=15,
        description="Default estimated duration in minutes for adaptive study recommendations",
    )
    ADAPTIVE_MAX_RECOMMENDATIONS: int = Field(
        default=3,
        description="Maximum number of ordered recommendations to return",
    )
    ADAPTIVE_STUDY_PLAN_DAYS: int = Field(
        default=7,
        description="Default duration horizon in days for personalized study plan",
    )

    # Phase 6F - Exam Preparation & PYQ Practice Engine
    EXAM_PRACTICE_DEFAULT_QUESTION_COUNT: int = Field(
        default=10,
        description="Default number of questions for exam practice sessions",
    )
    EXAM_PRACTICE_MIN_QUESTION_COUNT: int = Field(
        default=5,
        description="Minimum allowed questions for exam practice sessions",
    )
    EXAM_PRACTICE_MAX_QUESTION_COUNT: int = Field(
        default=20,
        description="Maximum allowed questions for exam practice sessions",
    )

    # Adaptive Foundations (Event Logging & Experiments)
    ENABLE_ANSWER_EVENT_LOGGING: bool = Field(
        default=True,
        description="Enable non-blocking AnswerEvent logging on answer submissions",
    )
    ENABLE_ADAPTIVE_EXPERIMENTS: bool = Field(
        default=False,
        description="Enable adaptive experiment arm routing (defaults OFF)",
    )
    ENABLE_QUESTION_BANK_CAPTURE: bool = Field(
        default=False,
        description="Capture newly generated quiz questions as DRAFT question_bank_items (defaults OFF)",
    )
    ENABLE_ADAPTIVE_PLAN: bool = Field(
        default=False,
        description="Enable exam-aware adaptive study plan endpoint GET /api/v1/adaptive/plan (defaults OFF)",
    )
    ENABLE_MASTERY_GAMIFICATION: bool = Field(
        default=False,
        description="Enable mastery-based XP, review-day streaks, and evidence badges (defaults OFF)",
    )
    MASTERY_DAILY_XP_CAP: int = Field(
        default=100,
        description="Daily cap on mastery XP awarded per UTC day",
    )
    MASTERY_CALIBRATION_WINDOW: int = Field(
        default=20,
        description="Number of recent confidence-rated answers used for Brier calibration score",
    )
    MASTERY_CALIBRATED_THRESHOLD: float = Field(
        default=0.80,
        description="Minimum 1-Brier calibration score over window required for CALIBRATED badge",
    )
    ENABLE_HINT_TUTOR: bool = Field(
        default=False,
        description="Enable grounded hint-ladder tutor endpoint POST /api/v1/tutor/hint (defaults OFF)",
    )
    ENABLE_CONCEPT_TARGETED_PRACTICE: bool = Field(
        default=False,
        description="Enable optional concept_id targeting in exam-practice generation (defaults OFF)",
    )
    ENABLE_BANK_SERVING: bool = Field(
        default=False,
        description="Serve reviewed question_bank_items first when concept_id is targeted in exam practice (defaults OFF)",
    )
    HINT_TUTOR_MAX_REQUESTS_PER_QUESTION: int = Field(
        default=8,
        description="Maximum hint requests per (user, question) within the rate-limit window",
    )
    HINT_TUTOR_RATE_WINDOW_SECONDS: int = Field(
        default=300,
        description="Sliding rate-limit window in seconds per (user, question) for hint tutor",
    )
    HINT_TUTOR_MAX_LEVEL_QUIZ: int = Field(
        default=4,
        ge=1,
        le=4,
        description="Maximum hint level allowed for quiz questions",
    )
    HINT_TUTOR_MAX_LEVEL_EXAM_PRACTICE: int = Field(
        default=4,
        ge=1,
        le=4,
        description="Maximum hint level allowed for exam_practice questions",
    )
    HINT_TUTOR_MAX_LEVEL_DAILY_TASK: int = Field(
        default=3,
        ge=1,
        le=4,
        description="Maximum hint level allowed for daily_task verification questions",
    )
    ADAPTIVE_PLAN_MIN_EVENTS: int = Field(
        default=20,
        description="Minimum answer events in the subject before the scheduler plan is considered reliable",
    )
    ADAPTIVE_PLAN_DEFAULT_MINUTES: int = Field(
        default=45,
        description="Default daily study minutes budget for adaptive plan",
    )
    ADAPTIVE_PLAN_MAX_ITEMS: int = Field(
        default=8,
        description="Maximum number of study items returned in an adaptive plan",
    )
    ADAPTIVE_PLAN_SHRINKAGE_MODE: str = Field(
        default="empirical_bayes",
        description="Scheduler weight shrinkage rule: 'empirical_bayes' (P5e rule) or 'fixed'",
    )
    ADAPTIVE_PLAN_SHRINKAGE_MAX_K: float = Field(
        default=64.0,
        description="Upper bound (or fixed pseudo-count when mode='fixed') for scheduler weight shrinkage",
    )
    ADAPTIVE_PLAN_LOW_CONFIDENCE_MIN_K: float = Field(
        default=16.0,
        description="Minimum shrinkage pseudo-count applied when PYQ weight confidence is low",
    )
    EXAM_CHOICE_DISCOUNT: bool = Field(
        default=True,
        description="Divide choice-group question marks by the number of alternatives in the group",
    )
    EXAM_WEIGHT_SMOOTHING_PSEUDO_COUNT: float = Field(
        default=1.0,
        description="Pseudo-count shrinking single-paper concept weight estimates toward their module average",
    )
    EXPERIMENT_ARMS: Union[Dict[str, Dict[str, float]], str] = Field(
        default_factory=lambda: {"default": {"control": 0.5, "treatment": 0.5}},
        description="Per-experiment arm names and weights mapping (JSON string or dict)",
    )
    LEARNER_HASH_SALT: str = Field(
        default="padam-offline-learner-salt-change-in-prod",
        description="Configurable salt for one-way SHA-256 hashing of student IDs in offline learner evaluation",
    )

    @field_validator("EXPERIMENT_ARMS", mode="before")
    @classmethod
    def parse_experiment_arms(cls, v: Any) -> Dict[str, Dict[str, float]]:
        default_cfg: Dict[str, Dict[str, float]] = {"default": {"control": 0.5, "treatment": 0.5}}
        if v is None or v == "":
            return default_cfg
        parsed = json.loads(v) if isinstance(v, str) else v
        if not isinstance(parsed, dict) or not parsed:
            raise ValueError("EXPERIMENT_ARMS must be a non-empty mapping")
        # Allow flat {arm: weight} shorthand by wrapping under "default"
        if all(isinstance(val, (int, float)) for val in parsed.values()):
            return {"default": {str(k): float(val) for k, val in parsed.items()}}
        result: Dict[str, Dict[str, float]] = {}
        for exp_name, arms in parsed.items():
            if not isinstance(arms, dict) or not arms:
                raise ValueError(f"Experiment '{exp_name}' must map to a non-empty dict of arm weights")
            result[str(exp_name)] = {str(arm): float(weight) for arm, weight in arms.items()}
        return result



    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            v_trimmed = v.strip()
            if v_trimmed.startswith("[") and v_trimmed.endswith("]"):
                try:
                    parsed = json.loads(v_trimmed)
                    if isinstance(parsed, list):
                        return [str(item).strip() for item in parsed if item]
                except json.JSONDecodeError:
                    pass
            # Otherwise parse comma-delimited string
            return [origin.strip() for origin in v_trimmed.split(",") if origin.strip()]
        elif isinstance(v, list):
            return [str(item).strip() for item in v if item]
        return ["*"]

    @field_validator("JWT_SECRET_KEY")
    @classmethod
    def validate_jwt_secret(cls, v: str, info) -> str:
        if not v or not v.strip():
            raise ValueError("JWT_SECRET_KEY cannot be empty")
        return v


@lru_cache()
def get_settings() -> Settings:
    """Retrieve cached application settings instance."""
    return Settings()


def validate_production_config(settings: Optional[Settings] = None, enforce: bool = False) -> List[str]:
    """Validate configuration settings for production readiness.

    Returns a list of identified issues (never including secret values).
    If enforce is True or settings.APP_ENV == 'production', raises RuntimeError
    if any critical security/configuration issues exist.
    """
    cfg = settings or get_settings()
    issues: List[str] = []

    # 1. JWT secret key safety
    insecure_keys = {
        "dev-secret-key-for-local-testing-only-replace-in-prod-12345",
        "change-this-to-a-secure-random-secret-key-at-least-32-chars",
        "secret",
        "password",
        "test",
    }
    jwt_key = cfg.JWT_SECRET_KEY or ""
    if jwt_key.strip() in insecure_keys or len(jwt_key.strip()) < 32:
        issues.append(
            "Insecure or default JWT_SECRET_KEY detected. Use a cryptographically strong random string of at least 32 characters in production."
        )

    # 2. CORS configuration safety
    if "*" in cfg.CORS_ORIGINS and not cfg.ALLOW_WILDCARD_CORS_PROD:
        issues.append(
            "Wildcard CORS origin ('*') is forbidden in production environment. Specify explicit domain origins."
        )

    # 3. Database URL safety
    db_url = cfg.DATABASE_URL or ""
    if db_url.startswith("sqlite") or ":memory:" in db_url:
        issues.append(
            "SQLite is not supported for production deployments. Provide a production PostgreSQL connection URL."
        )

    # 4. Qdrant Cloud configuration
    if not cfg.QDRANT_URL or not cfg.QDRANT_URL.strip():
        issues.append("QDRANT_URL is not configured for production vector store connectivity.")

    # 5. LLM provider credentials
    if cfg.LLM_PROVIDER.lower() == "gemini" and not (cfg.GEMINI_API_KEY and cfg.GEMINI_API_KEY.strip()):
        issues.append("GEMINI_API_KEY is not configured for primary LLM provider 'gemini'.")
    elif cfg.LLM_PROVIDER.lower() == "groq" and not (cfg.GROQ_API_KEY and cfg.GROQ_API_KEY.strip()):
        issues.append("GROQ_API_KEY is not configured for LLM provider 'groq'.")

    # If in production or explicitly enforced, fail immediately
    if (cfg.APP_ENV.lower() == "production" or enforce) and issues:
        raise RuntimeError(
            "Production Configuration Validation Failed:\n" + "\n".join(f" - {issue}" for issue in issues)
        )

    return issues

