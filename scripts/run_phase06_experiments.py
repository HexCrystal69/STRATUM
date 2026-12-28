"""STRATUM Phase 06 — Frozen Experiments & Matched Rebuild-vs-Incremental Cost Benchmark.

Covers:
  A) stratum-fixture-py sequential C0 -> C1 -> C2 -> C3 -> C4 with strictly C0-anchor-only
     TinyCharCausalLM (weights SHA-256 verified unchanged before C0 and after C4!).
  B) Real public repository transition: encode/httpx 4fb9528c2f -> e347fb5e93 (read-only v3).
  C) Matched 5-repeat full dynamic rebuild vs incremental update cost benchmark +
     canonical logical_checksum_sha256 equivalence proof!
"""

from __future__ import annotations

import hashlib
import json
import statistics
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_core.ingestion.parsers.python_parser import PythonStructuralParser  # noqa: E402
from stratum_core.memory.dynamic import (  # noqa: E402
    ActiveSymbolInput,
    AnchorSymbolState,
    compute_dynamic_membership,
    compute_entry_features,
    compute_logical_checksum,
    rrf_fuse_stair_and_dynamic,
    search_dynamic_entries,
    verify_rebuild_equivalence,
)
from stratum_core.retrieval.interfaces import (  # noqa: E402
    CandidateDocument,
    RawCandidate,
    RetrievalQueryContext,
)
from stratum_core.retrieval.trie import SnapshotAddressTrie  # noqa: E402
from stratum_core.retrieval.validation import validate_candidates  # noqa: E402
from stratum_core.structure.hierarchy import compute_structural_fingerprint  # noqa: E402
from stratum_core.structure.lineage import (  # noqa: E402
    SymbolSnapshotRecord,
    resolve_lineage_and_diff,
)
from stratum_core.training.serialization import compute_module_hints, format_query_prompt  # noqa: E402

FIXTURE_REPO = REPO_ROOT / "data" / "fixtures" / "stratum-fixture-py"
C0_CKPT_DIR = REPO_ROOT / "artifacts" / "checkpoints" / "cpu_fixture_c0_anchor"
V3_CORPUS = REPO_ROOT / "data" / "generated" / "phase04_v3" / "corpus.jsonl"
B6_CKPT_FILE = REPO_ROOT / "artifacts" / "checkpoints" / "b6_stair_v3_seed42" / "adapter_model.safetensors"
OUT_DIR = REPO_ROOT / "experiments" / "results" / "phase06_dynamic_memory"

FIXTURE_COMMITS = [
    ("C0", "0e73dbe4b51dc28748cba6f125284d17460396f8"),
    ("C1", "dfe2eb27a7fda76e784d8154038c4a689263d0f0"),
    ("C2", "e4cc9987ea1d0c2dd2978294884c62118f37d0f2"),
    ("C3", "cd0fdcfd1433a5d761525e0913124cbca37c4306"),
    ("C4", "4b0016e379e658c8aa7168c58bfd3343fc5bd3eb"),
]


class _MemEntry:
    def __init__(
        self,
        sym: ActiveSymbolInput,
        reason: str,
        prov: dict[str, Any],
        doc_len: int,
        tf: dict[str, int],
        sha: str,
        reused_from: str | None,
    ) -> None:
        self.symbol_version_id = sym.symbol_version_id
        self.lineage_id = sym.lineage_id
        self.qualified_address = sym.qualified_address
        self.membership_reason = reason
        self.change_provenance_json = prov
        self.doc_len = doc_len
        self.term_freqs_json = tf
        self.entry_payload_sha256 = sha
        self.reused_from_revision_id = reused_from


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _parse_fixture_commit(
    repo_uuid: uuid.UUID,
    commit_sha: str,
    prev_records: list[SymbolSnapshotRecord] | None,
) -> tuple[list[SymbolSnapshotRecord], list[ActiveSymbolInput], list[CandidateDocument], dict[str, int]]:
    parser = PythonStructuralParser()
    ls_out = subprocess.check_output(
        ["git", "-C", str(FIXTURE_REPO), "ls-tree", "-r", "--name-only", commit_sha], text=True
    )
    new_recs: list[SymbolSnapshotRecord] = []
    snippet_by_sv: dict[str, str] = {}
    sig_by_sv: dict[str, str] = {}
    gen_id = uuid.uuid5(uuid.NAMESPACE_OID, f"stratum-fixture-py:{commit_sha}")
    meta_by_sv: dict[str, Any] = {}

    for rel in sorted(ln.strip() for ln in ls_out.splitlines() if ln.strip().endswith(".py")):
        raw = subprocess.check_output(["git", "-C", str(FIXTURE_REPO), "show", f"{commit_sha}:{rel}"])
        bsha = hashlib.sha256(raw).hexdigest()
        res = parser.parse_file(rel, raw)
        for s in res.symbols:
            fp = compute_structural_fingerprint(
                raw[s.start_byte : s.end_byte], symbol_name=s.symbol_name, symbol_kind=s.symbol_kind
            )
            sv_id = "sv_" + hashlib.sha256(f"{commit_sha}:{s.qualified_address}".encode()).hexdigest()[:24]
            snippet_by_sv[sv_id] = raw[s.start_byte : min(s.end_byte, s.start_byte + 200)].decode(
                "utf-8", errors="replace"
            )
            sig_by_sv[sv_id] = s.signature_text
            meta_by_sv[sv_id] = s
            new_recs.append(
                SymbolSnapshotRecord(
                    symbol_version_id=sv_id,
                    lineage_id="",
                    qualified_address=s.qualified_address,
                    symbol_name=s.symbol_name,
                    symbol_kind=s.symbol_kind,
                    file_path=s.file_path,
                    decorator_role=s.decorator_role,
                    start_line=s.start_line,
                    end_line=s.end_line,
                    start_byte=s.start_byte,
                    end_byte=s.end_byte,
                    blob_sha256=bsha,
                    body_hash=s.body_hash,
                    normalized_ast_hash=fp.normalized_ast_hash,
                    normalized_ast_nodes=fp.normalized_ast_nodes,
                    normalized_tokens=fp.normalized_tokens,
                    docstring_stripped_hash=fp.docstring_stripped_hash,
                    parse_status=s.parse_status,
                )
            )

    if prev_records is None:
        assigned = {
            r.symbol_version_id: "ln_" + hashlib.sha256(r.qualified_address.encode()).hexdigest()[:24]
            for r in new_recs
        }
        chg_counts = {"initial_anchor": len(new_recs)}
    else:
        res_diff = resolve_lineage_and_diff(
            prev_records, new_recs, repository_id=repo_uuid, target_commit_sha=commit_sha
        )
        assigned = res_diff.assigned_lineages
        chg_counts = dict(res_diff.counts_by_kind)

    out_recs: list[SymbolSnapshotRecord] = []
    inputs: list[ActiveSymbolInput] = []
    cands: list[CandidateDocument] = []
    for r in new_recs:
        lid = assigned[r.symbol_version_id]
        out_recs.append(SymbolSnapshotRecord(**{**r.__dict__, "lineage_id": lid}))
        inputs.append(
            ActiveSymbolInput(
                symbol_version_id=r.symbol_version_id,
                lineage_id=lid,
                qualified_address=r.qualified_address,
                symbol_name=r.symbol_name,
                symbol_kind=r.symbol_kind,
                file_path=r.file_path,
                body_hash=r.body_hash,
                blob_sha256=r.blob_sha256,
                signature_text=sig_by_sv[r.symbol_version_id],
                snippet=snippet_by_sv[r.symbol_version_id],
            )
        )
        cands.append(
            CandidateDocument(
                repository_id=repo_uuid,
                commit_sha=commit_sha,
                index_generation_id=gen_id,
                symbol_version_id=r.symbol_version_id,
                lineage_id=lid,
                qualified_address=r.qualified_address,
                symbol_name=r.symbol_name,
                symbol_kind=r.symbol_kind,
                file_path=r.file_path,
                start_line=r.start_line,
                end_line=r.end_line,
                start_byte=r.start_byte,
                end_byte=r.end_byte,
                blob_sha256=r.blob_sha256,
                body_hash=r.body_hash,
                signature_text=sig_by_sv[r.symbol_version_id],
                docstring_or_snippet=snippet_by_sv[r.symbol_version_id],
                parent_address=meta_by_sv[r.symbol_version_id].parent_address,
                is_active=True,
            )
        )
    return out_recs, inputs, cands, chg_counts


def _build_mem_timed(
    active: list[ActiveSymbolInput],
    anchor: list[AnchorSymbolState],
    reuse_map: dict[tuple[str, str, str], _MemEntry] | None,
    rev_tag: str,
) -> tuple[list[_MemEntry], dict[str, Any]]:
    t0 = time.perf_counter()
    plan = compute_dynamic_membership(active, anchor)
    entries: list[_MemEntry] = []
    ck_items: list[tuple[str, str, str, str, str]] = []
    reused = 0
    computed = 0
    bytes_reused = 0
    bytes_written = 0
    for m in plan.members:
        rk = (m.symbol.body_hash, m.symbol.qualified_address, m.symbol.symbol_name)
        hit = reuse_map.get(rk) if reuse_map is not None else None
        if hit is not None:
            reused += 1
            bytes_reused += len(json.dumps(hit.term_freqs_json, separators=(",", ":")).encode())
            entries.append(
                _MemEntry(
                    m.symbol, m.membership_reason, m.change_provenance,
                    hit.doc_len, hit.term_freqs_json, hit.entry_payload_sha256, rev_tag,
                )
            )
            ck_items.append((
                m.symbol.qualified_address, m.symbol.symbol_version_id,
                m.symbol.lineage_id, m.membership_reason, hit.entry_payload_sha256,
            ))
        else:
            f = compute_entry_features(m.symbol)
            computed += 1
            bytes_written += f.byte_size
            entries.append(
                _MemEntry(
                    m.symbol, m.membership_reason, m.change_provenance,
                    f.doc_len, f.term_freqs, f.payload_sha256, None,
                )
            )
            ck_items.append((
                m.symbol.qualified_address, m.symbol.symbol_version_id,
                m.symbol.lineage_id, m.membership_reason, f.payload_sha256,
            ))
    ms = round((time.perf_counter() - t0) * 1000.0, 4)
    return entries, {
        "eligible_count": plan.eligible_count,
        "member_count": len(entries),
        "tombstone_count": len(plan.tombstones),
        "reverted_count": plan.reverted_count,
        "counts_by_reason": plan.counts_by_reason,
        "reused_entries": reused,
        "computed_entries": computed,
        "bytes_reused": bytes_reused,
        "bytes_written": bytes_written,
        "build_wall_ms": ms,
        "logical_checksum_sha256": compute_logical_checksum(ck_items),
        "ck_items": ck_items,
    }


def _benchmark_matched(
    active: list[ActiveSymbolInput],
    anchor: list[AnchorSymbolState],
    reuse_map: dict[tuple[str, str, str], _MemEntry],
    rev_tag: str,
    repeats: int = 5,
) -> dict[str, Any]:
    inc_times: list[float] = []
    reb_times: list[float] = []
    inc_stats: dict[str, Any] = {}
    reb_stats: dict[str, Any] = {}
    for _ in range(repeats):
        _ie, inc_stats = _build_mem_timed(active, anchor, reuse_map, rev_tag)
        inc_times.append(inc_stats["build_wall_ms"])
        _re, reb_stats = _build_mem_timed(active, anchor, None, rev_tag)
        reb_times.append(reb_stats["build_wall_ms"])
    eq, c_inc, c_reb = verify_rebuild_equivalence(inc_stats["ck_items"], reb_stats["ck_items"])
    assert eq, f"REBUILD EQUIVALENCE MISMATCH: {c_inc} vs {c_reb}"
    return {
        "equivalence_verified": eq,
        "logical_checksum_sha256": c_inc,
        "eligible_count": inc_stats["eligible_count"],
        "member_count": inc_stats["member_count"],
        "tombstone_count": inc_stats["tombstone_count"],
        "incremental": {
            "median_ms": round(statistics.median(inc_times), 4),
            "min_ms": round(min(inc_times), 4),
            "max_ms": round(max(inc_times), 4),
            "reused_entries": inc_stats["reused_entries"],
            "computed_entries": inc_stats["computed_entries"],
            "bytes_reused": inc_stats["bytes_reused"],
            "bytes_written": inc_stats["bytes_written"],
        },
        "full_dynamic_rebuild": {
            "median_ms": round(statistics.median(reb_times), 4),
            "min_ms": round(min(reb_times), 4),
            "max_ms": round(max(reb_times), 4),
            "reused_entries": 0,
            "computed_entries": reb_stats["computed_entries"],
            "bytes_reused": 0,
            "bytes_written": reb_stats["bytes_written"],
        },
    }


def main() -> int:
    import torch

    from stratum_core.retrieval.decoding import constrained_beam_search
    from stratum_core.training.tiny_cpu_lm import TinyCharCausalLM

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    weights_path = C0_CKPT_DIR / "model.safetensors"
    sha_before = _sha256_file(weights_path)
    model, tok, ckpt_meta = TinyCharCausalLM.load_checkpoint(C0_CKPT_DIR, device="cpu")
    print(f"[p06] Loaded C0-anchor checkpoint sha_before={sha_before[:16]}...")

    repo_uuid = uuid.uuid5(uuid.NAMESPACE_OID, "stratum-fixture-py")
    prev_recs: list[SymbolSnapshotRecord] | None = None
    anchor_states: list[AnchorSymbolState] = []
    reuse_map: dict[tuple[str, str, str], _MemEntry] = {}
    fixture_timeline: list[dict[str, Any]] = []
    all_fixture_cands: dict[str, list[CandidateDocument]] = {}
    all_fixture_entries: dict[str, list[_MemEntry]] = {}

    for lbl, csha in FIXTURE_COMMITS:
        recs, inputs, cands, chg = _parse_fixture_commit(repo_uuid, csha, prev_recs)
        if lbl == "C0":
            anchor_states = [
                AnchorSymbolState(
                    lineage_id=i.lineage_id,
                    qualified_address=i.qualified_address,
                    body_hash=i.body_hash,
                    signature_text=i.signature_text,
                )
                for i in inputs
            ]
        entries, stats = _build_mem_timed(inputs, anchor_states, reuse_map if lbl != "C0" else None, lbl)
        bench = _benchmark_matched(inputs, anchor_states, reuse_map, lbl, repeats=5)
        # Map reusable entries strictly by exact symbol_version_id
        in_by_sv = {i.symbol_version_id: i for i in inputs}
        reuse_map = {
            (in_by_sv[e.symbol_version_id].body_hash, e.qualified_address, in_by_sv[e.symbol_version_id].symbol_name): e
            for e in entries
            if e.symbol_version_id in in_by_sv
        }
        all_fixture_cands[lbl] = cands
        all_fixture_entries[lbl] = entries
        fixture_timeline.append(
            {
                "logical_commit": lbl,
                "commit_sha": csha,
                "diff_vs_prev": chg,
                "member_count": stats["member_count"],
                "tombstone_count": stats["tombstone_count"],
                "counts_by_reason": stats["counts_by_reason"],
                "cost_comparison": bench,
            }
        )
        print(
            f"[p06-fixture] {lbl} {csha[:10]}: elig={stats['eligible_count']} "
            f"dyn={stats['member_count']} tomb={stats['tombstone_count']} "
            f"reused={bench['incremental']['reused_entries']} "
            f"comp={bench['incremental']['computed_entries']} eq={bench['equivalence_verified']}"
        )
        prev_recs = recs

    # Frozen fixture queries comparing parametric-only vs dynamic-only vs fixed RRF prototype
    fixture_queries = [
        ("C0", "validate authentication token", "pkg/auth/tokens.py::TokenService.validate_token", "anchor_hit"),
        ("C1", "invoice billing helper", "pkg/billing/invoice.py::compute_total", "added_since_anchor"),
        ("C2", "rotate authentication token", "pkg/auth/tokens.py::TokenService.rotate_token", "renamed_since_anchor"),
        ("C3", "old legacy verify function", None, "deleted_absent_at_C3"),
        ("C4", "invoice billing helper", "pkg/billing/invoice.py::compute_total", "persisted_dynamic_at_C4"),
        ("C0", "old legacy verify function", "pkg/auth/legacy.py::old_verify", "historical_C0_still_retrievable"),
    ]
    query_evals: list[dict[str, Any]] = []
    for lbl, qtxt, exp_addr, qcat in fixture_queries:
        cands = all_fixture_cands[lbl]
        entries = all_fixture_entries[lbl]
        csha = dict(FIXTURE_COMMITS)[lbl]
        gid = cands[0].index_generation_id
        by_id = {c.symbol_version_id: c for c in cands}
        by_addr = {c.qualified_address: c for c in cands}
        q_ctx = RetrievalQueryContext(
            repository_id=repo_uuid, commit_sha=csha, index_generation_id=gid,
            query=qtxt, mode="stair_dynamic_prototype", top_k=5,
        )
        # Dynamic branch
        d_raw, d_trace = search_dynamic_entries(entries, qtxt, top_k=5)
        d_val, _dr, _drs = validate_candidates(d_raw, q_ctx, by_id, by_addr)
        # Parametric C0-anchor branch
        hints = compute_module_hints(cands)
        prompt = format_query_prompt("stratum-fixture-py", qtxt, hints)
        p_ids = tok.encode(prompt, add_special_tokens=False)[-192:]
        trie = SnapshotAddressTrie(
            repository_id=repo_uuid, commit_sha=csha, index_generation_id=gid,
            addresses=[c.qualified_address for c in cands], tokenizer=tok,
        )

        def _lf(_p: Any, g: Any, _pid: list[int] = p_ids) -> list[float]:
            seq = torch.tensor([_pid + list(g)], dtype=torch.long)
            with torch.no_grad():
                logits, _ = model(seq)
            return logits[0, -1, :].tolist()

        dec = constrained_beam_search(prompt_ids=p_ids, trie=trie, logits_fn=_lf, beam_width=5, top_k=5, max_new_tokens=64)
        p_raw = [
            RawCandidate(symbol_version_id_or_address=c.address, score=c.length_norm_logprob, score_type="length_norm_logprob", route="parametric_stair")
            for c in dec.candidates
        ]
        p_val, _pr, _prs = validate_candidates(p_raw, q_ctx, by_id, by_addr)
        fused_raw, f_trace = rrf_fuse_stair_and_dynamic(p_val, d_val, rrf_k0=60, top_k=5)
        f_val, _fr, _frs = validate_candidates(fused_raw, q_ctx, by_id, by_addr)

        # Ensure deleted old_verify NEVER appears at C3
        deleted_leaked = (lbl == "C3" and any("old_verify" in v.qualified_address for v in f_val + d_val + p_val))
        assert not deleted_leaked, "CRITICAL: deleted symbol leaked at C3!"
        query_evals.append(
            {
                "commit": lbl,
                "category": qcat,
                "query": qtxt,
                "expected": exp_addr,
                "parametric_top1": p_val[0].qualified_address if p_val else None,
                "dynamic_top1": d_val[0].qualified_address if d_val else None,
                "fused_top1": f_val[0].qualified_address if f_val else None,
                "fused_top5": [v.qualified_address for v in f_val],
                "deleted_leaked": deleted_leaked,
                "fusion_provenance": f_trace["branch_provenance"],
                "dynamic_doc_count": d_trace["doc_count"],
            }
        )
        print(
            f"[p06-q] {lbl} [{qcat}] p={p_val[0].qualified_address if p_val else None} | "
            f"d={d_val[0].qualified_address if d_val else None} | "
            f"f={f_val[0].qualified_address if f_val else None}"
        )

    sha_after = _sha256_file(weights_path)
    assert sha_before == sha_after, "Checkpoint weights mutated during Phase 06 experiment!"

    # Experiment B: Real public repo transition (encode/httpx from read-only v3 corpus)
    httpx_anchor_sha = "4fb9528c2f5ac000441c3634d297e77da23067cd"
    httpx_target_sha = "e347fb5e93b91f7cf63a575f595f33db8d90fe20"
    httpx_by_sha: dict[str, list[ActiveSymbolInput]] = {httpx_anchor_sha: [], httpx_target_sha: []}
    for line in V3_CORPUS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r["commit_sha"] in httpx_by_sha:
            httpx_by_sha[r["commit_sha"]].append(
                ActiveSymbolInput(
                    symbol_version_id=r["symbol_version_id"],
                    lineage_id=r["lineage_id"],
                    qualified_address=r["qualified_address"],
                    symbol_name=r["symbol_name"],
                    symbol_kind=r["symbol_kind"],
                    file_path=r["file_path"],
                    body_hash=r["body_hash"],
                    blob_sha256=r["blob_sha256"],
                    signature_text=r.get("signature", "") or r["symbol_name"],
                    snippet=(r.get("docstring", "") + "\n" + r.get("snippet", ""))[:512],
                )
            )
    h_anchor = [
        AnchorSymbolState(i.lineage_id, i.qualified_address, i.body_hash, i.signature_text)
        for i in httpx_by_sha[httpx_anchor_sha]
    ]
    h_e0, _ = _build_mem_timed(httpx_by_sha[httpx_anchor_sha], h_anchor, None, "httpx_a")
    h_in_map = {i.symbol_version_id: i for i in httpx_by_sha[httpx_anchor_sha]}
    h_reuse = {
        (h_in_map[e.symbol_version_id].body_hash, e.qualified_address, h_in_map[e.symbol_version_id].symbol_name): e
        for e in h_e0 if e.symbol_version_id in h_in_map
    }
    h_bench = _benchmark_matched(httpx_by_sha[httpx_target_sha], h_anchor, h_reuse, "httpx_t", repeats=5)
    h_et, h_stats = _build_mem_timed(httpx_by_sha[httpx_target_sha], h_anchor, h_reuse, "httpx_t")
    sample_real_hit: dict[str, Any] | None = None
    if h_et:
        sample_addr = h_et[0].qualified_address
        q_real = h_et[0].qualified_address.split("::")[-1].replace("_", " ")
        hr, ht = search_dynamic_entries(h_et, q_real, top_k=5)
        sample_real_hit = {
            "query": q_real,
            "target_delta_symbol": sample_addr,
            "top1_sv_id": hr[0].symbol_version_id_or_address if hr else None,
            "doc_count": ht["doc_count"],
            "elapsed_ms": ht["elapsed_ms"],
        }
    b6_sha = _sha256_file(B6_CKPT_FILE)

    report = {
        "experiment_id": "phase06_dynamic_memory_and_cost_v1",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "fixture_checkpoint_key": ckpt_meta["checkpoint_key"],
        "fixture_checkpoint_sha_before": sha_before,
        "fixture_checkpoint_sha_after": sha_after,
        "fixture_weights_unchanged": sha_before == sha_after,
        "b6_seed42_sha256": b6_sha,
        "fixture_timeline": fixture_timeline,
        "fixture_query_evals": query_evals,
        "real_repo_transition": {
            "repository_slug": "encode/httpx",
            "anchor_commit_sha": httpx_anchor_sha,
            "target_commit_sha": httpx_target_sha,
            "anchor_symbols": len(h_anchor),
            "target_symbols": len(httpx_by_sha[httpx_target_sha]),
            "counts_by_reason": h_stats["counts_by_reason"],
            "tombstone_count": h_stats["tombstone_count"],
            "cost_comparison": h_bench,
            "sample_dynamic_query": sample_real_hit,
        },
    }
    out_file = OUT_DIR / "phase06_experiment_report.json"
    out_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"[p06] COMPLETE -> {out_file}")
    print(
        f"[p06-httpx] elig={h_bench['eligible_count']} dyn={h_bench['member_count']} "
        f"tomb={h_bench['tombstone_count']} eq={h_bench['equivalence_verified']} "
        f"inc_med={h_bench['incremental']['median_ms']}ms reb_med={h_bench['full_dynamic_rebuild']['median_ms']}ms"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
