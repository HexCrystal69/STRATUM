# STRATUM Backup, Restore, Rotation & Incident Runbook

> Scope: Supported local workstation & self-hosted Docker Compose deployment. Treat all backups and exported logs as **sensitive** (never commit to Git or upload unencrypted).

## 1. Consistent Backup Procedure (PostgreSQL + Checksummed Artifacts)

1. Quiesce mutating jobs/syncs if point-in-time artifact consistency is required, or capture against immutable published `index_generations`.
2. Capture PostgreSQL custom-format dump using container-internal credentials (never pass passwords on host CLI args):
   ```bash
   docker exec stratum-postgres-1 sh -c \
     'pg_dump -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists -Fc' \
     > /protected/path/stratum_db_$(date -u +%Y%m%dT%H%M%SZ).dump
   sha256sum /protected/path/stratum_db_*.dump > /protected/path/db.dump.sha256
   ```
3. Archive `stratum_artifacts` volume (blobs, indexes, private repo LoRA checkpoints) alongside public base model revision metadata (public weights `Qwen/Qwen2.5-Coder-1.5B-Instruct@2e1fd397ee46e1388853d2af2c993145b0f1098a` and `BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` are restored by pinned revision, not duplicated inside routine DB dumps).
4. Restrict backup directory permissions (`chmod 700` on Linux/WSL2; user-only NTFS ACL on Windows).

## 2. Restore Procedure (Always Test Into a Fresh Isolated DB First)

1. Verify checksum (`sha256sum -c db.dump.sha256`) before restoring. **Fail closed** on any mismatch.
2. Boot a **fresh isolated** Compose project with distinct DB name and volumes (never `down -v` on primary!).
3. Restore via `pg_restore --no-owner --no-privileges --clean --if-exists`.
4. Verify `alembic_version == 0008_phase08_evaluation_jobs`, table row counts, `users` MD5 / exact IDs, active serving tuple checksum, `evaluation_runs` IDs, and `/health/ready` `HTTP 200`.
5. **Security note after restore:** Rotate session secrets / revoke stale sessions and re-verify `STRATUM_COOKIE_SECURE=true` before exposing outside loopback.

## 3. Credential Rotation & Incident Triage

- **Session compromise:** Truncate `sessions` table (invalidates all active cookies immediately); users re-authenticate via Argon2id.
- **ML sidecar token rotation:** Generate new `openssl rand -hex 24`, update `.env` + restart `api`, `worker`, and loopback sidecar process.
- **Suspected secret leak:** Stop exposing affected artifact/log, run `python scripts/generate_phase10_sbom_and_scans.py`, revoke credential at source, and record redacted incident note (never paste plaintext secrets into reports).
- **Deletion vs. unlearning:** Repository deletion removes active retrieval access and scoped blobs/adapters; it does **not** erase prior offline backups or exported checkpoint copies outside the runtime.
