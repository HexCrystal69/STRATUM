# STRATUM Operations Runbook (`v1.0.0-rc.1`)

## 1. Service Health & Readiness

- **`GET /health/live`**: Process liveness only (`{"status":"ok"}`).
- **`GET /health/ready`**: Checks:
  1. `database`: live `SELECT 1`
  2. `migrations`: Alembic `version_num` == `0008_phase08_evaluation_jobs`
  3. `worker`: fresh `worker_heartbeats` row (`status='alive'`, age ≤ `STRATUM_WORKER_READY_MAX_AGE_SECONDS`, default `35 s`)
  4. `model_availability`: reported independently (`not_configured` unless authenticated ML sidecar is attached and healthy)
- Returns HTTP **`503`** whenever DB, migrations, or worker is unhealthy.

## 2. Database Migrations & Primary Volume Safety

- Migrations execute solely inside the one-shot `migrate` service (`alembic -c db/alembic.ini upgrade head && python scripts/bootstrap_admin.py`).
- Active primary volume: `stratum_stratum_pgdata_v1616` (`PostgreSQL 16.16`, `stratum-postgres:16-hardened`, `UID 70`).
- Offline rollback volume (retained untouched from Phase 10B cutover): `stratum_stratum_pgdata` (`PostgreSQL 16.6`).

```bash
docker compose exec api alembic -c db/alembic.ini current
docker compose exec api alembic -c db/alembic.ini heads
```

## 3. Backup, Restore & Incident Handling

See the detailed runbook at [docs/security/backup-restore-and-incident-runbook.md](security/backup-restore-and-incident-runbook.md) and scripts:
- `scripts/backup_stratum.sh` — consistent `pg_dump` + artifact tarball + SHA-256 manifest
- `scripts/restore_stratum_rehearsal.sh` — isolated restore verification (verifies checksums, rejects tampered manifests, confirms logical digests and restart persistence)
- Protected Phase 10B primary backup: `artifacts/protected_primary_backup_10b/` (mode `700`, excluded from Git and release archives)

## 4. Logs, Redaction & Worker Recovery

- Structured JSON logs on stdout with automatic redaction of credentials, cookies, tokens, Authorization headers, and DB URLs.
- Worker uses PostgreSQL lease fencing (`jobs.lease_expires_at`, default `60 s`, `max_attempts=3`); crashed workers' expired leases are atomically reclaimed, and exhausted jobs transition to `failed` (`RETRY_EXHAUSTED`).

```bash
docker compose logs -f --tail 100 api worker
docker compose restart api worker postgres
```

## 5. Monitored Upstream Advisories

See [SECURITY.md](../SECURITY.md) and `artifacts/phase10b_cve_disposition_matrix.json`. Periodically check Debian 13 (`trixie`) and Alpine `3.24` security trackers for fixes to:
- `CVE-2026-146838` (`glibc` CP1255/CP1258)
- `CVE-2026-8458` (`libcurl` HTTP Negotiate connection reuse)
- `CVE-2026-155441` (`krb5-libs` `kadmind`)
