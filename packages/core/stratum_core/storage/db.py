"""SQLAlchemy 2.x engine factory and connectivity/migration helpers."""

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from stratum_core.config import Settings


def create_db_engine(settings: Settings) -> Engine:
    """Create a pooled SQLAlchemy engine for PostgreSQL."""
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_timeout=10,
        future=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a session factory bound to engine."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def session_scope(factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a transactional SQLAlchemy session."""
    db = factory()
    try:
        yield db
    finally:
        db.close()


def check_db_connectivity(db: Session) -> bool:
    """Execute minimal read-only ping."""
    result: int = db.execute(text("SELECT 1")).scalar_one()
    return bool(result == 1)


def get_alembic_revision(db: Session) -> str | None:
    """Return current Alembic version string or None if unmigrated."""
    try:
        row = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).first()
        return str(row[0]) if row else None
    except Exception:
        db.rollback()
        return None
