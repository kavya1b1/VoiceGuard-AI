"""Policy management endpoints with immutable PolicyVersion snapshots."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipal, get_current_principal, require_roles
from app.core.database import get_db
from app.core.exceptions import VoiceGuardError, to_http_exception
from app.models.enums import UserRole
from app.schemas.policy import PolicyCreateRequest, PolicyResponse, PolicyUpdateRequest
from app.services.policy_service import PolicyService

router = APIRouter(prefix="/policies", tags=["Policies"])


@router.get("", response_model=list[PolicyResponse])
def list_policies(
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> list[PolicyResponse]:
    policies = PolicyService.list_policies(db, principal.tenant_id)
    return [PolicyResponse.model_validate(p) for p in policies]


@router.post("", response_model=PolicyResponse, status_code=status.HTTP_201_CREATED)
def create_policy(
    req: PolicyCreateRequest,
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(
        require_roles(UserRole.ADMIN.value, UserRole.COMPLIANCE_OFFICER.value)
    ),
) -> PolicyResponse:
    try:
        policy = PolicyService.create_policy(db, principal.tenant_id, req)
        return PolicyResponse.model_validate(policy)
    except VoiceGuardError as exc:
        raise to_http_exception(exc) from exc


@router.put("/{policy_id}", response_model=PolicyResponse)
def update_policy(
    policy_id: UUID,
    req: PolicyUpdateRequest,
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(
        require_roles(UserRole.ADMIN.value, UserRole.COMPLIANCE_OFFICER.value)
    ),
) -> PolicyResponse:
    try:
        policy = PolicyService.update_policy(db, principal.tenant_id, policy_id, req)
        return PolicyResponse.model_validate(policy)
    except VoiceGuardError as exc:
        raise to_http_exception(exc) from exc
