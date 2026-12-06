"""Domain-specific exceptions and HTTP error mappers."""

from fastapi import HTTPException, status


class VoiceGuardError(Exception):
    """Base domain error."""


class NotFoundError(VoiceGuardError):
    """Requested resource does not exist or is outside tenant boundary."""


class ConflictError(VoiceGuardError):
    """Resource conflict or concurrency/idempotency violation."""


class ValidationError(VoiceGuardError):
    """Domain validation failure."""


class AuthenticationError(VoiceGuardError):
    """Authentication failure."""


class AuthorizationError(VoiceGuardError):
    """Role-based or tenant authorization failure."""


class ProcessingError(VoiceGuardError):
    """External AI, STT, or worker processing failure."""


class PayloadTooLargeError(VoiceGuardError):
    """Upload or request body exceeds a configured size limit (HTTP 413)."""


class ConfigurationError(VoiceGuardError):
    """A required server-side capability (e.g. STT provider) is not configured (HTTP 503)."""


def to_http_exception(exc: VoiceGuardError) -> HTTPException:
    """Translate domain exceptions to safe HTTP error responses."""
    if isinstance(exc, PayloadTooLargeError):
        return HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc))
    if isinstance(exc, ConfigurationError):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, NotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, ConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, ValidationError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    if isinstance(exc, AuthenticationError):
        return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    if isinstance(exc, AuthorizationError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Internal processing error.",
    )
