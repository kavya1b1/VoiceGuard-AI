"""Authentication, password hashing, JWT issuance, and RBAC helpers."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import bcrypt
import jwt

from app.core.config import get_settings


def hash_password(plain_password: str) -> str:
    """Hash a password with bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against its bcrypt hash."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except (ValueError, TypeError):
        return False


def create_access_token(
    user_id: UUID,
    tenant_id: UUID,
    role: str,
    email: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Issue a signed JWT carrying user, tenant, and role claims."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.access_token_expire_minutes))
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "role": role,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    return jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.algorithm],
        options={"require": ["exp", "iat", "sub", "tenant_id"]},
    )


# Valid bcrypt hash of a random value; verified against when the account does not exist so that
# unknown-user and wrong-password logins cost the same (mitigates user-enumeration timing).
_DUMMY_PASSWORD_HASH = bcrypt.hashpw(b"voiceguard-dummy-password", bcrypt.gensalt(rounds=12)).decode("utf-8")


def burn_password_check(plain_password: str) -> None:
    """Spend the same CPU as a real verification when the user does not exist."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)
