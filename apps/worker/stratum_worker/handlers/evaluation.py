"""Worker handler executing real allowlisted `fixture_smoke_v1` evaluation jobs.

Invokes genuine snapshot-scoped retrieval (BM25Index, dynamic_memory, or authenticated
local ML sidecar for trained_stair/stratum), runs mandatory validate_candidates checks,
computes real metrics via `stratum_core.evaluation.metrics`, writes an immutable
SHA-256-verified JSON artifact, and persists EvaluationRun + EvaluationMetric rows
linked to `job.id`. ZERO hardcoded metrics or fabricated fallbacks.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from stratum_core.config import Settings
from stratum_core.errors import StratumError
from stratum_core.evaluation.fixture_protocol import (
    FIXTURE_SMOKE_PROTOCOL_ID,
    fixture_smoke_protocol_sha256,
    select_fixture_queries_for_commit,
)
from stratum_core.evaluation.metrics import QueryOutcome, aggregate_outcomes
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.memory.dynamic import search_dynamic_memory
from stratum_core.retrieval.baselines.bm25 import BM25Index
from stratum_core.retrieval.interfaces import (
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
    ValidatedCandidate,
)
from stratum_core.retrieval.router import (
    RouterPolicy,
    extract_query_signals,
    route_adaptive_p1,
)
from stratum_core.retrieval.validation import validate_candidates
from stratum_core.storage.models import (
    ActiveModelTuple,
    DynamicMemoryRevision,
    EvaluationMetric,
    EvaluationRun,
    IndexGeneration,
    Job,
    ModelCheckpoint,
    Repository,
    Snapshot,
    SymbolVersion,
)
from stratum_worker.handlers.diagnostic import JobCancelledError
from stratum_worker.queue import renew_lease

_MAX_SNIPPET_BYTES = 1024
_ALLOWED_SIDECAR_PREFIXES = (
    "http://127.0.0.1:",
    "http://localhost:",
    "http://host.docker.internal:",
    "http://ml-sidecar:",
)


def _call_sidecar(settings: Settings, payload: dict[str, Any]) -> dict[str, Any]:
    raw_url = settings.ml_sidecar_url.strip().rstrip("/")
    tok = settings.ml_sidecar_token.get_secret_value().strip()
    if not raw_url or not tok or not raw_url.startswith(_ALLOWED_SIDECAR_PREFIXES):
        raise StratumError(
            "MODE_RUNTIME_UNAVAILABLE",
            "Optional local ML sidecar is not configured on this worker.",
            503,
        )
    req = urllib.request.Request(  # noqa: S310
        f"{raw_url}/retrieve",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(  # noqa: S310
            req, timeout=settings.ml_sidecar_timeout_seconds
        ) as resp:
            return dict(json.loads(resp.read().decode("utf-8")))
    except urllib.error.HTTPError as exc:
        raise StratumError(
            "MODE_RUNTIME_UNAVAILABLE" if exc.code == 503 else "ML_SIDECAR_ERROR",
            f"ML sidecar returned HTTP {exc.code}.",
            503 if exc.code == 503 else 502,
        ) from exc
    except Exception as exc:
        raise StratumError(
            "MODE_RUNTIME_UNAVAILABLE",
            "ML sidecar unreachable or timed out during evaluation; zero fallback applied.",
            503,
        ) from exc


def _resolve_checkpoint(
    db: Session, repo_id: uuid.UUID, explicit_key: str | None
) -> tuple[str | None, str | None]:
    if explicit_key:
        ck = db.scalar(
            select(ModelCheckpoint).where(ModelCheckpoint.checkpoint_key == explicit_key)
        )
        if ck is None:
            raise StratumError(
                "CHECKPOINT_NOT_FOUND",
                f"Checkpoint '{explicit_key}' not registered.",
                404,
            )
        return (ck.checkpoint_key, ck.adapter_or_weights_sha256)
    cur = db.scalar(
        select(ActiveModelTuple).where(
            ActiveModelTuple.repository_id == repo_id,
            ActiveModelTuple.namespace_key == "default",
            ActiveModelTuple.is_current.is_(True),
        )
    )
    if cur is None:
        return (None, None)
    ck = db.get(ModelCheckpoint, cur.checkpoint_id)
    return (ck.checkpoint_key, ck.adapter_or_weights_sha256) if ck else (None, None)


def _load_candidates(
    db: Session,
    repo: Repository,
    snap: Snapshot,
    gen: IndexGeneration,
    store: ArtifactStore,
) -> list[CandidateDocument]:
    syms = list(
        db.scalars(
            select(SymbolVersion)
            .where(
                SymbolVersion.repository_id == repo.id,
                SymbolVersion.snapshot_id == snap.id,
                SymbolVersion.is_active.is_(True),
            )
            .order_by(SymbolVersion.qualified_address.asc())
        ).all()
    )
    out: list[CandidateDocument] = []
    for s in syms:
        snippet = ""
        try:
            slice_end = min(s.end_byte, s.start_byte + _MAX_SNIPPET_BYTES)
            raw_blob = store._blob_path(s.blob_sha256).read_bytes()
            if slice_end <= len(raw_blob):
                snippet = raw_blob[s.start_byte : slice_end].decode("utf-8", errors="replace")
        except Exception:
            snippet = ""
        out.append(
            CandidateDocument(
                repository_id=repo.id,
                commit_sha=snap.commit_sha,
                index_generation_id=gen.id,
                symbol_version_id=s.id,
                lineage_id=s.lineage_id,
                qualified_address=s.qualified_address,
                symbol_name=s.symbol_name,
                symbol_kind=s.symbol_kind,
                file_path=s.file_path,
                start_line=s.start_line,
                end_line=s.end_line,
                start_byte=s.start_byte,
                end_byte=s.end_byte,
                blob_sha256=s.blob_sha256,
                body_hash=s.body_hash,
                signature_text=s.signature_text,
                docstring_or_snippet=snippet,
                is_active=True,
            )
        )
    return out


def run_evaluation_job(
    db: Session,
    job: Job,
    worker_id: str,
    settings: Settings,
) -> dict[str, Any]:
    if job.cancel_requested:
        raise JobCancelledError()
    if job.repository_id is None:
        raise StratumError("INVALID_EVAL_JOB", "Evaluation job missing repository_id.", 422)
    repo = db.get(Repository, job.repository_id)
    if repo is None or repo.deleted_at is not None:
        raise StratumError("REPOSITORY_NOT_FOUND", "Repository not found.", 404)

    payload = dict(job.request_payload_json or {})
    protocol_id = str(payload.get("protocol_id", FIXTURE_SMOKE_PROTOCOL_ID))
    commit_sha = str(payload.get("commit_sha", ""))
    mode = str(payload.get("mode", "bm25"))
    top_k = max(1, min(int(payload.get("top_k", 10)), 20))
    seed = int(payload.get("seed", 42))
    explicit_ckpt = payload.get("checkpoint_key")
    allow_degraded = bool(payload.get("allow_degraded", False))

    if protocol_id != FIXTURE_SMOKE_PROTOCOL_ID:
        raise StratumError("UNSUPPORTED_PROTOCOL", "Protocol not allowlisted.", 400)

    snap = db.scalar(
        select(Snapshot).where(
            Snapshot.repository_id == repo.id,
            Snapshot.commit_sha == commit_sha,
            Snapshot.state == "ready",
        )
    )
    if snap is None:
        raise StratumError("SNAPSHOT_NOT_FOUND", "Snapshot not found or not ready.", 404)
    gen = db.scalar(
        select(IndexGeneration)
        .where(
            IndexGeneration.repository_id == repo.id,
            IndexGeneration.snapshot_id == snap.id,
            IndexGeneration.state.in_(("published", "superseded", "retired")),
        )
        .order_by(IndexGeneration.generation_seq.desc())
        .limit(1)
    )
    if gen is None:
        raise StratumError("GENERATION_NOT_READY", "Snapshot has no published generation.", 409)

    store = ArtifactStore(settings.artifacts_dir)
    docs = _load_candidates(db, repo, snap, gen, store)
    by_id = {d.symbol_version_id: d for d in docs}
    by_addr = {d.qualified_address: d for d in docs}
    active_addrs = set(by_addr.keys())
    queries = select_fixture_queries_for_commit(snap.commit_sha, active_addrs)
    if not queries:
        raise StratumError(
            "NO_APPLICABLE_FIXTURE_QUERIES",
            "No fixture_smoke_v1 queries apply to this snapshot commit.",
            409,
        )

    sel_ckpt_key, sel_ckpt_sha = (
        _resolve_checkpoint(db, repo.id, str(explicit_ckpt) if explicit_ckpt else None)
        if mode in ("trained_stair", "stair_dynamic_prototype", "stratum")
        else (None, None)
    )

    bm25_idx = (
        BM25Index(
            repository_id=repo.id,
            commit_sha=snap.commit_sha,
            index_generation_id=gen.id,
            documents=docs,
        )
        if mode == "bm25"
        else None
    )

    dyn_rev: DynamicMemoryRevision | None = None
    if mode in ("dynamic_memory", "stair_dynamic_prototype", "stratum"):
        df = [
            DynamicMemoryRevision.repository_id == repo.id,
            DynamicMemoryRevision.snapshot_id == snap.id,
            DynamicMemoryRevision.index_generation_id == gen.id,
            DynamicMemoryRevision.state.in_(("published", "superseded")),
        ]
        if repo.anchor_snapshot_id is not None:
            anc = db.get(Snapshot, repo.anchor_snapshot_id)
            if anc is not None:
                df.append(DynamicMemoryRevision.anchor_key == f"snap:{anc.commit_sha}")
        dyn_rev = db.scalar(
            select(DynamicMemoryRevision)
            .where(*df)
            .order_by(DynamicMemoryRevision.revision_seq.desc())
            .limit(1)
        )

    cands_payload = [
        {
            "symbol_version_id": c.symbol_version_id,
            "lineage_id": c.lineage_id,
            "qualified_address": c.qualified_address,
            "symbol_name": c.symbol_name,
            "symbol_kind": c.symbol_kind,
            "file_path": c.file_path,
            "start_line": c.start_line,
            "end_line": c.end_line,
            "start_byte": c.start_byte,
            "end_byte": c.end_byte,
            "blob_sha256": c.blob_sha256,
            "body_hash": c.body_hash,
            "signature_text": c.signature_text,
            "docstring_or_snippet": c.docstring_or_snippet,
        }
        for c in docs
    ]

    records: list[QueryOutcome] = []
    per_query_rows: list[dict[str, Any]] = []
    model_id: str | None = None
    model_rev: str | None = None
    loaded_adapter_sha: str | None = sel_ckpt_sha
    db_mode = (
        "stratum"
        if mode in ("stratum", "stair_dynamic_prototype")
        else ("bm25" if mode == "dynamic_memory" else mode)
    )

    for idx, q in enumerate(queries):
        pct = int((idx / max(1, len(queries))) * 85)
        if not renew_lease(
            db,
            job.id,
            worker_id,
            settings.worker_lease_seconds,
            progress_pct=pct,
            progress_message=f"Evaluating {idx + 1}/{len(queries)}: {q['query_id']}",
        ):
            raise JobCancelledError()

        q_ctx = RetrievalQueryContext(
            repository_id=repo.id,
            commit_sha=snap.commit_sha,
            index_generation_id=gen.id,
            query=q["query_text"],
            mode=mode,
            top_k=top_k,
        )
        t0 = time.perf_counter()
        raw_cands: list[RawCandidate] = []
        route_action: str | None = None

        if mode == "bm25":
            if bm25_idx is None:
                raise RuntimeError("BM25 index not initialized for evaluation.")
            raw_cands, _tr = bm25_idx.search(q["query_text"], top_k=top_k)
        elif mode == "dynamic_memory":
            if dyn_rev is None:
                raise StratumError(
                    "DYNAMIC_MEMORY_NOT_READY",
                    "Dynamic memory revision missing for snapshot.",
                    409,
                )
            raw_cands, _tr = search_dynamic_memory(
                db, revision=dyn_rev, query=q["query_text"], top_k=top_k
            )
        elif mode == "stratum":
            dyn_val: list[ValidatedCandidate] = []
            if dyn_rev is not None:
                d_raw, _dtr = search_dynamic_memory(
                    db, revision=dyn_rev, query=q["query_text"], top_k=top_k * 2
                )
                dyn_val, _, _ = validate_candidates(
                    d_raw, q_ctx, by_id, by_addr, artifacts=store, verify_artifact_hash=True
                )
            sc_req: dict[str, Any] = {
                "mode": "trained_stair",
                "query": q["query_text"],
                "repository_id": str(repo.id),
                "repository_slug": repo.name,
                "commit_sha": snap.commit_sha,
                "top_k": top_k,
                "candidates": cands_payload,
            }
            if sel_ckpt_key:
                sc_req["checkpoint_key"] = sel_ckpt_key
            if sel_ckpt_sha:
                sc_req["expected_adapter_sha256"] = sel_ckpt_sha
            par_avail = False
            par_val: list[ValidatedCandidate] = []
            try:
                sc = _call_sidecar(settings, sc_req)
                par_avail = True
                model_id = sc.get("model_id")
                model_rev = sc.get("model_revision")
                loaded_adapter_sha = sc.get("trace", {}).get("adapter_sha256") or loaded_adapter_sha
                p_raw = [
                    RawCandidate(
                        symbol_version_id_or_address=str(rc["symbol_version_id_or_address"]),
                        score=float(rc["score"]),
                        score_type=str(rc["score_type"]),
                        route=str(rc["route"]),
                        is_opaque_id=bool(rc.get("is_opaque_id", False)),
                    )
                    for rc in sc.get("candidates", [])
                ]
                par_val, _, _ = validate_candidates(
                    p_raw, q_ctx, by_id, by_addr, artifacts=store, verify_artifact_hash=True
                )
            except StratumError:
                if not allow_degraded:
                    raise
            pol = RouterPolicy()
            sigs = extract_query_signals(
                q["query_text"],
                dyn_available=dyn_rev is not None,
                dyn_member_count=dyn_rev.member_count if dyn_rev else 0,
                dyn_results=dyn_val,
                param_available=par_avail,
                param_results=par_val,
            )
            rres = route_adaptive_p1(
                sigs,
                policy=pol,
                dyn_results=dyn_val,
                param_results=par_val,
                top_k=top_k,
                allow_degraded_dynamic=allow_degraded,
            )
            raw_cands = rres.candidates
            route_action = rres.action
        else:
            sc_req = {
                "mode": "trained_stair" if mode == "stair_dynamic_prototype" else mode,
                "query": q["query_text"],
                "repository_id": str(repo.id),
                "repository_slug": repo.name,
                "commit_sha": snap.commit_sha,
                "top_k": top_k,
                "candidates": cands_payload,
            }
            if sel_ckpt_key:
                sc_req["checkpoint_key"] = sel_ckpt_key
            if sel_ckpt_sha:
                sc_req["expected_adapter_sha256"] = sel_ckpt_sha
            sc = _call_sidecar(settings, sc_req)
            model_id = sc.get("model_id")
            model_rev = sc.get("model_revision")
            loaded_adapter_sha = sc.get("trace", {}).get("adapter_sha256") or loaded_adapter_sha
            raw_cands = [
                RawCandidate(
                    symbol_version_id_or_address=str(rc["symbol_version_id_or_address"]),
                    score=float(rc["score"]),
                    score_type=str(rc["score_type"]),
                    route=str(rc["route"]),
                    is_opaque_id=bool(rc.get("is_opaque_id", False)),
                )
                for rc in sc.get("candidates", [])
            ]

        validated, _rej_cnt, rej_reasons = validate_candidates(
            raw_cands, q_ctx, by_id, by_addr, artifacts=store, verify_artifact_hash=True
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        gold_sv_ids = frozenset(
            by_addr[a].symbol_version_id for a in q["expected_addresses"] if a in by_addr
        )
        ret_ids = tuple(v.symbol_version_id for v in validated[:top_k])
        ret_addrs = [v.qualified_address for v in validated[:top_k]]
        abstained = len(ret_ids) == 0
        raw_inv = rej_reasons.get("NOT_IN_SNAPSHOT", 0)
        # Published violations = any returned ID not active in snapshot (must be 0!)
        pub_viol = sum(1 for sid in ret_ids if sid not in by_id)

        records.append(
            QueryOutcome(
                query_id=q["query_id"],
                repository_slug=repo.name,
                split=f"fixture_{snap.commit_sha[:8]}",
                category=q["category"],
                origin="fixture_smoke_v1",
                answerable=not bool(q["is_no_answer"]),
                relevant_ids=gold_sv_ids,
                raw_generated_ids=tuple(c.symbol_version_id_or_address for c in raw_cands),
                raw_invalid_count=raw_inv,
                published_ids=ret_ids,
                published_version_violations=pub_viol,
                abstained=abstained,
                latency_ms=elapsed_ms,
            )
        )
        per_query_rows.append(
            {
                "query_id": q["query_id"],
                "category": q["category"],
                "is_no_answer": bool(q["is_no_answer"]),
                "expected_addresses": q["expected_addresses"],
                "retrieved_addresses": ret_addrs,
                "abstained": abstained,
                "route_action": route_action,
                "published_violations": pub_viol,
                "latency_ms": elapsed_ms,
            }
        )

    agg = aggregate_outcomes(records)
    now = datetime.now(UTC)
    run_id = uuid.uuid4()
    proto_sha = fixture_smoke_protocol_sha256()

    # Persist immutable SHA-256-verified artifact safely (atomic temp write + rename)
    eval_dir = Path(settings.artifacts_dir) / "evaluations"
    eval_dir.mkdir(parents=True, exist_ok=True)
    artifact_rel = f"evaluations/{run_id}.json"
    artifact_path = eval_dir / f"{run_id}.json"
    tmp_path = eval_dir / f"{run_id}.tmp"
    artifact_obj = {
        "run_id": str(run_id),
        "job_id": str(job.id),
        "repository_id": str(repo.id),
        "commit_sha": snap.commit_sha,
        "index_generation_id": str(gen.id),
        "protocol_id": protocol_id,
        "protocol_sha256": proto_sha,
        "mode": mode,
        "model_id": model_id,
        "model_revision": model_rev,
        "checkpoint_key": sel_ckpt_key,
        "adapter_sha256": loaded_adapter_sha,
        "seed": seed,
        "top_k": top_k,
        "created_at_utc": now.isoformat(),
        "metrics": agg,
        "queries": per_query_rows,
    }
    raw_bytes = json.dumps(artifact_obj, indent=2, sort_keys=True).encode("utf-8")
    art_sha = hashlib.sha256(raw_bytes).hexdigest()
    tmp_path.write_bytes(raw_bytes)
    tmp_path.replace(artifact_path)

    run = EvaluationRun(
        id=run_id,
        repository_id=repo.id,
        job_id=job.id,
        protocol_id=protocol_id,
        protocol_sha256=proto_sha,
        dataset_manifest_sha256=gen.manifest_sha256,
        index_generation_id=gen.id,
        mode=db_mode,
        model_id=model_id or ("dynamic_bm25_v1" if mode == "dynamic_memory" else None),
        model_revision=model_rev or (loaded_adapter_sha[:40] if loaded_adapter_sha else None),
        split=f"fixture_{snap.commit_sha[:8]}",
        seed=seed,
        status="succeeded",
        hardware_json={"worker_id": worker_id, "runtime": "worker_eval_handler"},
        config_json={
            "dataset_label": "fixture_smoke",
            "requested_mode": mode,
            "checkpoint_key": sel_ckpt_key,
            "adapter_sha256": loaded_adapter_sha,
            "commit_sha": snap.commit_sha,
            "top_k": top_k,
            "query_count": len(records),
            "allow_degraded": allow_degraded,
        },
        raw_artifact_path=artifact_rel,
        raw_artifact_sha256=art_sha,
        limitations_note=(
            "Fixture smoke evaluation (stratum-fixture-py) verifying live pipeline mechanics. "
            "Not a research superiority benchmark; Phase 09 runs the final evaluation."
        ),
        created_by=job.owner_id,
        created_at=now,
        finished_at=now,
    )
    db.add(run)
    db.flush()

    scalar_keys = (
        "recall_at_1",
        "recall_at_5",
        "recall_at_10",
        "hit_at_1",
        "mrr_at_10",
        "ndcg_at_10",
        "no_answer_recall",
        "no_answer_precision",
        "raw_invalid_identifier_rate",
        "published_version_violations",
        "coverage",
        "latency_p50_ms",
        "latency_p95_ms",
    )
    rank_keys = (
        "recall_at_1",
        "recall_at_5",
        "recall_at_10",
        "hit_at_1",
        "mrr_at_10",
        "ndcg_at_10",
    )
    for k in scalar_keys:
        val = agg.get(k)
        if isinstance(val, (int, float)):
            denom = (
                int(agg.get("no_answer_count") or 0)
                if k in ("no_answer_recall", "no_answer_precision")
                else int(agg.get("answerable_count") or len(records))
                if k in rank_keys
                else len(records)
            )
            db.add(
                EvaluationMetric(
                    evaluation_run_id=run.id,
                    metric_name=k,
                    slice_key="overall",
                    metric_value=float(val),
                    sample_count=denom,
                )
            )
    db.commit()

    return {
        "evaluation_run_id": str(run.id),
        "protocol_id": protocol_id,
        "mode": mode,
        "commit_sha": snap.commit_sha,
        "query_count": len(records),
        "artifact_sha256": art_sha,
        "recall_at_1": agg.get("recall_at_1"),
        "recall_at_5": agg.get("recall_at_5"),
        "mrr_at_10": agg.get("mrr_at_10"),
        "no_answer_recall": agg.get("no_answer_recall"),
        "published_version_violations": agg.get("published_version_violations"),
    }
