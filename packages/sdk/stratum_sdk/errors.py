"""Typed exceptions for the STRATUM Python SDK."""


class StratumClientError(Exception):
    """Base error raised when an API request fails or returns an error envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        correlation_id: str | None = None,
    ) -> None:
        super().__init__(f"[{status_code} {code}] {message}")
        self.status_code = status_code
        self.code = code
        self.message = message
        self.correlation_id = correlation_id
