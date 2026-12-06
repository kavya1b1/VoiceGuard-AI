"""API dependencies for authentication, RBAC, tenant isolation, and rate limiting."""

from typing import Callable
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import client_ip, rate_limiter
from app.core.security import decode_access_token
from app.models import User
from app.repositories import TenantRepository

bearer_scheme = HTTPBearer(auto_error=False)


class CurrentPrincipal:
    """Authenticated user bound strictly to a single tenant."""

    def __init__(self, user: User) -> None:
        self.user = user
        self.user_id: UUID = user.id
        self.tenant_id: UUID = user.tenant_id
        self.role: str = user.role
        self.email: str = user.email


def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> CurrentPrincipal:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token.",
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(payload["sub"])
        tenant_id = UUID(payload["tenant_id"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        )

    user = TenantRepository.get_user_by_id(db, tenant_id=tenant_id, user_id=user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user is inactive or does not exist.",
        )
    return CurrentPrincipal(user)


def require_roles(*allowed_roles: str) -> Callable[..., CurrentPrincipal]:
    """Enforce role-based access control."""

    def _checker(principal: CurrentPrincipal = Depends(get_current_principal)) -> CurrentPrincipal:
        if principal.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{principal.role}' lacks required permission.",
            )
        return principal

    return _checker


def enforce_rate_limit(request: Request) -> None:
    """Per-client-IP request limit enforced atomically in Redis (shared by all API nodes)."""
    settings = get_settings()
    rate_limiter.check(f"ip:{client_ip(request)}", settings.rate_limit_requests_per_minute)
