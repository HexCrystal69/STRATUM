"""Idempotent bounded backfill attaching derived dynamic memory revisions to ready snapshots.

Never mutates source blobs, symbol versions, or prior index_generations.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from sqlalchemy import func, select  # noqa: E402

from stratum_core.config import get_settings  # noqa: E402
from stratum_core.ingestion.artifacts import ArtifactStore  # noqa: E402
from stratum_core.memory.dynamic import build_dynamic_revision_in_db  # noqa: E402
from stratum_core.storage.db import create_db_engine, create_session_factory  # noqa: E402
from stratum_core.storage.models import (  # noqa: E402
    DynamicMemoryRevision,
    IndexGeneration,
    Repository,
    Snapshot,
)


def main() -> int:
    settings = get_settings()
    engine = create_db_engine(settings)
    factory = create_session_factory(engine)
    artifacts = ArtifactStore(settings.artifacts_dir)
    created = 0
    with factory() as db:
        before = int(
            db.scalar(select(func.count()).select_from(DynamicMemoryRevision)) or 0
        )
        repos = list(
            db.scalars(select(Repository).where(Repository.deleted_at.is_(None))).all()
        )
        for repo in repos:
            snaps = list(
                db.scalars(
                    select(Snapshot)
                    .where(Snapshot.repository_id == repo.id, Snapshot.state == "ready")
                    .order_by(
                        Snapshot.first_parent_index.asc().nulls_last(),
                        Snapshot.created_at.asc(),
                    )
                ).all()
            )
            anchor = (
                db.get(Snapshot, repo.anchor_snapshot_id)
                if repo.anchor_snapshot_id is not None
                else (snaps[0] if snaps else None)
            )
            for snap in snaps:
                gen = db.scalar(
                    select(IndexGeneration)
                    .where(
                        IndexGeneration.repository_id == repo.id,
                        IndexGeneration.snapshot_id == snap.id,
                        IndexGeneration.state.in_(("published", "superseded")),
                    )
                    .order_by(IndexGeneration.generation_seq.desc())
                    .limit(1)
                )
                if gen is None:
                    continue
                prev_cnt = int(
                    db.scalar(select(func.count()).select_from(DynamicMemoryRevision)) or 0
                )
                build_dynamic_revision_in_db(
                    db,
                    repository_id=repo.id,
                    snapshot=snap,
                    generation=gen,
                    anchor_snapshot=anchor,
                    artifacts=artifacts,
                    commit_now=True,
                )
                now_cnt = int(
                    db.scalar(select(func.count()).select_from(DynamicMemoryRevision)) or 0
                )
                created += now_cnt - prev_cnt
        after = int(
            db.scalar(select(func.count()).select_from(DynamicMemoryRevision)) or 0
        )
    engine.dispose()
    print(f"BACKFILL_CREATED={created} BEFORE_REVS={before} AFTER_REVS={after}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
