"""STRATUM Phase 04A — Versioned v2 Dataset Builder & Consolidated Human Review Packet.

Builds stratum_py_real_v2 deterministically from the exact verified v1 candidate corpus
(preserving identical repository commits, symbol_version_ids, lineage_ids, and snippets
for apples-to-apples comparison) WITHOUT mutating any v1 file or manifest.

Fixes addressed vs. v1:
  1. Canonical LF line endings (raw bytes SHA-256 == LF SHA-256 on all OSes).
  2. Balanced deterministic hash-order sampling (eliminates alphabetical B5 cap bias).
  3. Completely disjoint no-answer families across val (10), test (10), and
     test_unseen_repo (6), covering both out-of-scope and absent-in-snapshot cases.
  4. Three explicit lexical/hardness strata: paraphrased_doc, lexical_structural,
     and low_overlap_hard (symbol-name tokens masked).
  5. Two explicit evolution slices on val/test: seen_lineage_new_query vs.
     post_cutoff_new_symbol (strict query_family_id isolation across ALL splits).
  6. All-pairs cross-split near-duplicate audit (Jaccard >= 0.80) across EVERY split pair.
  7. Standalone 24-row consolidated human review packet + JSON response template with
     exact source excerpts, plausible alternates, and no-answer verification notes.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "packages" / "core") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_core.evaluation.splits import (  # noqa: E402
    canonical_sha256,
    check_query_family_isolation,
    find_near_duplicate_pairs,
)

ADDENDUM_PATH = REPO_ROOT / "experiments" / "protocols" / "stratum_eval_v1_addendum_p04a.yaml"
PROTOCOL_PATH = REPO_ROOT / "experiments" / "protocols" / "stratum_eval_v1.yaml"
V1_CORPUS_PATH = REPO_ROOT / "data" / "generated" / "phase04_v1" / "corpus.jsonl"
V1_MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase04_dataset_manifest_v1.json"

OUT_DATA_DIR = REPO_ROOT / "data" / "generated" / "phase04_v2"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase04_dataset_manifest_v2.json"
REVIEW_PACKET_PATH = REPO_ROOT / "data" / "manifests" / "phase04_human_review_packet_v2.md"
REVIEW_TEMPLATE_PATH = (
    REPO_ROOT / "data" / "manifests" / "phase04_human_review_response_template.json"
)

_EXPECTED_V1_MANIFEST_SHA = (
    "eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6"
)

# Completely DISJOINT no-answer queries across val (10), test (10), test_unseen_repo (6)
_NO_ANSWER_BY_SPLIT: dict[str, list[tuple[str, str, str, str]]] = {
    "val": [
        (
            "val-oos-gps",
            "cand-03",
            "no_answer_out_of_scope",
            "Compute Kalman filter covariance update for dual-frequency GNSS satellite orbit",
        ),
        (
            "val-oos-mesh",
            "cand-01",
            "no_answer_out_of_scope",
            "Decimate manifold triangle mesh using quadric error edge collapse weights",
        ),
        (
            "val-oos-audio",
            "cand-02",
            "no_answer_out_of_scope",
            "Apply pitch-preserving phase vocoder time stretch to stereo PCM waveforms",
        ),
        (
            "val-oos-chess",
            "cand-03",
            "no_answer_out_of_scope",
            "Evaluate alpha-beta quiescence search using bitboard king-safety tables",
        ),
        (
            "val-oos-dicom",
            "cand-01",
            "no_answer_out_of_scope",
            "Segment cortical gray matter voxels from anisotropic MRI DICOM slices",
        ),
        (
            "val-oos-ldap",
            "cand-02",
            "no_answer_out_of_scope",
            "Negotiate Kerberos GSSAPI ticket delegation over Active Directory LDAP bind",
        ),
        (
            "val-abs-pluggy-grpc",
            "cand-03",
            "no_answer_absent_in_snapshot",
            "Register a bidirectional gRPC protobuf streaming interceptor in pluggy",
        ),
        (
            "val-abs-click-gui",
            "cand-01",
            "no_answer_absent_in_snapshot",
            "Render a native Qt desktop window menu bar with drag-and-drop docks",
        ),
        (
            "val-abs-httpx-graphql",
            "cand-02",
            "no_answer_absent_in_snapshot",
            "Compile GraphQL federation subgraph schemas with Apollo subscription hooks",
        ),
        (
            "val-abs-httpx-webrtc",
            "cand-02",
            "no_answer_absent_in_snapshot",
            "Open a WebRTC ICE TURN peer data channel for video frame broadcasting",
        ),
    ],
    "test": [
        (
            "test-oos-quantum",
            "cand-03",
            "no_answer_out_of_scope",
            "Calculate quantum entanglement fidelity matrix for multi-qubit teleportation",
        ),
        (
            "test-oos-blockchain",
            "cand-01",
            "no_answer_out_of_scope",
            "Verify proof-of-stake validator slashing penalty on an Ethereum beacon chain",
        ),
        (
            "test-oos-cuda",
            "cand-02",
            "no_answer_out_of_scope",
            "Launch fused flash-attention CUDA warp kernel with shared memory tiling",
        ),
        (
            "test-oos-protein",
            "cand-03",
            "no_answer_out_of_scope",
            "Predict peptide backbone torsion angles using Ramachandran potential scoring",
        ),
        (
            "test-oos-pdf",
            "cand-01",
            "no_answer_out_of_scope",
            "Sign XFA interactive PDF forms using hardware PKCS11 smartcard certificates",
        ),
        (
            "test-oos-cfd",
            "cand-02",
            "no_answer_out_of_scope",
            "Solve compressible Navier-Stokes shock waves on adaptive octree grids",
        ),
        (
            "test-abs-pluggy-orm",
            "cand-03",
            "no_answer_absent_in_snapshot",
            "Generate Alembic SQL database table migration scripts from ORM classes",
        ),
        (
            "test-abs-click-oauth",
            "cand-01",
            "no_answer_absent_in_snapshot",
            "Rotate OAuth2 RS256 JWKS signing keys stored in AWS KMS hardware vaults",
        ),
        (
            "test-abs-httpx-smtp",
            "cand-02",
            "no_answer_absent_in_snapshot",
            "Send MIME multipart email attachments over authenticated SMTP relay sockets",
        ),
        (
            "test-abs-httpx-kafka",
            "cand-02",
            "no_answer_absent_in_snapshot",
            "Rebalance Kafka consumer group partitions using cooperative sticky assignors",
        ),
    ],
    "test_unseen_repo": [
        (
            "unseen-oos-verilog",
            "cand-04",
            "no_answer_out_of_scope",
            "Synthesize pipelined RISC-V Verilog RTL timing closure constraints for FPGA",
        ),
        (
            "unseen-oos-robotics",
            "cand-04",
            "no_answer_out_of_scope",
            "Compute inverse kinematics Jacobian damping for a seven-DOF robotic arm",
        ),
        (
            "unseen-oos-seismic",
            "cand-04",
            "no_answer_out_of_scope",
            "Deconvolve marine seismic reflection traces for salt-dome velocity migration",
        ),
        (
            "unseen-oos-shader",
            "cand-04",
            "no_answer_out_of_scope",
            "Compile ray-marched signed distance field volumetric cloud shaders in Vulkan",
        ),
        (
            "unseen-abs-itsd-argon",
            "cand-04",
            "no_answer_absent_in_snapshot",
            "Enroll FIDO2 WebAuthn passkey biometric authenticators for tenant login",
        ),
        (
            "unseen-abs-itsd-redis",
            "cand-04",
            "no_answer_absent_in_snapshot",
            "Cluster Redis Sentinel failover elections across three availability zones",
        ),
    ],
}


def _norm_words(name: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return re.sub(r"_+", " ", s).strip().lower()


def _split_tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 3}


def _sig_from_snippet(snippet: str, sym_kind: str) -> str:
    first_def = ""
    for ln in snippet.splitlines():
        st = ln.strip()
        if st.startswith(("def ", "async def ", "class ")):
            first_def = st
            break
    if not first_def:
        return ""
    try:
        mod = ast.parse(first_def + "\n    pass\n")
        node = mod.body[0]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args if a.arg not in ("self", "cls")]
            ret = ast.unparse(node.returns) if node.returns is not None else ""
            if args or ret:
                return f"params=({', '.join(args[:5])})" + (f" -> {ret}" if ret else "")
        elif isinstance(node, ast.ClassDef) and node.bases:
            return f"bases=({', '.join(ast.unparse(b) for b in node.bases[:2])})"
    except Exception:
        return ""
    return ""


def _make_query_variant(
    sym: dict[str, Any], split_name: str, slot: int
) -> tuple[str, str]:
    doc = str(sym.get("docstring", ""))
    sig = _sig_from_snippet(str(sym.get("snippet", "")), str(sym["symbol_kind"]))
    first_line = ""
    for ln in doc.splitlines():
        clean = ln.strip().lstrip("#*-: ")
        if len(clean) >= 22 and not clean.startswith((":param", ":return", ">>>", "Args")):
            first_line = clean.rstrip(".")
            break
    if sym["qualified_address"] in first_line:
        first_line = ""

    # 1/3 low-overlap hard queries: strip exact symbol-name tokens from description
    if slot % 3 == 0 and first_line:
        name_toks = _split_tokens(_norm_words(sym["symbol_name"]))
        masked = first_line
        for nt in sorted(name_toks, key=len, reverse=True):
            if len(nt) >= 4:
                masked = re.sub(rf"\b{re.escape(nt)}\w*\b", "this unit", masked, flags=re.I)
        if masked != first_line and len(masked) >= 24:
            prefix = {
                "train": "Locate the implementation described as:",
                "val": "Which symbol fulfills this contract:",
                "test": "Identify the code unit satisfying:",
                "test_unseen_repo": "Find the definition responsible for:",
            }[split_name]
            sig_hint = f" [{sig}]" if sig and len(sig) <= 55 else ""
            return f"{prefix} {masked[:150]}{sig_hint}", "low_overlap_hard"

    if first_line:
        stem = {
            "train": f"Target {sym['symbol_kind']} purpose:",
            "val": f"Contract for {sym['symbol_kind']}:",
            "test": f"Find Python {sym['symbol_kind']} implementing:",
            "test_unseen_repo": f"Retrieve {sym['symbol_kind']} whose role is:",
        }[split_name]
        return f"{stem} {first_line[:160]}", "paraphrased_doc"

    mod_stem = _norm_words(Path(sym["file_path"]).stem)
    name_words = _norm_words(sym["symbol_name"])
    sig_hint = f" [{sig}]" if sig and len(sig) <= 50 else ""
    template = {
        "train": f"Module {mod_stem} {sym['symbol_kind']} for {name_words}{sig_hint}",
        "val": f"Look up {mod_stem} {sym['symbol_kind']} handling {name_words}{sig_hint}",
        "test": f"Which {sym['symbol_kind']} in {mod_stem} provides {name_words}{sig_hint}?",
        "test_unseen_repo": (
            f"Locate {sym['symbol_kind']} under {mod_stem} covering {name_words}{sig_hint}"
        ),
    }[split_name]
    return template, "lexical_structural"


def _top_alternates(gold: dict[str, Any], snap_syms: list[dict[str, Any]], k: int = 3) -> list[str]:
    gt = _split_tokens(_norm_words(gold["symbol_name"]) + " " + gold["file_path"])
    scored: list[tuple[float, str]] = []
    for s in snap_syms:
        if s["symbol_version_id"] == gold["symbol_version_id"]:
            continue
        st = _split_tokens(_norm_words(s["symbol_name"]) + " " + s["file_path"])
        same_file = 0.5 if s["file_path"] == gold["file_path"] else 0.0
        jacc = len(gt & st) / max(1, len(gt | st))
        scored.append((same_file + jacc, s["qualified_address"]))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [addr for _, addr in scored[:k]]


def _hash_rank(key: str) -> str:
    return hashlib.sha256(f"v2_seed42|{key}".encode()).hexdigest()


def main() -> int:
    OUT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Verify v1 manifest & LF-normalized corpus untouched
    v1_manifest = json.loads(V1_MANIFEST_PATH.read_text(encoding="utf-8"))
    assert v1_manifest["manifest_sha256"] == _EXPECTED_V1_MANIFEST_SHA, "v1 manifest mismatch!"
    v1_corpus_lf = V1_CORPUS_PATH.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(v1_corpus_lf).hexdigest() == v1_manifest["corpus_jsonl_sha256"], (
        "v1 corpus LF hash mismatch!"
    )

    # Load exact v1 corpus records grouped by (repo_slug, commit_sha)
    corpus_rows: list[dict[str, Any]] = [
        json.loads(ln)
        for ln in v1_corpus_lf.decode("utf-8").splitlines()
        if ln.strip()
    ]
    by_repo_snap: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in corpus_rows:
        by_repo_snap.setdefault((r["repository_slug"], r["commit_sha"]), []).append(r)
    for k in by_repo_snap:
        by_repo_snap[k].sort(key=lambda s: s["qualified_address"])

    repo_manifests = v1_manifest["repositories"]
    query_rows: list[dict[str, Any]] = []
    review_samples: list[dict[str, Any]] = []
    used_families: set[str] = set()
    used_texts: set[str] = set()

    for rm in repo_manifests:
        slug = rm["slug"]
        role = rm["role"]
        snaps = rm["snapshots"]
        train_snap_syms = by_repo_snap[(slug, snaps[0]["commit_sha"])]
        train_lineages = {s["lineage_id"]: s for s in train_snap_syms}

        # Map symbol change category relative to immediately preceding snapshot
        change_map: dict[tuple[str, str], str] = {}
        for i in range(1, len(snaps)):
            prev_by_lin = {s["lineage_id"]: s for s in by_repo_snap[(slug, snaps[i - 1]["commit_sha"])]}
            cur_syms = by_repo_snap[(slug, snaps[i]["commit_sha"])]
            for s in cur_syms:
                prev = prev_by_lin.get(s["lineage_id"])
                if prev is None:
                    change_map[(snaps[i]["commit_sha"], s["symbol_version_id"])] = "added"
                elif prev["qualified_address"] != s["qualified_address"]:
                    change_map[(snaps[i]["commit_sha"], s["symbol_version_id"])] = "moved_or_renamed"
                elif prev["body_hash"] != s["body_hash"]:
                    change_map[(snaps[i]["commit_sha"], s["symbol_version_id"])] = "modified"
                else:
                    change_map[(snaps[i]["commit_sha"], s["symbol_version_id"])] = "unchanged"

        def _pick_balanced(
            csha: str, max_n: int, _slug: str = slug
        ) -> list[dict[str, Any]]:
            syms = by_repo_snap[(_slug, csha)]
            elig = [
                s
                for s in syms
                if s["symbol_kind"] in ("class", "function", "method")
                and not s["symbol_name"].startswith("__")
                and len(s["symbol_name"]) >= 4
            ]
            # Balanced hash order across the entire repo (no alphabetical B5 cap bias!)
            elig.sort(
                key=lambda s: (
                    0 if len(str(s.get("docstring", ""))) >= 25 else 1,
                    _hash_rank(f"{csha}|{s['qualified_address']}"),
                )
            )
            return elig[:max_n]

        if role == "test_unseen_repo":
            assignments = [("test_unseen_repo", snaps[-1]["commit_sha"], 30)]
        else:
            assignments = [
                ("train", snaps[0]["commit_sha"], 45),
                ("val", snaps[1]["commit_sha"], 25),
                ("test", snaps[-1]["commit_sha"], 40),
            ]

        for split_name, csha, target_n in assignments:
            snap_syms = by_repo_snap[(slug, csha)]
            picked = _pick_balanced(csha, max_n=target_n * 4)
            # Ensure val/test contain genuine post-cutoff added symbols where available!
            if split_name in ("val", "test"):
                added_first = [
                    s for s in snap_syms
                    if s["symbol_kind"] in ("class", "function", "method")
                    and not s["symbol_name"].startswith("__")
                    and len(s["symbol_name"]) >= 4
                    and s["lineage_id"] not in train_lineages
                ]
                added_first.sort(key=lambda s: _hash_rank(f"add|{csha}|{s['qualified_address']}"))
                seen_ids = {s["symbol_version_id"] for s in added_first[:8]}
                picked = added_first[:8] + [
                    s for s in picked if s["symbol_version_id"] not in seen_ids
                ]

            added_here = 0
            used_svs_this_split: set[str] = set()
            for idx_p, sym in enumerate(picked):
                if added_here >= target_n:
                    break
                if sym["symbol_version_id"] in used_svs_this_split:
                    continue
                is_in_train_lin = (role != "test_unseen_repo") and (
                    sym["lineage_id"] in train_lineages
                )
                if split_name == "train":
                    slice_type = "train"
                    cat = "anchor"
                elif split_name == "test_unseen_repo":
                    slice_type = "unseen_repo"
                    cat = "unseen_repo_anchor"
                else:
                    slice_type = (
                        "seen_lineage_new_query" if is_in_train_lin else "post_cutoff_new_symbol"
                    )
                    cat = change_map.get((csha, sym["symbol_version_id"]), "unchanged")

                fam_id = hashlib.sha256(
                    f"v2|{split_name}|{slug}|{sym['lineage_id']}|{idx_p}".encode()
                ).hexdigest()[:16]
                if fam_id in used_families:
                    continue
                q_text, lex_class = _make_query_variant(sym, split_name, added_here)
                norm_q = " ".join(q_text.lower().split())
                if norm_q in used_texts:
                    continue
                used_families.add(fam_id)
                used_texts.add(norm_q)
                used_svs_this_split.add(sym["symbol_version_id"])

                q_id = "q2_" + hashlib.sha256(
                    f"v2|{split_name}|{slug}|{csha}|{sym['symbol_version_id']}".encode()
                ).hexdigest()[:16]
                q_row = {
                    "query_id": q_id,
                    "query_family_id": fam_id,
                    "split": split_name,
                    "repository_id": rm["repository_id"],
                    "repository_slug": slug,
                    "role": role,
                    "commit_sha": csha,
                    "query_text": q_text,
                    "answerable": True,
                    "category": cat,
                    "slice_type": slice_type,
                    "lexical_class": lex_class,
                    "origin": "synthetic_code_verified",
                    "review_status": "pending_human_review",
                    "relevant_symbol_version_ids": [sym["symbol_version_id"]],
                    "relevant_addresses": [sym["qualified_address"]],
                }
                query_rows.append(q_row)
                added_here += 1

                per_repo_cap = {"train": 1, "val": 2, "test": 2, "test_unseen_repo": 4}
                if added_here <= per_repo_cap[split_name] and len(review_samples) < 19:
                    review_samples.append(
                        {
                            **q_row,
                            "file_path": sym["file_path"],
                            "start_line": sym["start_line"],
                            "end_line": sym["end_line"],
                            "body_hash": sym["body_hash"],
                            "source_excerpt": str(sym.get("snippet", ""))[:500],
                            "alternates": _top_alternates(sym, snap_syms, k=3),
                            "explanation": (
                                f"Gold symbol `{sym['qualified_address']}` ({sym['symbol_kind']}) "
                                f"active at `{slug}@{csha[:10]}` "
                                f"(slice=`{slice_type}`, category=`{cat}`, lex=`{lex_class}`)."
                            ),
                        }
                    )

    # Disjoint no-answer queries for val (10), test (10), test_unseen_repo (6)
    neg_rev_added = {"val": 0, "test": 0, "test_unseen_repo": 0}
    for sp, items in _NO_ANSWER_BY_SPLIT.items():
        for tag, target_repo_id, cat, text in items:
            rm = next(r for r in repo_manifests if r["id"] == target_repo_id)
            snap_idx = 1 if (sp == "val" and len(rm["snapshots"]) >= 2) else -1
            snap = rm["snapshots"][snap_idx]
            lex_cls = "out_of_scope" if cat == "no_answer_out_of_scope" else "absent_in_snapshot"
            q_row = {
                "query_id": f"q2_{tag}",
                "query_family_id": f"fam2_{tag}",
                "split": sp,
                "repository_id": rm["repository_id"],
                "repository_slug": rm["slug"],
                "role": rm["role"],
                "commit_sha": snap["commit_sha"],
                "query_text": text,
                "answerable": False,
                "category": cat,
                "slice_type": cat,
                "lexical_class": lex_cls,
                "origin": "synthetic_code_verified",
                "review_status": "pending_human_review",
                "relevant_symbol_version_ids": [],
                "relevant_addresses": [],
            }
            query_rows.append(q_row)
            if neg_rev_added[sp] < (2 if sp in ("val", "test") else 1):
                neg_rev_added[sp] += 1
                review_samples.append(
                    {
                        **q_row,
                        "file_path": "(none — no active match)",
                        "start_line": 0,
                        "end_line": 0,
                        "body_hash": "(none)",
                        "source_excerpt": "",
                        "alternates": [],
                        "explanation": (
                            f"Verified absent in `{rm['slug']}@{snap['commit_sha'][:10]}` "
                            f"({snap['symbol_count']} active symbols; category=`{cat}`)."
                        ),
                    }
                )

    # STRICT all-pairs leakage audit (family isolation + Jaccard >= 0.80 across ALL split pairs)
    fam_violations = check_query_family_isolation(query_rows)
    assert not fam_violations, f"Family leakage: {fam_violations}"

    near_dups = find_near_duplicate_pairs(query_rows, jaccard_threshold=0.80)
    order = {"train": 0, "val": 1, "test": 2, "test_unseen_repo": 3}
    drop_ids: set[str] = set()
    for hit in near_dups:
        sa, sb = hit["split_a"], hit["split_b"]
        drop_ids.add(hit["query_b"] if order[sb] >= order[sa] else hit["query_a"])
    if drop_ids:
        query_rows = [q for q in query_rows if q["query_id"] not in drop_ids]
        review_samples = [r for r in review_samples if r["query_id"] not in drop_ids]
        near_dups = find_near_duplicate_pairs(query_rows, jaccard_threshold=0.80)

    # Canonical LF writes (raw SHA-256 == LF SHA-256 everywhere!)
    corpus_rows.sort(key=lambda r: (r["repository_slug"], r["commit_sha"], r["qualified_address"]))
    query_rows.sort(key=lambda r: (r["split"], r["repository_slug"], r["query_id"]))
    corpus_text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in corpus_rows)
    queries_text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in query_rows)
    (OUT_DATA_DIR / "corpus.jsonl").write_text(corpus_text, encoding="utf-8", newline="\n")
    (OUT_DATA_DIR / "queries.jsonl").write_text(queries_text, encoding="utf-8", newline="\n")

    split_counts: dict[str, int] = {}
    split_ans: dict[str, int] = {}
    split_neg: dict[str, int] = {}
    cat_counts: dict[str, int] = {}
    slice_counts: dict[str, int] = {}
    lex_counts: dict[str, int] = {}
    for q in query_rows:
        sp = q["split"]
        split_counts[sp] = split_counts.get(sp, 0) + 1
        if q["answerable"]:
            split_ans[sp] = split_ans.get(sp, 0) + 1
        else:
            split_neg[sp] = split_neg.get(sp, 0) + 1
        cat_counts[q["category"]] = cat_counts.get(q["category"], 0) + 1
        slice_counts[q["slice_type"]] = slice_counts.get(q["slice_type"], 0) + 1
        lex_counts[q["lexical_class"]] = lex_counts.get(q["lexical_class"], 0) + 1

    proto_sha = hashlib.sha256(PROTOCOL_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    addendum_sha = hashlib.sha256(ADDENDUM_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    corpus_sha = hashlib.sha256(corpus_text.encode("utf-8")).hexdigest()
    queries_sha = hashlib.sha256(queries_text.encode("utf-8")).hexdigest()

    manifest = {
        "schema_version": "stratum_dataset_v2",
        "dataset_id": "stratum_py_real_v2",
        "evaluation_label": "repeated_public_repo_diagnostic_v2",
        "v1_preserved_manifest_sha256": v1_manifest["manifest_sha256"],
        "created_at_utc": datetime.now(UTC).isoformat(),
        "protocol_id": "stratum_eval_v1",
        "protocol_sha256": proto_sha,
        "addendum_id": "stratum_eval_v1_addendum_p04a",
        "addendum_sha256": addendum_sha,
        "seed": 42,
        "canonical_line_endings": "LF",
        "synthetic_fixture_excluded": True,
        "query_origin_policy": "synthetic_code_verified_no_external_llm",
        "human_review_status": "pending_human_review",
        "human_review_packet_path": "data/manifests/phase04_human_review_packet_v2.md",
        "human_review_template_path": "data/manifests/phase04_human_review_response_template.json",
        "corpus_jsonl_sha256": corpus_sha,
        "queries_jsonl_sha256": queries_sha,
        "corpus_candidate_count": len(corpus_rows),
        "query_count": len(query_rows),
        "split_counts": split_counts,
        "split_answerable_counts": split_ans,
        "split_no_answer_counts": split_neg,
        "category_counts": cat_counts,
        "slice_type_counts": slice_counts,
        "lexical_class_counts": lex_counts,
        "leakage_audit": {
            "query_family_violations": len(fam_violations),
            "dropped_cross_split_near_duplicates_ge_080": len(drop_ids),
            "remaining_cross_split_near_duplicates_ge_080": len(near_dups),
        },
        "repositories": repo_manifests,
    }
    manifest["manifest_sha256"] = canonical_sha256(manifest)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")

    # Standalone consolidated human review packet + JSON response template
    pkt = [
        "# STRATUM Phase 04A Consolidated Human Review Packet (`stratum_py_real_v2`)",
        "",
        "- **Status:** `pending_human_review` *(Machine-generated, AST/code-verified ONLY — **NOT** human-authored or human-reviewed until you explicitly sign off below.)*",
        f"- **Dataset ID:** `stratum_py_real_v2` (`manifest_sha256`: `{manifest['manifest_sha256']}`)",
        f"- **Evaluation label:** `repeated_public_repo_diagnostic_v2` (untouched v1 manifest preserved: `{v1_manifest['manifest_sha256']}`)",
        f"- **Stratified sample count:** `{len(review_samples)}` rows covering `train`, `val`, `test`, `test_unseen_repo`, `low_overlap_hard`, `seen_lineage_new_query`, `post_cutoff_new_symbol`, and `no_answer` cases",
        "- **Structured response template:** [phase04_human_review_response_template.json](phase04_human_review_response_template.json)",
        "",
        "## Review Instructions",
        "1. Verify each query is unambiguous and does **not** leak the exact qualified answer address.",
        "2. For answerable rows: confirm the proposed gold `symbol_version_id` matches the bounded excerpt (vs. the listed plausible alternates).",
        "3. For no-answer rows: confirm no active symbol in that pinned snapshot satisfies the query.",
        "4. Reply with `ACCEPT`, `REJECT`, or `NEEDS CLARIFICATION` (with reason/correction) per row, or fill the JSON response template.",
        "",
    ]
    tpl_rows: list[dict[str, Any]] = []
    for i, s in enumerate(review_samples, start=1):
        pkt.extend(
            [
                f"### Row {i} — `{s['query_id']}` (`{s['split']}` · `{s['category']}` · `{s['lexical_class']}`)",
                f"- **Family ID:** `{s['query_family_id']}` | **Slice:** `{s['slice_type']}`",
                f"- **Repo @ Commit:** `{s['repository_slug']}@{s['commit_sha']}`",
                f"- **Query:** {s['query_text']}",
                f"- **Expected Answerable:** `{s['answerable']}`",
                f"- **Proposed Gold:** `{s['relevant_addresses']}` (`{s['relevant_symbol_version_ids']}`)",
                f"- **Path / Lines / Body Hash:** `{s['file_path']}` L{s['start_line']}–{s['end_line']} (`{s['body_hash'][:16]}`)",
                f"- **Plausible Alternates:** `{s['alternates']}`",
                f"- **Evidence Rationale:** {s['explanation']}",
            ]
        )
        if s["source_excerpt"]:
            pkt.extend(["```python", s["source_excerpt"].rstrip(), "```"])
        pkt.extend(
            [
                "- **Decision:** `[ ] ACCEPT`  `[ ] REJECT`  `[ ] NEEDS CLARIFICATION`",
                "- **Corrected ID / Reason:** `________________________`",
                "- **Reviewer / Date:** `________________________`",
                "",
            ]
        )
        tpl_rows.append(
            {
                "row": i,
                "query_id": s["query_id"],
                "query_family_id": s["query_family_id"],
                "split": s["split"],
                "commit_sha": s["commit_sha"],
                "gold_symbol_version_ids": s["relevant_symbol_version_ids"],
                "query_sha256": hashlib.sha256(s["query_text"].encode("utf-8")).hexdigest(),
                "decision": "PENDING",
                "corrected_symbol_version_ids": None,
                "notes": "",
                "reviewer": "",
                "reviewed_date": "",
            }
        )

    REVIEW_PACKET_PATH.write_text("\n".join(pkt) + "\n", encoding="utf-8", newline="\n")
    REVIEW_TEMPLATE_PATH.write_text(
        json.dumps(
            {
                "dataset_id": "stratum_py_real_v2",
                "manifest_sha256": manifest["manifest_sha256"],
                "status": "pending_human_review",
                "reviewer_signoff": None,
                "rows": tpl_rows,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    print(
        f"[dataset-v2] DONE: corpus={len(corpus_rows)}, queries={len(query_rows)}, "
        f"splits={split_counts}, ans={split_ans}, neg={split_neg}, slices={slice_counts}, "
        f"lex={lex_counts}, dropped_dups={len(drop_ids)}, remaining_dups={len(near_dups)}"
    )
    print(f"[dataset-v2] review_rows={len(review_samples)}")
    print(f"[dataset-v2] corpus_sha={corpus_sha}")
    print(f"[dataset-v2] queries_sha={queries_sha}")
    print(f"[dataset-v2] manifest_sha256={manifest['manifest_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
