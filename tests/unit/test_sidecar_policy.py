"""Unit tests for bounded local ML sidecar policy & zero-silent-fallback enforcement."""

from pathlib import Path

from pydantic import SecretStr

from stratum_api.routes.retrieval import _build_mode_statuses, _sidecar_base_url
from stratum_core.config import Settings


def _make_settings(url: str = "", token: str = "") -> Settings:
    return Settings(
        database_url=SecretStr("postgresql+psycopg://u:p@127.0.0.1:5432/stratum"),
        ml_sidecar_url=url,
        ml_sidecar_token=SecretStr(token),
    )


def test_sidecar_url_allowlist_fail_closed() -> None:
    # Missing URL or token -> None
    assert _sidecar_base_url(_make_settings("", "")) is None
    assert _sidecar_base_url(_make_settings("http://127.0.0.1:8090", "")) is None
    # Non-loopback / remote / SSRF origins rejected!
    assert _sidecar_base_url(_make_settings("http://169.254.169.254:80", "x" * 24)) is None
    assert _sidecar_base_url(_make_settings("https://evil.example.com:443", "x" * 24)) is None
    assert _sidecar_base_url(_make_settings("http://10.0.0.5:8090", "x" * 24)) is None
    # Approved loopback & Docker Desktop host alias allowed
    assert (
        _sidecar_base_url(_make_settings("http://127.0.0.1:8090/", "x" * 24))
        == "http://127.0.0.1:8090"
    )
    assert (
        _sidecar_base_url(_make_settings("http://host.docker.internal:8090", "x" * 24))
        == "http://host.docker.internal:8090"
    )


def test_default_modes_honest_offline_no_fake_ready() -> None:
    modes = {m.mode: m for m in _build_mode_statuses(_make_settings())}
    assert modes["bm25"].available is True and modes["bm25"].status == "ready"
    assert modes["dynamic_memory"].available is True and modes["dynamic_memory"].status == "ready"
    for m in (
        "dense",
        "hybrid",
        "dsi",
        "zero_shot_structural",
        "trained_stair",
        "stair_dynamic_prototype",
        "stratum",
    ):
        assert modes[m].available is False
        assert modes[m].status == "offline_ml_runtime"


def test_v2_manifest_lf_integrity_and_zero_cross_split_dups() -> None:
    import hashlib
    import json

    from stratum_core.evaluation.splits import canonical_sha256

    mpath = Path("data/manifests/phase04_dataset_manifest_v2.json")
    if not mpath.is_file():
        return
    m = json.loads(mpath.read_text(encoding="utf-8"))
    body = {k: v for k, v in m.items() if k != "manifest_sha256"}
    assert canonical_sha256(body) == m["manifest_sha256"]
    assert m["leakage_audit"]["query_family_violations"] == 0
    assert m["leakage_audit"]["remaining_cross_split_near_duplicates_ge_080"] == 0
    assert m["split_no_answer_counts"]["val"] >= 10
    assert m["split_no_answer_counts"]["test"] >= 10
    assert m["split_no_answer_counts"]["test_unseen_repo"] >= 6

    import pytest

    c_path = Path("data/generated/phase04_v2/corpus.jsonl")
    q_path = Path("data/generated/phase04_v2/queries.jsonl")
    if not c_path.is_file() or not q_path.is_file():
        pytest.skip("Gitignored data/generated/phase04_v2 JSONL files not present in CI checkout.")
    c_raw = c_path.read_bytes()
    q_raw = q_path.read_bytes()
    assert b"\r\n" not in c_raw and b"\r\n" not in q_raw
    assert hashlib.sha256(c_raw).hexdigest() == m["corpus_jsonl_sha256"]
    assert hashlib.sha256(q_raw).hexdigest() == m["queries_jsonl_sha256"]


def test_sidecar_call_rejects_unconfigured_and_unreachable_fail_closed(
    monkeypatch: object,
) -> None:
    import io
    import urllib.error
    import urllib.request

    import pytest

    from stratum_api.routes.retrieval import _call_sidecar_retrieve
    from stratum_core.errors import StratumError

    with pytest.raises(StratumError) as exc1:
        _call_sidecar_retrieve(_make_settings("", ""), {"mode": "dense"})
    assert exc1.value.code == "MODE_RUNTIME_UNAVAILABLE"
    assert exc1.value.status_code == 503

    def _raise_conn_refused(*_a: object, **_kw: object) -> object:
        raise urllib.error.URLError("connection refused")

    mp = monkeypatch  # type: ignore[assignment]
    mp.setattr(urllib.request, "urlopen", _raise_conn_refused)
    # Unreachable closed loopback port with valid token -> honest 503 (never fallback!)
    with pytest.raises(StratumError) as exc2:
        _call_sidecar_retrieve(
            Settings(
                database_url=SecretStr("postgresql+psycopg://u:p@127.0.0.1:5432/s"),
                ml_sidecar_url="http://127.0.0.1:59999",
                ml_sidecar_token=SecretStr("x" * 24),
                ml_sidecar_timeout_seconds=1.0,
            ),
            {"mode": "dense"},
        )
    assert exc2.value.code == "MODE_RUNTIME_UNAVAILABLE"
    assert exc2.value.status_code == 503

    def _raise_401(*_a: object, **_kw: object) -> object:
        raise urllib.error.HTTPError(
            "http://127.0.0.1:8090/retrieve", 401, "Unauthorized", {}, io.BytesIO(b"")  # type: ignore[arg-type]
        )

    mp.setattr(urllib.request, "urlopen", _raise_401)
    with pytest.raises(StratumError) as exc3:
        _call_sidecar_retrieve(
            Settings(
                database_url=SecretStr("postgresql+psycopg://u:p@127.0.0.1:5432/s"),
                ml_sidecar_url="http://127.0.0.1:8090",
                ml_sidecar_token=SecretStr("x" * 24),
                ml_sidecar_timeout_seconds=1.0,
            ),
            {"mode": "dense"},
        )
    assert exc3.value.code == "ML_SIDECAR_ERROR"
    assert exc3.value.status_code == 502


def test_faiss_cache_key_changes_with_candidate_manifest() -> None:
    from stratum_core.evaluation.splits import canonical_sha256

    h1 = canonical_sha256([("sv_a", "hash_1"), ("sv_b", "hash_2")])
    h2 = canonical_sha256([("sv_a", "hash_1"), ("sv_b", "hash_MUTATED")])
    assert h1 != h2
