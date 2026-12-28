"""Idempotent one-time initial administrator bootstrap script.

Reads credentials from environment variables or interactive hidden prompt.
NEVER prints plaintext passwords to stdout/stderr or resets existing users.
"""

import getpass
import os
import sys

from sqlalchemy import select

from stratum_api.auth.passwords import hash_password
from stratum_core.config import get_settings
from stratum_core.logging import configure_logging
from stratum_core.storage.db import create_db_engine, create_session_factory
from stratum_core.storage.models import AuditEvent, User
from stratum_core.types import AuditOutcome, GlobalRole


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)

    username = os.environ.get("STRATUM_BOOTSTRAP_ADMIN_USERNAME", "").strip()
    password = os.environ.get("STRATUM_BOOTSTRAP_ADMIN_PASSWORD", "")

    if not username and sys.stdin.isatty():
        username = input("Initial admin username: ").strip()
    if not password and sys.stdin.isatty():
        password = getpass.getpass("Initial admin password (min 12 chars): ")

    if not username:
        print(
            "Bootstrap skipped: STRATUM_BOOTSTRAP_ADMIN_USERNAME not set.",
            file=sys.stderr,
        )
        return 0

    if len(password) < 12:
        print("Error: initial admin password must be at least 12 characters.", file=sys.stderr)
        return 2

    engine = create_db_engine(settings)
    factory = create_session_factory(engine)
    try:
        with factory() as db:
            existing = db.scalar(select(User).where(User.username == username))
            if existing is not None:
                print(
                    f"Bootstrap idempotent: user '{username}' already exists; password unchanged."
                )
                return 0
            user = User(
                username=username,
                password_hash=hash_password(password),
                global_role=GlobalRole.ADMIN.value,
                is_active=True,
            )
            db.add(user)
            db.flush()
            db.add(
                AuditEvent(
                    actor_user_id=user.id,
                    action="auth.bootstrap_admin_created",
                    resource_type="user",
                    resource_id=str(user.id),
                    outcome=AuditOutcome.ALLOW.value,
                    metadata_json={"username": username},
                )
            )
            db.commit()
            print(f"Bootstrap succeeded: created admin user '{username}'.")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
