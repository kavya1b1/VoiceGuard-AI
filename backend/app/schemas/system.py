"""System health and metrics schemas."""

from typing import Any

from pydantic import BaseModel


class ComponentStatus(BaseModel):
    name: str
    status: str  # "healthy" | "degraded" | "unavailable"
    latency_ms: float | None = None
    details: str | None = None


class SystemHealthResponse(BaseModel):
    status: str
    version: str
    environment: str
    components: list[ComponentStatus]
    queue_depth: int
    active_workers: int
    ai_provider: str
    whisper_provider: str
    stt_simulated: bool = True
    evaluator_is_demo: bool = True


class PublicConfigResponse(BaseModel):
    environment: str
    demo_mode: bool
    show_demo_credentials: bool
    ai_provider: str
    stt_simulated: bool


class SystemMetricsResponse(BaseModel):
    total_jobs: int
    queued_jobs: int
    running_jobs: int
    completed_jobs: int
    failed_jobs: int
    dead_letter_jobs: int
    avg_total_ms: float
    avg_policy_ms: float
    avg_ai_ms: float
    avg_verification_ms: float
    throughput_per_minute: float
    window_hours: int = 24
    provider_status: dict[str, Any]
