"""Authentication endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipal, get_current_principal
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import client_ip, rate_limiter
from app.core.security import burn_password_check, create_access_token, verify_password
from app.repositories import TenantRepository
from app.schemas.auth import LoginRequest, TokenResponse, UserResponse

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    settings = get_settings()
    ip = client_ip(request)
    # Brute-force protection: per (ip, account) AND per ip, both enforced atomically in Redis.
    rate_limiter.check(
        f"login:{ip}:{req.tenant_slug.lower()}:{req.email.lower()}", settings.login_rate_limit_per_minute
    )
    rate_limiter.check(f"login-ip:{ip}", settings.login_rate_limit_per_minute * 5)

    tenant = TenantRepository.get_by_slug(db, req.tenant_slug)
    if tenant is None:
        burn_password_check(req.password)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid tenant or credentials.",
        )

    user = TenantRepository.get_user_by_email(db, tenant.id, req.email)
    if user is None:
        burn_password_check(req.password)
    if user is None or not verify_password(req.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid tenant or credentials.",
        )

    token = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role,
        email=user.email,
    )
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserResponse.model_validate(user),
    )


@router.get("/me", response_model=UserResponse)
def get_me(principal: CurrentPrincipal = Depends(get_current_principal)) -> UserResponse:
    return UserResponse.model_validate(principal.user)
