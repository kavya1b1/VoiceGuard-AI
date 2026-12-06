"""Policy management schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import DetectionMethod, PolicyCategory, Severity


class PolicyCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=80, pattern=r"^[A-Z0-9_-]+$")
    name: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=2000)
    category: PolicyCategory
    severity: Severity
    detection_method: DetectionMethod = DetectionMethod.HYBRID
    rule_config: dict[str, Any] = Field(default_factory=dict)
    criticality_weight: float = Field(default=1.0, ge=0.1, le=5.0)
    enabled: bool = True


class PolicyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, min_length=5, max_length=2000)
    category: PolicyCategory | None = None
    severity: Severity | None = None
    detection_method: DetectionMethod | None = None
    rule_config: dict[str, Any] | None = None
    criticality_weight: float | None = Field(default=None, ge=0.1, le=5.0)
    enabled: bool | None = None


class PolicyVersionResponse(BaseModel):
    id: UUID
    policy_id: UUID
    version: int
    code: str
    name: str
    description: str
    category: str
    severity: str
    detection_method: str
    rule_config: dict[str, Any]
    criticality_weight: float
    enabled: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class PolicyResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    code: str
    name: str
    description: str
    category: str
    severity: str
    detection_method: str
    rule_config: dict[str, Any]
    criticality_weight: float
    enabled: bool
    current_version: int
    created_at: datetime
    updated_at: datetime
    versions: list[PolicyVersionResponse] = []

    model_config = {"from_attributes": True}
