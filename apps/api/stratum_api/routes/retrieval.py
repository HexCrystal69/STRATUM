"""Authorized Phase 04/04A retrieval query & mode-readiness routes.

Security & scientific invariants:
  - Zero silent fallback between retrieval modes.
  - Default lightweight API container serves B1 (BM25) live; B2-B5 honestly report
    offline_ml_runtime / 503 MODE_RUNTIME_UNAVAILABLE unless the optional bounded
    local ML sidecar (scripts/serve_ml_sidecar.py) is explicitly configured and ready.
  - Sidecar URL restricted strictly to loopback / host.docker.internal (no SSRF).
  - Every candidate returned by ANY engine (local or sidecar) undergoes mandatory
    validate_candidates(..., verify_artifact_hash=True) inside the API.
  - P1 (stratum) remains unimplemented (400 UNSUPPORTED_MODE).
  - B6 (trained_stair) routes to the optional authenticated ML sidecar (zero fallback).
"""

import json
import time
import urllib.error
import urllib.request
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from stratum_api.dependencies import (
    AuthContext,
    get_app_settings,
    get_auth_context,
    get_db,
    require_csrf_if_cookie,
)
from stratum_api.routes.repositories import _get_snap_generation, _require_repo_or_404
from stratum_api.schemas.retrieval import (
    RetrievalModesResponse,
    RetrievalModeStatus,
    RetrievalQueryRequest,
    RetrievalQueryResponse,
    RetrievalResultItem,
)
from stratum_core.config import Settings
from stratum_core.errors import NotFoundError, StratumError
from stratum_core.ingestion.artifacts import ArtifactStore
from stratum_core.ingestion.policy import validate_commit_or_ref
from stratum_core.memory.dynamic import (
    rrf_fuse_stair_and_dynamic,
    search_dynamic_memory,
)
from stratum_core.retrieval.baselines.bm25 import BM25Index
from stratum_core.retrieval.interfaces import (
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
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
    ModelCheckpoint,
    Snapshot,
    SymbolVersion,
)
from stratum_core.types import RepoRole

router = APIRouter(prefix="/api/v1/retrieval", tags=["retrieval"])

_MAX_SNIPPET_BYTES = 1024
_ALLOWED_SIDECAR_PREFIXES = (
    "http://127.0.0.1:",
    "http://localhost:",
    "http://host.docker.internal:",
    "http://ml-sidecar:",
)


def _resolve_active_checkpoint(
    db: Session,
    repo_id: Any,
    explicit_key: str | None,
) -> tuple[str | None, str | None, int | None, str | None]:
    """Return (checkpoint_key, expected_adapter_sha256, tuple_epoch, anchor_key)."""
    if explicit_key:
        ck = db.scalar(
            select(ModelCheckpoint).where(ModelCheckpoint.checkpoint_key == explicit_key)
        )
        if ck is None:
            raise StratumError(
                "CHECKPOINT_NOT_FOUND",
                f"Requested checkpoint '{explicit_key}' is not registered.",
                404,
            )
        return (ck.checkpoint_key, ck.adapter_or_weights_sha256, None, None)

    cur = db.scalar(
        select(ActiveModelTuple).where(
            ActiveModelTuple.repository_id == repo_id,
            ActiveModelTuple.namespace_key == "default",
            ActiveModelTuple.is_current.is_(True),
        )
    )
    if cur is None:
        return (None, None, None, None)
    ck = db.get(ModelCheckpoint, cur.checkpoint_id)
    if ck is None:
        raise StratumError(
            "ACTIVE_CHECKPOINT_MISSING",
            "Active serving tuple references a missing checkpoint record.",
            503,
        )
    return (ck.checkpoint_key, ck.adapter_or_weights_sha256, int(cur.epoch), cur.anchor_key)


def _sidecar_base_url(settings: Settings) -> str | None:
    raw = settings.ml_sidecar_url.strip().rstrip("/")
    if not raw or not settings.ml_sidecar_token.get_secret_value().strip():
        return None
    if not raw.startswith(_ALLOWED_SIDECAR_PREFIXES):
        return None
    return raw


def _probe_sidecar_health(settings: Settings) -> dict[str, Any] | None:
    base = _sidecar_base_url(settings)
    if base is None:
        return None
    req = urllib.request.Request(  # noqa: S310
        f"{base}/health",
        headers={
            "Authorization": f"Bearer {settings.ml_sidecar_token.get_secret_value().strip()}"
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:  # noqa: S310
            if resp.status != 200:
                return None
            return dict(json.loads(resp.read().decode("utf-8")))
    except Exception:
        return None


def _call_sidecar_retrieve(
    settings: Settings, payload: dict[str, Any]
) -> dict[str, Any]:
    base = _sidecar_base_url(settings)
    if base is None:
        raise StratumError(
            "MODE_RUNTIME_UNAVAILABLE",
            "Optional local ML sidecar is not configured on this server.",
            503,
        )
    raw = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        f"{base}/retrieve",
        data=raw,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {settings.ml_sidecar_token.get_secret_value().strip()}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(  # noqa: S310
            req, timeout=settings.ml_sidecar_timeout_seconds
        ) as resp:
            return dict(json.loads(resp.read().decode("utf-8")))
    except urllib.error.HTTPError as exc:
        if exc.code == 503:
            raise StratumError(
                "MODE_RUNTIME_UNAVAILABLE",
                "Requested mode is not loaded on the ML sidecar.",
                503,
            ) from exc
        raise StratumError(
            "ML_SIDECAR_ERROR",
            f"ML sidecar returned HTTP {exc.code}.",
            502,
        ) from exc
    except Exception as exc:
        raise StratumError(
            "MODE_RUNTIME_UNAVAILABLE",
            "Optional local ML sidecar is unreachable or timed out; zero fallback applied.",
            503,
        ) from exc


def _build_mode_statuses(settings: Settings) -> list[RetrievalModeStatus]:
    health = _probe_sidecar_health(settings)
    sm = (health or {}).get("modes", {})

    def _ml_status(mode: str, baseline_id: str, offline_detail: str) -> RetrievalModeStatus:
        info = sm.get(mode, {})
        if info.get("available"):
            mid = info.get("model_id") or ""
            rev = (info.get("model_revision") or "")[:10]
            dev = (health or {}).get("device", "unknown")
            extra = f" [{info['variant']}]" if info.get("variant") else ""
            return RetrievalModeStatus(
                mode=mode,
                baseline_id=baseline_id,
                available=True,
                status="ready",
                detail=f"Live via bounded local ML sidecar ({mid}@{rev}, device={dev}){extra}.",
            )
        return RetrievalModeStatus(
            mode=mode,
            baseline_id=baseline_id,
            available=False,
            status="offline_ml_runtime",
            detail=offline_detail,
        )

    return [
        RetrievalModeStatus(
            mode="bm25",
            baseline_id="B1",
            available=True,
            status="ready",
            detail="Live in-process Okapi BM25 over pinned snapshot active symbols.",
        ),
        _ml_status(
            "dense",
            "B2",
            "Requires isolated .venv-ml (BAAI/bge-small-en-v1.5 + FAISS) sidecar or runner.",
        ),
        _ml_status(
            "hybrid",
            "B3",
            "Requires both B1 (BM25) and B2 (dense FAISS) via sidecar; zero fallback to BM25.",
        ),
        _ml_status(
            "dsi",
            "B4",
            "Requires GPU ML sidecar with trained DSI opaque-ID LoRA checkpoint.",
        ),
        _ml_status(
            "zero_shot_structural",
            "B5",
            "Requires GPU ML sidecar with pinned Qwen2.5-Coder-1.5B-Instruct.",
        ),
        _ml_status(
            "trained_stair",
            "B6",
            "Requires GPU ML sidecar with trained STAIR LoRA checkpoint (b6_stair_v3_seed42) "
            "and version-scoped prefix trie.",
        ),
        RetrievalModeStatus(
            mode="dynamic_memory",
            baseline_id="DYN",
            available=True,
            status="ready",
            detail=(
                "Live in-process Okapi BM25 strictly over pinned snapshot cumulative "
                "dynamic memory entries (dynamic_bm25_v1)."
            ),
        ),
        _ml_status(
            "stair_dynamic_prototype",
            "B6+DYN",
            "Fixed RRF (k0=60) prototype combining trained_stair (sidecar) + dynamic_memory; "
            "returns 503 if parametric branch unavailable (no silent fallback).",
        ),
        RetrievalModeStatus(
            mode="stratum",
            baseline_id="P1",
            available=bool(sm.get("trained_stair", {}).get("available")),
            status=(
                "ready"
                if sm.get("trained_stair", {}).get("available")
                else "offline_ml_runtime"
            ),
            detail=(
                "Adaptive P1 router (router_policy_v1): dynamic_memory probe + calibrated "
                "trained_stair sidecar + weighted RRF (k0=60); returns degraded_dynamic_only "
                "ONLY when allow_degraded=true."
            ),
        ),
    ]


@router.get("/modes", response_model=RetrievalModesResponse)
def list_retrieval_modes(
    _ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> RetrievalModesResponse:
    """Return honest per-mode serving readiness (no fake configured states)."""
    return RetrievalModesResponse(modes=_build_mode_statuses(settings))


@router.post("/query", response_model=RetrievalQueryResponse)
def query_retrieval(
    payload: RetrievalQueryRequest,
    ctx: AuthContext = Depends(require_csrf_if_cookie),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_app_settings),  # noqa: B008
) -> RetrievalQueryResponse:
    """Execute real version-pinned retrieval against an authorized ready snapshot."""
    t0 = time.perf_counter()
    repo = _require_repo_or_404(db, ctx, payload.repository_id, min_role=RepoRole.VIEWER)
    validated_sha = validate_commit_or_ref(payload.commit_sha, require_exact_sha=True)

    # Strict mode gate: zero silent fallback between retrieval methods
    sidecar_available_for_p1 = False
    if payload.mode == "stratum":
        health = _probe_sidecar_health(settings)
        sidecar_available_for_p1 = bool(
            health is not None
            and health.get("modes", {}).get("trained_stair", {}).get("available")
        )
        if not sidecar_available_for_p1 and not payload.allow_degraded:
            raise StratumError(
                "MODE_RUNTIME_UNAVAILABLE",
                "Mode 'stratum' (P1) requires the optional ML/GPU sidecar for full adaptive "
                "routing (or pass allow_degraded=true for explicit degraded_dynamic_only).",
                503,
            )
    elif payload.mode not in ("bm25", "dynamic_memory"):
        required_sidecar_mode = (
            "trained_stair" if payload.mode == "stair_dynamic_prototype" else payload.mode
        )
        health = _probe_sidecar_health(settings)
        if (
            health is None
            or not health.get("modes", {}).get(required_sidecar_mode, {}).get("available")
        ):
            raise StratumError(
                "MODE_RUNTIME_UNAVAILABLE",
                f"Mode '{payload.mode}' requires the isolated ML/GPU runtime (.venv-ml) "
                "sidecar and is not served by the lightweight base API container. "
                "Inspect persisted evaluation runs under /api/v1/evaluations.",
                503,
            )

    snap = db.scalar(
        select(Snapshot).where(
            Snapshot.repository_id == repo.id,
            Snapshot.commit_sha == validated_sha.raw,
            Snapshot.state == "ready",
        )
    )
    if snap is None:
        raise NotFoundError("Snapshot not found or not ready.")

    gen = _get_snap_generation(db, repo.id, snap.id)
    if gen is None:
        raise StratumError(
            "GENERATION_NOT_READY",
            "Snapshot has no published index generation.",
            409,
        )

    sym_rows = list(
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

    store = ArtifactStore(settings.artifacts_dir)
    candidates: list[CandidateDocument] = []
    for s in sym_rows:
        snippet = ""
        try:
            slice_end = min(s.end_byte, s.start_byte + _MAX_SNIPPET_BYTES)
            raw_blob = store._blob_path(s.blob_sha256).read_bytes()
            if slice_end <= len(raw_blob):
                snippet = raw_blob[s.start_byte : slice_end].decode("utf-8", errors="replace")
        except Exception:
            snippet = ""
        candidates.append(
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
                is_active=s.is_active,
            )
        )

    model_id: str | None = None
    model_rev: str | None = None
    q_ctx = RetrievalQueryContext(
        repository_id=repo.id,
        commit_sha=snap.commit_sha,
        index_generation_id=gen.id,
        query=payload.query,
        mode=payload.mode,
        top_k=payload.top_k,
    )
    by_id = {c.symbol_version_id: c for c in candidates}
    by_addr = {c.qualified_address: c for c in candidates}
    sel_ckpt_key, sel_ckpt_sha, active_epoch, active_anchor = (
        _resolve_active_checkpoint(db, repo.id, payload.checkpoint_key)
        if payload.mode in ("trained_stair", "stair_dynamic_prototype", "stratum")
        else (None, None, None, None)
    )
    sidecar_ckpt_fields: dict[str, Any] = {}
    if sel_ckpt_key:
        sidecar_ckpt_fields["checkpoint_key"] = sel_ckpt_key
    if sel_ckpt_sha:
        sidecar_ckpt_fields["expected_adapter_sha256"] = sel_ckpt_sha

    if payload.mode == "bm25":
        index = BM25Index(
            repository_id=repo.id,
            commit_sha=snap.commit_sha,
            index_generation_id=gen.id,
            documents=candidates,
        )
        raw_cands, trace = index.search(payload.query, top_k=payload.top_k * 2)
    elif payload.mode == "dynamic_memory":
        dyn_filters = [
            DynamicMemoryRevision.repository_id == repo.id,
            DynamicMemoryRevision.snapshot_id == snap.id,
            DynamicMemoryRevision.index_generation_id == gen.id,
            DynamicMemoryRevision.state.in_(("published", "superseded")),
        ]
        if repo.anchor_snapshot_id is not None:
            anc_snap = db.get(Snapshot, repo.anchor_snapshot_id)
            if anc_snap is not None:
                dyn_filters.append(
                    DynamicMemoryRevision.anchor_key == f"snap:{anc_snap.commit_sha}"
                )
        dyn_rev = db.scalar(
            select(DynamicMemoryRevision)
            .where(*dyn_filters)
            .order_by(DynamicMemoryRevision.revision_seq.desc())
            .limit(1)
        )
        if dyn_rev is None:
            raise StratumError(
                "DYNAMIC_MEMORY_NOT_READY",
                "Snapshot has no published dynamic memory revision. Run backfill or sync.",
                409,
            )
        raw_cands, trace = search_dynamic_memory(
            db, revision=dyn_rev, query=payload.query, top_k=payload.top_k * 2
        )
    elif payload.mode == "stair_dynamic_prototype":
        proto_filters = [
            DynamicMemoryRevision.repository_id == repo.id,
            DynamicMemoryRevision.snapshot_id == snap.id,
            DynamicMemoryRevision.index_generation_id == gen.id,
            DynamicMemoryRevision.state.in_(("published", "superseded")),
        ]
        if repo.anchor_snapshot_id is not None:
            anc_snap = db.get(Snapshot, repo.anchor_snapshot_id)
            if anc_snap is not None:
                proto_filters.append(
                    DynamicMemoryRevision.anchor_key == f"snap:{anc_snap.commit_sha}"
                )
        dyn_rev = db.scalar(
            select(DynamicMemoryRevision)
            .where(*proto_filters)
            .order_by(DynamicMemoryRevision.revision_seq.desc())
            .limit(1)
        )
        if dyn_rev is None:
            raise StratumError(
                "DYNAMIC_MEMORY_NOT_READY",
                "Snapshot has no published dynamic memory revision for combined prototype.",
                409,
            )
        t_dyn0 = time.perf_counter()
        dyn_raw, dyn_trace = search_dynamic_memory(
            db, revision=dyn_rev, query=payload.query, top_k=payload.top_k * 2
        )
        dyn_ms = round((time.perf_counter() - t_dyn0) * 1000.0, 3)
        dyn_val, _drej, _drsn = validate_candidates(
            dyn_raw,
            q_ctx,
            by_id,
            by_addr,
            artifacts=store,
            verify_artifact_hash=True,
        )

        t_par0 = time.perf_counter()
        sc_resp = _call_sidecar_retrieve(
            settings,
            {
                "mode": "trained_stair",
                "query": payload.query,
                "repository_id": str(repo.id),
                "repository_slug": repo.name,
                "commit_sha": snap.commit_sha,
                "top_k": payload.top_k,
                **sidecar_ckpt_fields,
                "candidates": [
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
                    for c in candidates
                ],
            },
        )
        par_ms = round((time.perf_counter() - t_par0) * 1000.0, 3)
        par_raw = [
            RawCandidate(
                symbol_version_id_or_address=str(rc["symbol_version_id_or_address"]),
                score=float(rc["score"]),
                score_type=str(rc["score_type"]),
                route=str(rc["route"]),
                is_opaque_id=bool(rc.get("is_opaque_id", False)),
            )
            for rc in sc_resp.get("candidates", [])
        ]
        par_val, _prej, _prsn = validate_candidates(
            par_raw,
            q_ctx,
            by_id,
            by_addr,
            artifacts=store,
            verify_artifact_hash=True,
        )
        raw_cands, fusion_trace = rrf_fuse_stair_and_dynamic(
            par_val,
            dyn_val,
            rrf_k0=60,
            w_parametric=1.0,
            w_dynamic=1.0,
            top_k=payload.top_k,
        )
        model_id = sc_resp.get("model_id")
        model_rev = sc_resp.get("model_revision")
        trace = {
            **fusion_trace,
            "prototype_label": "fixed_rrf_prototype_not_p1",
            "active_tuple_epoch": active_epoch,
            "active_anchor_key": active_anchor,
            "parametric_latency_ms": par_ms,
            "dynamic_latency_ms": dyn_ms,
            "parametric_trace": dict(sc_resp.get("trace", {})),
            "dynamic_trace": dyn_trace,
        }
    elif payload.mode == "stratum":
        p1_filters = [
            DynamicMemoryRevision.repository_id == repo.id,
            DynamicMemoryRevision.snapshot_id == snap.id,
            DynamicMemoryRevision.index_generation_id == gen.id,
            DynamicMemoryRevision.state.in_(("published", "superseded")),
        ]
        if repo.anchor_snapshot_id is not None:
            anc_snap = db.get(Snapshot, repo.anchor_snapshot_id)
            if anc_snap is not None:
                p1_filters.append(
                    DynamicMemoryRevision.anchor_key == f"snap:{anc_snap.commit_sha}"
                )
        dyn_rev = db.scalar(
            select(DynamicMemoryRevision)
            .where(*p1_filters)
            .order_by(DynamicMemoryRevision.revision_seq.desc())
            .limit(1)
        )
        dyn_val = []
        p1_dyn_trace: dict[str, Any] = {}
        dyn_ms = 0.0
        dyn_avail = dyn_rev is not None
        if dyn_rev is not None:
            td0 = time.perf_counter()
            dyn_raw, p1_dyn_trace = search_dynamic_memory(
                db, revision=dyn_rev, query=payload.query, top_k=payload.top_k * 2
            )
            dyn_ms = round((time.perf_counter() - td0) * 1000.0, 3)
            dyn_val, _drej, _drsn = validate_candidates(
                dyn_raw, q_ctx, by_id, by_addr, artifacts=store, verify_artifact_hash=True
            )

        par_val = []
        par_trace: dict[str, Any] = {}
        par_ms = 0.0
        if sidecar_available_for_p1:
            tp0 = time.perf_counter()
            sc_resp = _call_sidecar_retrieve(
                settings,
                {
                    "mode": "trained_stair",
                    "query": payload.query,
                    "repository_id": str(repo.id),
                    "repository_slug": repo.name,
                    "commit_sha": snap.commit_sha,
                    "top_k": payload.top_k,
                    **sidecar_ckpt_fields,
                    "candidates": [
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
                        for c in candidates
                    ],
                },
            )
            par_ms = round((time.perf_counter() - tp0) * 1000.0, 3)
            par_raw = [
                RawCandidate(
                    symbol_version_id_or_address=str(rc["symbol_version_id_or_address"]),
                    score=float(rc["score"]),
                    score_type=str(rc["score_type"]),
                    route=str(rc["route"]),
                    is_opaque_id=bool(rc.get("is_opaque_id", False)),
                )
                for rc in sc_resp.get("candidates", [])
            ]
            par_val, _prej, _prsn = validate_candidates(
                par_raw, q_ctx, by_id, by_addr, artifacts=store, verify_artifact_hash=True
            )
            model_id = sc_resp.get("model_id")
            model_rev = sc_resp.get("model_revision")
            par_trace = dict(sc_resp.get("trace", {}))

        signals = extract_query_signals(
            payload.query,
            dyn_available=dyn_avail,
            dyn_member_count=dyn_rev.member_count if dyn_rev is not None else 0,
            dyn_results=dyn_val,
            param_available=sidecar_available_for_p1,
            param_results=par_val,
        )
        pol = RouterPolicy()
        r_res = route_adaptive_p1(
            signals,
            policy=pol,
            dyn_results=dyn_val,
            param_results=par_val,
            top_k=payload.top_k,
            allow_degraded_dynamic=payload.allow_degraded,
        )
        raw_cands = r_res.candidates
        trace = {
            "router_policy_version": pol.policy_version,
            "policy_sha256": r_res.policy_sha256,
            "route_action": r_res.action,
            "route_reason": r_res.reason,
            "degraded": r_res.degraded,
            "paths_executed": r_res.paths_executed,
            "active_tuple_epoch": active_epoch,
            "active_anchor_key": active_anchor,
            "checkpoint_key": par_trace.get("variant") or sel_ckpt_key,
            "adapter_sha256": par_trace.get("adapter_sha256") or sel_ckpt_sha,
            "dynamic_latency_ms": dyn_ms,
            "parametric_latency_ms": par_ms,
            "branch_provenance": r_res.branch_provenance,
            "dynamic_trace": p1_dyn_trace,
            "parametric_trace": par_trace,
        }
    else:
        sc_resp = _call_sidecar_retrieve(
            settings,
            {
                "mode": payload.mode,
                "query": payload.query,
                "repository_id": str(repo.id),
                "repository_slug": repo.name,
                "commit_sha": snap.commit_sha,
                "top_k": payload.top_k,
                **sidecar_ckpt_fields,
                "candidates": [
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
                    for c in candidates
                ],
            },
        )
        raw_cands = [
            RawCandidate(
                symbol_version_id_or_address=str(rc["symbol_version_id_or_address"]),
                score=float(rc["score"]),
                score_type=str(rc["score_type"]),
                route=str(rc["route"]),
                is_opaque_id=bool(rc.get("is_opaque_id", False)),
            )
            for rc in sc_resp.get("candidates", [])
        ]
        model_id = sc_resp.get("model_id")
        model_rev = sc_resp.get("model_revision")
        trace = dict(sc_resp.get("trace", {}))
        if active_epoch is not None:
            trace.setdefault("active_tuple_epoch", active_epoch)
        if active_anchor is not None:
            trace.setdefault("active_anchor_key", active_anchor)
        if sel_ckpt_key and "checkpoint_key" not in trace:
            trace["checkpoint_key"] = trace.get("variant") or sel_ckpt_key

    validated, rejected_count, rejection_reasons = validate_candidates(
        raw_cands,
        q_ctx,
        by_id,
        by_addr,
        artifacts=store,
        verify_artifact_hash=True,
    )
    abstained = len(validated) == 0
    abstention_reason: str | None = None
    if not candidates:
        abstention_reason = "EMPTY_NAMESPACE"
    elif abstained:
        abstention_reason = "NO_VALID_CANDIDATES"

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return RetrievalQueryResponse(
        repository_id=repo.id,
        resolved_commit_sha=snap.commit_sha,
        index_generation_id=gen.id,
        generation_seq=gen.generation_seq,
        mode=payload.mode,
        model_id=model_id,
        model_revision=model_rev,
        latency_ms=elapsed_ms,
        abstained=abstained,
        abstention_reason=abstention_reason,
        rejected_count=rejected_count,
        rejection_reasons=rejection_reasons,
        raw_candidate_count=len(raw_cands),
        raw_invalid_count=rejection_reasons.get("NOT_IN_SNAPSHOT", 0),
        results=[
            RetrievalResultItem(
                rank=v.rank,
                symbol_version_id=v.symbol_version_id,
                lineage_id=v.lineage_id,
                qualified_address=v.qualified_address,
                symbol_name=v.symbol_name,
                symbol_kind=v.symbol_kind,
                file_path=v.file_path,
                start_line=v.start_line,
                end_line=v.end_line,
                content_hash=v.content_hash,
                blob_sha256=v.blob_sha256,
                route=v.route,
                score=v.score,
                score_type=v.score_type,
                validation_status="verified",
            )
            for v in validated
        ],
        trace=trace,
    )
