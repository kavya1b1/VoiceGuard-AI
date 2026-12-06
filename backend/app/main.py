"""FastAPI application entrypoint for VoiceGuard AI."""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

import hmac

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect

from app.api.v1 import api_router
from app.core.config import get_settings
from app.core.body_limit import RequestBodyLimitMiddleware
from app.core.database import Base, engine
from app.core.exceptions import VoiceGuardError
from app.core.logging import configure_logging, get_logger
from app.monitoring.metrics import render_prometheus_metrics

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger("voiceguard.main")


def _warn_on_stale_sqlite_schema() -> None:
    """SQLite dev DBs are built by create_all(), which never alters existing tables."""
    cols = {c["name"] for c in inspect(engine).get_columns("conversations")}
    if "transcription_provider" not in cols:
        logger.error(
            "sqlite_schema_out_of_date",
            hint="Delete the development database file and run `make seed` to recreate it.",
        )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info("voiceguard_startup", env=settings.app_env, ai_provider=settings.ai_provider)
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(bind=engine)
        _warn_on_stale_sqlite_schema()
    yield
    logger.info("voiceguard_shutdown")


app = FastAPI(
    title="VoiceGuard AI",
    description="Enterprise AI Voice Agent Safety, Compliance Auditing & Invariant Verification Platform",
    version="1.1.0",
    lifespan=lifespan,
    # Interactive docs/schema are not exposed in production.
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

# Settings are read lazily (callables) so tests that clear the settings cache see new limits.
_AUDIO_UPLOAD_PATH = f"{settings.api_v1_prefix}/conversations/audio"
# Audio parts need headroom for multipart framing + the (<=250k char) fallback transcript field.
_MULTIPART_OVERHEAD_BYTES = 2 * 1024 * 1024
app.add_middleware(
    RequestBodyLimitMiddleware,
    default_limit=lambda: get_settings().max_request_body_bytes,
    path_limits=lambda: {
        _AUDIO_UPLOAD_PATH: get_settings().max_audio_size_bytes + _MULTIPART_OVERHEAD_BYTES
    },
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(VoiceGuardError)
async def domain_exception_handler(_request: Request, exc: VoiceGuardError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics(request: Request) -> Response:
    """Prometheus scrape endpoint.

    With METRICS_TOKEN set a matching `Authorization: Bearer <token>` is required. In production
    the endpoint is disabled unless a token is configured (metrics must not be anonymous).
    """
    cfg = get_settings()
    if cfg.metrics_token:
        supplied = request.headers.get("authorization", "")
        if not hmac.compare_digest(supplied, f"Bearer {cfg.metrics_token}"):
            raise HTTPException(status_code=401, detail="Invalid or missing metrics token.")
    elif cfg.is_production:
        raise HTTPException(status_code=403, detail="Metrics disabled: set METRICS_TOKEN to enable.")
    return Response(content=render_prometheus_metrics(), media_type="text/plain; version=0.0.4")


app.include_router(api_router, prefix=settings.api_v1_prefix)
