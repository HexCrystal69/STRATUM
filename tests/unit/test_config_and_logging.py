"""Unit tests for configuration validation and secret-redacting JSON logging."""

import json
import logging

import pytest
from pydantic import ValidationError

from stratum_core.config import Settings
from stratum_core.logging import REDACTED, JsonFormatter, redact_value


def test_settings_rejects_non_postgres_url() -> None:
    with pytest.raises(ValidationError):
        Settings(database_url="sqlite:///local.db")


def test_settings_rejects_insecure_cookie_in_production() -> None:
    with pytest.raises(ValidationError):
        Settings(
            env="production",
            cookie_secure=False,
            database_url="postgresql+psycopg://u:p@localhost:5432/db",
        )


def test_settings_rejects_wildcard_cors() -> None:
    s = Settings(
        env="local",
        cors_allowed_origins="*",
        database_url="postgresql+psycopg://u:p@localhost:5432/db",
    )
    with pytest.raises(ValueError, match="Wildcard CORS"):
        _ = s.cors_origins_list


def test_redact_value_strips_sensitive_keys() -> None:
    data = {
        "username": "alice",
        "password": "super-secret-value",
        "nested": {
            "Authorization": "Bearer abc",
            "Cookie": "stratum_session=xyz",
            "safe": 42,
        },
    }
    redacted = redact_value(data)
    assert redacted["username"] == "alice"
    assert redacted["password"] == REDACTED
    assert redacted["nested"]["Authorization"] == REDACTED
    assert redacted["nested"]["Cookie"] == REDACTED
    assert redacted["nested"]["safe"] == 42


def test_json_formatter_emits_redacted_structured_json() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="login_attempt",
        args=(),
        exc_info=None,
    )
    record.extra_fields = {"password": "pw", "status": "denied"}
    parsed = json.loads(formatter.format(record))
    assert parsed["message"] == "login_attempt"
    assert parsed["fields"]["password"] == REDACTED
    assert parsed["fields"]["status"] == "denied"
