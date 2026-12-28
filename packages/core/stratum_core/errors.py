"""Domain error types and standardized error codes."""

from typing import Any


class StratumError(Exception):
    """Base application error carrying a safe, sanitized HTTP-facing payload."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class AuthenticationError(StratumError):
    def __init__(self, message: str = "Authentication required.") -> None:
        super().__init__(code="UNAUTHORIZED", message=message, status_code=401)


class ForbiddenError(StratumError):
    def __init__(self, message: str = "Access denied.") -> None:
        super().__init__(code="FORBIDDEN", message=message, status_code=403)


class NotFoundError(StratumError):
    def __init__(self, message: str = "Resource not found.") -> None:
        super().__init__(code="NOT_FOUND", message=message, status_code=404)


class ConflictError(StratumError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=409)


class RateLimitError(StratumError):
    def __init__(self, message: str = "Too many attempts. Please try again later.") -> None:
        super().__init__(code="RATE_LIMITED", message=message, status_code=429)


class ValidationError(StratumError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="VALIDATION_ERROR",
            message=message,
            status_code=422,
            details=details,
        )
