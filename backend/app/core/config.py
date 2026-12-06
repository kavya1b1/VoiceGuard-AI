"""Application configuration via Pydantic Settings.

Production safety: when APP_ENV=production the process refuses to start with a missing, short,
low-entropy, or well-known SECRET_KEY, wildcard CORS, or demo providers (unless explicitly
allowed). Development convenience (ephemeral secret, fail-open rate limiting) is never silently
inherited by production.
"""

from functools import lru_cache
import logging
import secrets
from typing import List

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_logger = logging.getLogger("voiceguard.config")

PRODUCTION_ENV_NAMES = {"production", "prod"}
MIN_PRODUCTION_SECRET_LENGTH = 32
# Substrings that identify placeholder / documented-example secrets (lower-cased comparison).
_WEAK_SECRET_MARKERS = (
    "dev-only",
    "change-in-production",
    "changeme",
    "change-me",
    "your-secret",
    "example",
    "placeholder",
    "default",
    "password",
    "secret-key",
    "insecure",
)
# The value shipped in earlier revisions of this repository; permanently blocked in production.
LEGACY_DEFAULT_SECRET = "dev-only-change-in-production-32bytes-minimum-key"


def validate_production_secret(secret: str | None) -> list[str]:
    """Return a list of problems with a candidate production secret (empty list == acceptable)."""
    problems: list[str] = []
    if not secret:
        return ["SECRET_KEY is not set."]
    if secret == LEGACY_DEFAULT_SECRET:
        problems.append("SECRET_KEY is the publicly known development default.")
    low = secret.lower()
    for marker in _WEAK_SECRET_MARKERS:
        if marker in low:
            problems.append(f"SECRET_KEY contains placeholder text '{marker}'.")
            break
    if len(secret) < MIN_PRODUCTION_SECRET_LENGTH:
        problems.append(f"SECRET_KEY must be at least {MIN_PRODUCTION_SECRET_LENGTH} characters.")
    if len(set(secret)) < 10:
        problems.append("SECRET_KEY has too few distinct characters (low entropy).")
    return problems


class Settings(BaseSettings):
    """Centralized, environment-driven application settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "VoiceGuard AI"
    app_env: str = "development"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"

    # Security -------------------------------------------------------------
    # No hard-coded default. Development gets an ephemeral per-process key (see validator);
    # production must supply a strong one explicitly.
    secret_key: str | None = Field(default=None)
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 480
    login_rate_limit_per_minute: int = 10
    metrics_token: str | None = None
    allow_demo_providers_in_production: bool = False
    allow_sync_processing: bool | None = None  # None -> allowed outside production only
    # Number of trusted reverse proxies in front of the API (0 = ignore X-Forwarded-For).
    trusted_proxy_count: int = 0

    # Database & Redis
    database_url: str = "sqlite:///./voiceguard.db"
    redis_url: str = "redis://localhost:6379/0"

    # Celery
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    celery_task_always_eager: bool = False
    celery_visibility_timeout_seconds: int = 3600

    # AI Evaluation Provider
    ai_provider: str = "demo"  # "demo" | "openai_compatible"
    llm_api_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: int = 30

    # Speech-to-Text Provider ("demo" performs NO speech recognition; see transcription.py)
    whisper_provider: str = "demo"  # "demo" | "openai_compatible"
    whisper_api_base_url: str = "https://api.openai.com/v1"
    whisper_api_key: str = ""
    whisper_model: str = "whisper-1"

    # Ingestion & Limits
    upload_dir: str = "./data/uploads"
    max_audio_size_mb: int = 50
    max_audio_duration_seconds: int = 4 * 3600
    max_transcript_chars: int = 250_000
    max_request_body_mb: int = 8  # applies to non-audio endpoints
    upload_chunk_bytes: int = 1024 * 1024
    rate_limit_requests_per_minute: int = 600
    rate_limit_fail_open: bool | None = None  # None -> fail open outside production only

    # Job dispatch / recovery
    queued_redispatch_after_seconds: int = 300
    queued_redispatch_max_attempts: int = 8
    recovery_batch_size: int = 100

    # Versioning
    evaluator_version: str = "voiceguard-eval-1.1.0"
    verifier_version: str = "voiceguard-verify-1.1.0"
    risk_engine_version: str = "voiceguard-risk-1.0.0"

    # CORS
    cors_origins: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173"

    @model_validator(mode="after")
    def _enforce_environment_safety(self) -> "Settings":
        self.app_env = (self.app_env or "development").strip().lower()
        if self.is_production:
            problems = validate_production_secret(self.secret_key)
            if "*" in self.cors_origins_list:
                problems.append("CORS_ORIGINS must not contain '*' in production.")
            if self.database_url.startswith("sqlite"):
                problems.append("SQLite is not supported in production; set DATABASE_URL to PostgreSQL.")
            if self.celery_task_always_eager:
                problems.append("CELERY_TASK_ALWAYS_EAGER must be false in production.")
            demo = [n for n, v in (("AI_PROVIDER", self.ai_provider), ("WHISPER_PROVIDER", self.whisper_provider)) if v == "demo"]
            if demo and not self.allow_demo_providers_in_production:
                problems.append(
                    f"{', '.join(demo)} is 'demo' (not a production evaluator/STT). Configure a real "
                    "provider or set ALLOW_DEMO_PROVIDERS_IN_PRODUCTION=true to acknowledge the limitation."
                )
            if problems:
                raise ValueError("Unsafe production configuration: " + " | ".join(problems))
        elif not self.secret_key:
            # Development / test only: ephemeral key, tokens die with the process.
            self.secret_key = secrets.token_urlsafe(48)
            _logger.warning(
                "SECRET_KEY not set; generated an ephemeral development key. "
                "Set SECRET_KEY explicitly for stable sessions across restarts."
            )
        elif len(self.secret_key) < 16:
            raise ValueError("SECRET_KEY must be at least 16 characters.")
        return self

    # Derived flags ---------------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.app_env in PRODUCTION_ENV_NAMES

    @property
    def rate_limit_fails_open(self) -> bool:
        if self.rate_limit_fail_open is not None:
            return self.rate_limit_fail_open
        return not self.is_production

    @property
    def sync_processing_allowed(self) -> bool:
        if self.allow_sync_processing is not None:
            return self.allow_sync_processing
        return not self.is_production

    @property
    def effective_evaluator_version(self) -> str:
        """Evaluator version label that always states which evaluator actually ran."""
        if self.ai_provider == "demo":
            return f"{self.evaluator_version}+demo-heuristic"
        return f"{self.evaluator_version}+{self.llm_model}"

    @property
    def stt_is_simulated(self) -> bool:
        """True when no real speech-to-text engine is configured (demo mode)."""
        return self.whisper_provider != "openai_compatible"

    @property
    def cors_origins_list(self) -> List[str]:
        """Parse comma-separated CORS origins."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def max_audio_size_bytes(self) -> int:
        """Maximum allowed uploaded audio size in bytes."""
        return self.max_audio_size_mb * 1024 * 1024

    @property
    def max_request_body_bytes(self) -> int:
        return self.max_request_body_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings singleton."""
    return Settings()
