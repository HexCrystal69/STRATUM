"""Shared pytest configuration and test-only fixtures."""

import os

import pytest

from stratum_core.config import Settings

os.environ.setdefault("STRATUM_ENV", "test")
os.environ.setdefault(
    "STRATUM_DATABASE_URL",
    "postgresql+psycopg://unit_test:unused@127.0.0.1:5432/stratum_unit_unused",
)


@pytest.fixture()
def unit_settings() -> Settings:
    return Settings(
        env="test",
        database_url="postgresql+psycopg://unit_test:unused@127.0.0.1:5432/stratum_unit_unused",
        cookie_secure=False,
        login_max_attempts=3,
        login_window_seconds=60,
    )
