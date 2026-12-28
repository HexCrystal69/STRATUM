"""Strict typed configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="STRATUM_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    env: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"

    database_url: SecretStr = Field(
        ...,
        description="PostgreSQL SQLAlchemy URL (postgresql+psycopg://...). Required.",
    )

    # Auth / sessions
    session_ttl_seconds: int = Field(default=43200, ge=300, le=604800)
    cookie_secure: bool = False
    cookie_name: str = Field(default="stratum_session", min_length=1, max_length=64)
    csrf_header: str = Field(default="X-STRATUM-CSRF", min_length=1, max_length=64)
    login_max_attempts: int = Field(default=5, ge=1, le=50)
    login_window_seconds: int = Field(default=300, ge=10, le=3600)

    # Worker / queue
    worker_poll_interval_seconds: float = Field(default=1.0, ge=0.1, le=30.0)
    worker_heartbeat_interval_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    worker_lease_seconds: int = Field(default=60, ge=10, le=600)
    worker_ready_max_age_seconds: int = Field(default=35, ge=5, le=300)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    expected_alembic_head: str = "0008_phase08_evaluation_jobs"

    # Storage & Phase 02/03 ingestion/sync controls
    artifacts_dir: str = Field(default="artifacts", min_length=1, max_length=512)
    fixtures_dir: str = Field(default="data/fixtures", min_length=1, max_length=512)
    allow_local_fixture_ingest: bool = False
    require_exact_commit_sha: bool = True
    ingestion_check_dns: bool = True
    sync_max_fetch_depth: int = Field(default=128, ge=2, le=500)

    # HTTP / CORS
    api_host: str = "0.0.0.0"  # noqa: S104
    api_port: int = Field(default=8000, ge=1, le=65535)
    cors_allowed_origins: str = ""

    # Model availability & optional bounded local ML serving sidecar
    model_mode_enabled: bool = False
    ml_sidecar_url: str = ""
    ml_sidecar_token: SecretStr = SecretStr("")
    ml_sidecar_timeout_seconds: float = Field(default=30.0, ge=1.0, le=120.0)

    @field_validator("database_url")
    @classmethod
    def validate_postgres_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if not raw.startswith(("postgresql+psycopg://", "postgresql://")):
            raise ValueError("STRATUM_DATABASE_URL must be a PostgreSQL URL.")
        return value

    @field_validator("cookie_secure")
    @classmethod
    def enforce_secure_cookie_in_production(cls, value: bool, info: object) -> bool:
        data = getattr(info, "data", {})
        if data.get("env") == "production" and not value:
            raise ValueError("STRATUM_COOKIE_SECURE must be true when STRATUM_ENV=production.")
        return value

    @field_validator("allow_local_fixture_ingest")
    @classmethod
    def forbid_local_fixture_in_production(cls, value: bool, info: object) -> bool:
        data = getattr(info, "data", {})
        if data.get("env") == "production" and value:
            raise ValueError(
                "STRATUM_ALLOW_LOCAL_FIXTURE_INGEST must be false in production."
            )
        return value

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]
        if "*" in origins:
            raise ValueError("Wildcard CORS origin '*' is prohibited.")
        return origins


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings loaded from environment."""
    return Settings()
