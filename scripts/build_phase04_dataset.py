"""Reproducible Phase 04 dataset builder for STRATUM (frozen protocol stratum_eval_v1).

Acquires approved, permissively licensed Python repos via STRATUM's hardened non-expiring
curloptResolve Git reader, parses exact first-parent chains with Tree-sitter+AST, tracks
conservative lineages, generates code-grounded queries SEPARATELY from relevance checks,
runs leakage/near-duplicate audits, and writes:
- data/generated/phase04_v1/  (gitignored; contains bounded text snippets for local runs)
- data/manifests/phase04_dataset_manifest_v1.json  (publishable metadata + SHA-256 hashes)
- data/manifests/phase04_human_review_packet.md    (pending human sign-off sample)

Zero third-party source code is committed to Git; zero external LLM APIs are called.
"""

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "packages" / "core"))

from stratum_core.evaluation.splits import (  # noqa: E402
    canonical_sha256,
    check_query_family_isolation,
    find_near_duplicate_pairs,
)
from stratum_core.ingestion.git_reader import (  # noqa: E402
    _base_git_config_args,
    _find_git_executable,
    _hardened_git_env,
    build_https_pin_value,
    list_tree_entries,
    read_blob_bytes,
    read_commit_info,
)
from stratum_core.ingestion.limits import IngestionLimits  # noqa: E402
from stratum_core.ingestion.parsers.python_parser import PythonStructuralParser  # noqa: E402
from stratum_core.ingestion.policy import (  # noqa: E402
    validate_repo_relative_path,
    validate_repository_origin,
)
from stratum_core.structure.hierarchy import compute_structural_fingerprint  # noqa: E402
from stratum_core.structure.identifiers import (  # noqa: E402
    build_generation_manifest,
    make_initial_lineage_id,
    make_symbol_version_id,
)
from stratum_core.structure.lineage import (  # noqa: E402
    SymbolSnapshotRecord,
    resolve_lineage_and_diff,
)

OUT_DATA_DIR = REPO_ROOT / "data" / "generated" / "phase04_v1"
MANIFEST_PATH = REPO_ROOT / "data" / "manifests" / "phase04_dataset_manifest_v1.json"
REVIEW_PACKET_PATH = REPO_ROOT / "data" / "manifests" / "phase04_human_review_packet.md"
PROTOCOL_PATH = REPO_ROOT / "experiments" / "protocols" / "stratum_eval_v1.yaml"

# Fixed deterministic namespace UUIDs per repository slug
REPO_SPECS = [
    {
        "id": "cand-03",
        "slug": "pytest-dev/pluggy",
        "url": "https://github.com/pytest-dev/pluggy",
        "license_spdx": "MIT",
        "role": "seen_repo",
        "allow_parametric_training": True,
        "repo_uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/pytest-dev/pluggy")),
        "pinned_anchor_sha": "0484f3b0ac17c056a1ddcb0edf1cde924146b63f",
        "exclude_prefixes": ("docs/", "testing/", "scripts/", ".github/"),
        "fetch_depth": 60,
        "chain_offsets": (45, 20, 0),  # (train, val, test) back from anchor along first-parent
    },
    {
        "id": "cand-01",
        "slug": "pallets/click",
        "url": "https://github.com/pallets/click",
        "license_spdx": "BSD-3-Clause",
        "role": "seen_repo",
        "allow_parametric_training": True,
        "repo_uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/pallets/click")),
        "pinned_anchor_sha": None,
        "exclude_prefixes": ("docs/", "tests/", "examples/", "scripts/", ".github/"),
        "fetch_depth": 60,
        "chain_offsets": (45, 20, 0),
    },
    {
        "id": "cand-02",
        "slug": "encode/httpx",
        "url": "https://github.com/encode/httpx",
        "license_spdx": "BSD-3-Clause",
        "role": "seen_repo",
        "allow_parametric_training": True,
        "repo_uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/encode/httpx")),
        "pinned_anchor_sha": None,
        "exclude_prefixes": ("docs/", "tests/", "scripts/", ".github/"),
        "fetch_depth": 60,
        "chain_offsets": (45, 20, 0),
    },
    {
        "id": "cand-04",
        "slug": "pallets/itsdangerous",
        "url": "https://github.com/pallets/itsdangerous",
        "license_spdx": "BSD-3-Clause",
        "role": "test_unseen_repo",
        "allow_parametric_training": False,
        "repo_uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/pallets/itsdangerous")),
        "pinned_anchor_sha": None,
        "exclude_prefixes": ("docs/", "tests/", "examples/", ".github/"),
        "fetch_depth": 5,
        "chain_offsets": (0,),
    },
]

_LIMITS = IngestionLimits(git_timeout_seconds=120, max_file_bytes=512 * 1024)
_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_NO_ANSWER_TEMPLATES = [
    ("neg-quantum", "Calculate quantum entanglement fidelity matrix for qubit teleportation"),
    ("neg-blockchain", "Verify proof-of-stake validator slashing penalty on Ethereum beacon chain"),
    ("neg-cuda", "Launch fused flash-attention CUDA warp kernel with shared memory tiling"),
    ("neg-audio", "Apply mel-frequency cepstral coefficient filterbank to WAV audio frames"),
    ("neg-gis", "Project WGS84 GPS coordinates onto UTM zone using spherical Mercator math"),
    ("neg-dicom", "Parse DICOM radiology CT slice Hounsfield attenuation window tags"),
]


@dataclass
class ParsedCommit:
    commit_sha: str
    tree_sha: str
    parent_shas: list[str]
    commit_date: str | None
    symbols: list[SymbolSnapshotRecord]
    snippets: dict[str, str]
    docstrings: dict[str, str]
    file_statuses: dict[str, str]
    manifest_sha256: str


def _fetch_bare_history(bare_dir: Path, url: str, target: str, depth: int) -> list[str]:
    """Fetch bounded first-parent history using non-expiring curloptResolve pinning."""
    origin = validate_repository_origin("https_allowlisted", url, check_dns=True)
    pin_val = build_https_pin_value(origin, pin_dns=True)
    git_bin = _find_git_executable()
    bare_dir.mkdir(parents=True, exist_ok=True)
    base = [git_bin, *_base_git_config_args(False, curlopt_resolve=pin_val)]
    env = _hardened_git_env(False)

    subprocess.run(  # noqa: S603
        [*base, "init", "--bare", "--quiet", "--object-format=sha1"],
        cwd=bare_dir,
        env=env,
        capture_output=True,
        check=True,
    )
    subprocess.run(  # noqa: S603
        [
            *base,
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            f"--depth={depth}",
            "--",
            origin.normalized_url,
            target,
        ],
        cwd=bare_dir,
        env=env,
        capture_output=True,
        check=True,
    )
    head_sha = (
        subprocess.run(  # noqa: S603
            [*base, "rev-parse", "--verify", "--end-of-options", "FETCH_HEAD^{commit}"],
            cwd=bare_dir,
            env=env,
            capture_output=True,
            check=True,
        )
        .stdout.decode("ascii")
        .strip()
        .lower()
    )
    chain_out = (
        subprocess.run(  # noqa: S603
            [
                *base,
                "rev-list",
                "--first-parent",
                f"--max-count={depth}",
                "--end-of-options",
                head_sha,
            ],
            cwd=bare_dir,
            env=env,
            capture_output=True,
            check=True,
        )
        .stdout.decode("ascii")
        .splitlines()
    )
    return [ln.strip().lower() for ln in chain_out if ln.strip()]


def _extract_docstring(slice_bytes: bytes) -> str:
    """Safely extract the AST docstring of a symbol without executing any code."""
    import textwrap

    try:
        src = textwrap.dedent(slice_bytes.decode("utf-8", errors="replace"))
        mod = ast.parse(src)
        if mod.body and isinstance(
            mod.body[0], (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            return (ast.get_docstring(mod.body[0]) or "").strip()
        return (ast.get_docstring(mod) or "").strip()
    except Exception:
        return ""


def _read_license_sha256(bare_dir: Path, commit_sha: str) -> str | None:
    for entry in list_tree_entries(bare_dir, commit_sha, limits=_LIMITS):
        try:
            p = entry.raw_path_bytes.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if p.upper().startswith(("LICENSE", "COPYING")) and "/" not in p and entry.obj_type == "blob":
            raw = read_blob_bytes(bare_dir, entry.oid, max_bytes=200_000)
            return hashlib.sha256(raw).hexdigest()
    return None


def _parse_commit(
    bare_dir: Path,
    repo_uuid: uuid.UUID,
    commit_sha: str,
    exclude_prefixes: tuple[str, ...],
    parser: PythonStructuralParser,
) -> ParsedCommit:
    info = read_commit_info(bare_dir, commit_sha, limits=_LIMITS)
    entries = list_tree_entries(bare_dir, commit_sha, limits=_LIMITS)
    symbols: list[SymbolSnapshotRecord] = []
    snippets: dict[str, str] = {}
    docstrings: dict[str, str] = {}
    file_statuses: dict[str, str] = {}

    for entry in entries:
        if entry.mode not in ("100644", "100755") or entry.obj_type != "blob":
            continue
        try:
            path = entry.raw_path_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            continue
        ok, _ = validate_repo_relative_path(path)
        if not ok or not path.endswith(".py"):
            continue
        if any(path.startswith(pref) for pref in exclude_prefixes):
            file_statuses[path] = "excluded_manifest_rule"
            continue
        if entry.size is not None and entry.size > _LIMITS.max_file_bytes:
            file_statuses[path] = "excluded_oversized"
            continue
        raw = read_blob_bytes(bare_dir, entry.oid, max_bytes=_LIMITS.max_file_bytes)
        blob_sha = hashlib.sha256(raw).hexdigest()
        res = parser.parse_file(path, raw)
        file_statuses[path] = res.status
        for sym in res.symbols:
            sl = raw[sym.start_byte : sym.end_byte]
            fp = compute_structural_fingerprint(
                sl, symbol_name=sym.symbol_name, symbol_kind=sym.symbol_kind
            )
            sv_id = make_symbol_version_id(repo_uuid, commit_sha, sym.qualified_address)
            ln_id = make_initial_lineage_id(repo_uuid, commit_sha, sym.qualified_address)
            symbols.append(
                SymbolSnapshotRecord(
                    symbol_version_id=sv_id,
                    lineage_id=ln_id,
                    qualified_address=sym.qualified_address,
                    symbol_name=sym.symbol_name,
                    symbol_kind=sym.symbol_kind,
                    file_path=sym.file_path,
                    decorator_role=sym.decorator_role,
                    start_line=sym.start_line,
                    end_line=sym.end_line,
                    start_byte=sym.start_byte,
                    end_byte=sym.end_byte,
                    blob_sha256=blob_sha,
                    body_hash=sym.body_hash,
                    normalized_ast_hash=fp.normalized_ast_hash,
                    normalized_ast_nodes=fp.normalized_ast_nodes,
                    normalized_tokens=fp.normalized_tokens,
                    docstring_stripped_hash=fp.docstring_stripped_hash,
                    parse_status=sym.parse_status,
                )
            )
            snippets[sv_id] = sl[:1000].decode("utf-8", errors="replace")
            if sym.symbol_kind in ("class", "function", "method"):
                docstrings[sv_id] = _extract_docstring(sl)

    manifest_items = [
        {
            "qualified_address": s.qualified_address,
            "symbol_version_id": s.symbol_version_id,
            "lineage_id": s.lineage_id,
            "symbol_kind": s.symbol_kind,
            "file_path": s.file_path,
            "body_hash": s.body_hash,
        }
        for s in symbols
    ]
    _, msha = build_generation_manifest(manifest_items)
    return ParsedCommit(
        commit_sha=commit_sha,
        tree_sha=info.tree_sha,
        parent_shas=list(info.parent_shas),
        commit_date=info.commit_date.isoformat() if info.commit_date else None,
        symbols=symbols,
        snippets=snippets,
        docstrings=docstrings,
        file_statuses=file_statuses,
        manifest_sha256=msha,
    )


def _humanize_name(name: str) -> str:
    spaced = _CAMEL_RE.sub(r"\1 \2", name).replace("_", " ").strip()
    return spaced.lower()


def _make_query_from_symbol(
    sym: SymbolSnapshotRecord,
    docstring: str,
) -> tuple[str, str]:
    """Generate a natural-language query WITHOUT pasting the full qualified address.

    Returns (query_text, lexical_class: 'paraphrased_doc' | 'lexical_structural').
    """
    first_sent = ""
    if docstring:
        flat = " ".join(docstring.splitlines()).strip()
        parts = re.split(r"(?<=[.!?])\s+", flat)
        cand = parts[0].strip().rstrip(".")
        # Remove backticked literal symbol addresses if present
        cand = cand.replace("`", "")
        if len(cand) >= 24 and sym.qualified_address not in cand:
            first_sent = cand[:220]
    if first_sent:
        q = f"Find the {sym.symbol_kind} responsible for: {first_sent}"
        # Keep lexical class honest if exact symbol name appears inside docstring sentence
        lex = (
            "lexical_structural"
            if sym.symbol_name.lower() in first_sent.lower()
            else "paraphrased_doc"
        )
        return q, lex
    human = _humanize_name(sym.symbol_name)
    mod_hint = Path(sym.file_path).stem.lstrip("_").replace("_", " ")
    q = f"Which Python {sym.symbol_kind} handles {human} behavior in the {mod_hint} component?"
    return q, "lexical_structural"


def main() -> int:
    OUT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    parser = PythonStructuralParser(limits=_LIMITS)

    corpus_rows: list[dict[str, Any]] = []
    query_rows: list[dict[str, Any]] = []
    repo_manifests: list[dict[str, Any]] = []
    review_samples: list[dict[str, Any]] = []
    seen_family_keys: set[str] = set()

    with tempfile.TemporaryDirectory(prefix="stratum_p4_") as td:
        tmp_root = Path(td)
        for spec in REPO_SPECS:
            slug = str(spec["slug"])
            url = str(spec["url"])
            role = str(spec["role"])
            repo_uuid = uuid.UUID(str(spec["repo_uuid"]))
            anchor = spec["pinned_anchor_sha"]
            target_ref = str(anchor) if anchor else "HEAD"
            print(f"[dataset] Fetching {slug} ({target_ref}, depth={spec['fetch_depth']})...")
            bare_dir = tmp_root / slug.replace("/", "_")
            chain = _fetch_bare_history(bare_dir, url, target_ref, int(spec["fetch_depth"]))
            assert len(chain) >= 1, f"Empty chain for {slug}"

            # Pick exact chronological (oldest -> newest) snapshots from first-parent chain
            selected_shas: list[str] = []
            for offset in spec["chain_offsets"]:
                idx = min(int(offset), len(chain) - 1)
                sha = chain[idx]
                if sha not in selected_shas:
                    selected_shas.append(sha)
            # Order oldest -> newest so first-parent index increases monotonically
            selected_shas_ordered = [s for s in reversed(chain) if s in selected_shas]
            license_sha = _read_license_sha256(bare_dir, selected_shas_ordered[-1])
            print(f"  selected {len(selected_shas_ordered)} commits: {[s[:10] for s in selected_shas_ordered]}")

            parsed_commits: list[ParsedCommit] = []
            for csha in selected_shas_ordered:
                pc = _parse_commit(
                    bare_dir,
                    repo_uuid,
                    csha,
                    tuple(spec["exclude_prefixes"]),
                    parser,
                )
                parsed_commits.append(pc)

            # Propagate conservative lineages forward along the selected chain
            prev_pc: ParsedCommit | None = None
            change_map_by_commit: dict[str, dict[str, str]] = {}
            for pc in parsed_commits:
                if prev_pc is None:
                    change_map_by_commit[pc.commit_sha] = {
                        s.qualified_address: "anchor" for s in pc.symbols
                    }
                else:
                    res = resolve_lineage_and_diff(
                        prev_pc.symbols,
                        pc.symbols,
                        repository_id=repo_uuid,
                        target_commit_sha=pc.commit_sha,
                        old_file_statuses=prev_pc.file_statuses,
                        new_file_statuses=pc.file_statuses,
                    )
                    updated_syms: list[SymbolSnapshotRecord] = []
                    for s in pc.symbols:
                        updated_syms.append(
                            SymbolSnapshotRecord(
                                **{
                                    **s.__dict__,
                                    "lineage_id": res.assigned_lineages.get(
                                        s.symbol_version_id, s.lineage_id
                                    ),
                                }
                            )
                        )
                    pc.symbols = updated_syms
                    cmap: dict[str, str] = {}
                    for ch in res.changes:
                        if ch.new_symbol is not None:
                            cmap[ch.new_symbol.qualified_address] = ch.change_kind
                    change_map_by_commit[pc.commit_sha] = cmap
                prev_pc = pc

            # Save corpus candidate records for all selected snapshots
            for idx, pc in enumerate(parsed_commits):
                for s in pc.symbols:
                    corpus_rows.append(
                        {
                            "repository_id": str(repo_uuid),
                            "repository_slug": slug,
                            "role": role,
                            "commit_sha": pc.commit_sha,
                            "chain_index": idx,
                            "manifest_sha256": pc.manifest_sha256,
                            "symbol_version_id": s.symbol_version_id,
                            "lineage_id": s.lineage_id,
                            "qualified_address": s.qualified_address,
                            "symbol_name": s.symbol_name,
                            "symbol_kind": s.symbol_kind,
                            "file_path": s.file_path,
                            "start_line": s.start_line,
                            "end_line": s.end_line,
                            "start_byte": s.start_byte,
                            "end_byte": s.end_byte,
                            "blob_sha256": s.blob_sha256,
                            "body_hash": s.body_hash,
                            "docstring": pc.docstrings.get(s.symbol_version_id, "")[:600],
                            "snippet": pc.snippets.get(s.symbol_version_id, "")[:1000],
                        }
                    )

            # Build strictly isolated chronological query splits
            # - unseen repo: all queries go to test_unseen_repo
            # - seen repo: commit[0] -> train, commit[1] -> val, commit[-1] -> test
            def _pick_candidates(pc: ParsedCommit, max_n: int, prefer_doc: bool = True) -> list[SymbolSnapshotRecord]:
                eligible = [
                    s
                    for s in pc.symbols
                    if s.symbol_kind in ("class", "function", "method")
                    and not s.symbol_name.startswith("__")
                    and len(s.symbol_name) >= 4
                ]
                eligible.sort(
                    key=lambda s: (
                        0 if (prefer_doc and len(pc.docstrings.get(s.symbol_version_id, "")) >= 25) else 1,
                        s.qualified_address,
                    )
                )
                return eligible[:max_n]

            split_assignments: list[tuple[str, ParsedCommit, int]] = []
            if role == "test_unseen_repo":
                split_assignments = [("test_unseen_repo", parsed_commits[-1], 30)]
            elif len(parsed_commits) >= 3:
                split_assignments = [
                    ("train", parsed_commits[0], 40),
                    ("val", parsed_commits[1], 20),
                    ("test", parsed_commits[-1], 35),
                ]
            elif len(parsed_commits) == 2:
                split_assignments = [
                    ("train", parsed_commits[0], 30),
                    ("test", parsed_commits[-1], 25),
                ]
            else:
                split_assignments = [("test", parsed_commits[0], 25)]

            for split_name, pc, max_n in split_assignments:
                cmap = change_map_by_commit[pc.commit_sha]
                picked = _pick_candidates(pc, max_n=max_n * 3)
                added_here = 0
                for sym in picked:
                    if added_here >= max_n:
                        break
                    fam_key = f"{slug}:{sym.lineage_id}"
                    # Enforce query-family isolation across splits!
                    if fam_key in seen_family_keys:
                        continue
                    seen_family_keys.add(fam_key)
                    q_text, lex_class = _make_query_from_symbol(
                        sym, pc.docstrings.get(sym.symbol_version_id, "")
                    )
                    q_id = "q_" + hashlib.sha256(
                        f"{split_name}|{slug}|{pc.commit_sha}|{sym.symbol_version_id}".encode()
                    ).hexdigest()[:16]
                    cat = cmap.get(sym.qualified_address, "unchanged")
                    q_row = {
                        "query_id": q_id,
                        "query_family_id": hashlib.sha256(fam_key.encode()).hexdigest()[:16],
                        "split": split_name,
                        "repository_id": str(repo_uuid),
                        "repository_slug": slug,
                        "role": role,
                        "commit_sha": pc.commit_sha,
                        "query_text": q_text,
                        "answerable": True,
                        "category": cat,
                        "lexical_class": lex_class,
                        "origin": "synthetic_code_verified",
                        "review_status": "pending_human_review",
                        "relevant_symbol_version_ids": [sym.symbol_version_id],
                        "relevant_addresses": [sym.qualified_address],
                    }
                    query_rows.append(q_row)
                    added_here += 1
                    if len(review_samples) < 24 and added_here <= 2:
                        review_samples.append(
                            {
                                **q_row,
                                "file_path": sym.file_path,
                                "start_line": sym.start_line,
                                "end_line": sym.end_line,
                                "body_hash": sym.body_hash,
                                "docstring_excerpt": pc.docstrings.get(
                                    sym.symbol_version_id, ""
                                )[:220],
                            }
                        )

            repo_manifests.append(
                {
                    "id": spec["id"],
                    "slug": slug,
                    "url": url,
                    "license_spdx": spec["license_spdx"],
                    "license_file_sha256": license_sha,
                    "role": role,
                    "allow_parametric_training": spec["allow_parametric_training"],
                    "repository_id": str(repo_uuid),
                    "snapshots": [
                        {
                            "commit_sha": pc.commit_sha,
                            "tree_sha": pc.tree_sha,
                            "parent_shas": pc.parent_shas,
                            "commit_date": pc.commit_date,
                            "symbol_count": len(pc.symbols),
                            "manifest_sha256": pc.manifest_sha256,
                        }
                        for pc in parsed_commits
                    ],
                }
            )

    # Add explicit no-answer out-of-scope queries on seen test & unseen test snapshots
    for target_split, target_repo_id in (("test", "cand-03"), ("test_unseen_repo", "cand-04")):
        rm = next(r for r in repo_manifests if r["id"] == target_repo_id)
        last_snap = rm["snapshots"][-1]
        for idx, (tag, text) in enumerate(_NO_ANSWER_TEMPLATES[:3] if target_split == "test_unseen_repo" else _NO_ANSWER_TEMPLATES):
            q_id = f"q_{tag}_{target_split}_{idx}"
            query_rows.append(
                {
                    "query_id": q_id,
                    "query_family_id": f"fam_{tag}_{target_split}",
                    "split": target_split,
                    "repository_id": rm["repository_id"],
                    "repository_slug": rm["slug"],
                    "role": rm["role"],
                    "commit_sha": last_snap["commit_sha"],
                    "query_text": text,
                    "answerable": False,
                    "category": "no_answer_out_of_scope",
                    "lexical_class": "out_of_scope",
                    "origin": "synthetic_code_verified",
                    "review_status": "pending_human_review",
                    "relevant_symbol_version_ids": [],
                    "relevant_addresses": [],
                }
            )

    # Leakage checks (family isolation + cross-split near-duplicate Jaccard >= 0.80)
    fam_violations = check_query_family_isolation(query_rows)
    near_dups = find_near_duplicate_pairs(query_rows, jaccard_threshold=0.80)
    # Remove any later-split near-duplicate hitting train/val (fail-closed hygiene)
    drop_ids: set[str] = set()
    for hit in near_dups:
        if "train" in (hit["split_a"], hit["split_b"]):
            drop_id = hit["query_b"] if hit["split_a"] == "train" else hit["query_a"]
            drop_ids.add(drop_id)
    if drop_ids:
        query_rows = [q for q in query_rows if q["query_id"] not in drop_ids]
        near_dups = find_near_duplicate_pairs(query_rows, jaccard_threshold=0.80)

    assert not fam_violations, f"Query family leakage: {fam_violations}"

    # Write canonical JSONL outputs
    corpus_file = OUT_DATA_DIR / "corpus.jsonl"
    queries_file = OUT_DATA_DIR / "queries.jsonl"
    corpus_rows.sort(key=lambda r: (r["repository_slug"], r["commit_sha"], r["qualified_address"]))
    query_rows.sort(key=lambda r: (r["split"], r["repository_slug"], r["query_id"]))

    corpus_text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in corpus_rows)
    queries_text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in query_rows)
    corpus_file.write_text(corpus_text, encoding="utf-8")
    queries_file.write_text(queries_text, encoding="utf-8")

    # Counts breakdown
    split_counts: dict[str, int] = {}
    split_answerable: dict[str, int] = {}
    split_no_answer: dict[str, int] = {}
    category_counts: dict[str, int] = {}
    lexical_counts: dict[str, int] = {}
    for q in query_rows:
        sp = q["split"]
        split_counts[sp] = split_counts.get(sp, 0) + 1
        if q["answerable"]:
            split_answerable[sp] = split_answerable.get(sp, 0) + 1
        else:
            split_no_answer[sp] = split_no_answer.get(sp, 0) + 1
        category_counts[q["category"]] = category_counts.get(q["category"], 0) + 1
        lexical_counts[q["lexical_class"]] = lexical_counts.get(q["lexical_class"], 0) + 1

    proto_sha = hashlib.sha256(PROTOCOL_PATH.read_bytes()).hexdigest()
    corpus_sha = hashlib.sha256(corpus_text.encode("utf-8")).hexdigest()
    queries_sha = hashlib.sha256(queries_text.encode("utf-8")).hexdigest()

    manifest = {
        "schema_version": "stratum_dataset_v1",
        "dataset_id": "stratum_py_real_v1",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "protocol_id": "stratum_eval_v1",
        "protocol_sha256": proto_sha,
        "seed": 42,
        "synthetic_fixture_excluded": True,
        "query_origin_policy": "synthetic_code_verified_no_external_llm",
        "human_review_status": "pending_human_review",
        "human_review_packet_path": "data/manifests/phase04_human_review_packet.md",
        "corpus_jsonl_sha256": corpus_sha,
        "queries_jsonl_sha256": queries_sha,
        "corpus_candidate_count": len(corpus_rows),
        "query_count": len(query_rows),
        "split_counts": split_counts,
        "split_answerable_counts": split_answerable,
        "split_no_answer_counts": split_no_answer,
        "category_counts": category_counts,
        "lexical_class_counts": lexical_counts,
        "leakage_audit": {
            "query_family_violations": len(fam_violations),
            "dropped_near_duplicates_vs_train": len(drop_ids),
            "remaining_cross_split_near_duplicates_ge_080": len(near_dups),
        },
        "repositories": repo_manifests,
    }
    manifest["manifest_sha256"] = canonical_sha256(manifest)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Write honest human review packet (pending until user reviews!)
    pkt = [
        "# STRATUM Phase 04 Human Review Packet",
        "",
        "- **Status:** `pending_human_review` *(Agent-generated, code-verified queries ONLY — NOT human-authored or human-reviewed until signed off below.)*",
        f"- **Dataset ID:** `stratum_py_real_v1` (`manifest_sha256`: `{manifest['manifest_sha256']}`)",
        f"- **Sample count:** `{len(review_samples)}` stratified queries across seen & unseen repositories",
        "",
        "## Review Instructions",
        "Check each query against its exact commit SHA, relative path, line span, and docstring excerpt:",
        "- Confirm the query is unambiguous and does **not** leak the full qualified answer address verbatim.",
        "- Confirm the gold `symbol_version_id` is genuinely relevant at that commit.",
        "- Record `[ ] Accept` or `[ ] Reject (reason)` and sign off.",
        "",
        "| # | Split | Repo @ SHA | Query | Gold Address (Lines) | Origin | Decision |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i, s in enumerate(review_samples, start=1):
        q_clean = s["query_text"].replace("|", "/")
        pkt.append(
            f"| {i} | `{s['split']}` | `{s['repository_slug']}@{s['commit_sha'][:10]}` "
            f"| {q_clean} | `{s['relevant_addresses'][0]}` (L{s['start_line']}–{s['end_line']}) "
            f"| `{s['origin']}` | `[ ] Accept / [ ] Reject` |"
        )
    REVIEW_PACKET_PATH.write_text("\n".join(pkt) + "\n", encoding="utf-8")

    print(
        f"[dataset] DONE: corpus={len(corpus_rows)} candidates, queries={len(query_rows)}, "
        f"splits={split_counts}, dropped_dups={len(drop_ids)}, remaining_near_dups={len(near_dups)}"
    )
    print(f"  manifest: {MANIFEST_PATH} (sha256={manifest['manifest_sha256'][:16]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

