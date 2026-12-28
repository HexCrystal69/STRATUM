"""Unit & property-style tests for structural fingerprints, lineage, and diff engine."""

import hashlib
import random
import uuid

from stratum_core.structure.hierarchy import compute_structural_fingerprint
from stratum_core.structure.identifiers import build_generation_manifest
from stratum_core.structure.lineage import SymbolSnapshotRecord, resolve_lineage_and_diff

REPO_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
REPO_B = uuid.UUID("22222222-2222-2222-2222-222222222222")
COMMIT_1 = "a" * 40
COMMIT_2 = "b" * 40


def _sym(
    *,
    sv_id: str,
    ln_id: str,
    addr: str,
    name: str,
    kind: str = "function",
    file_path: str = "pkg/mod.py",
    src: str,
) -> SymbolSnapshotRecord:
    raw = src.encode("utf-8")
    fp = compute_structural_fingerprint(raw, symbol_name=name, symbol_kind=kind)
    return SymbolSnapshotRecord(
        symbol_version_id=sv_id,
        lineage_id=ln_id,
        qualified_address=addr,
        symbol_name=name,
        symbol_kind=kind,
        file_path=file_path,
        decorator_role="def",
        start_line=1,
        end_line=max(1, src.count("\n") + 1),
        start_byte=0,
        end_byte=len(raw),
        blob_sha256=hashlib.sha256(raw).hexdigest(),
        body_hash=hashlib.sha256(raw).hexdigest(),
        normalized_ast_hash=fp.normalized_ast_hash,
        normalized_ast_nodes=fp.normalized_ast_nodes,
        normalized_tokens=fp.normalized_tokens,
        docstring_stripped_hash=fp.docstring_stripped_hash,
    )


def test_fingerprint_masks_own_name_and_strips_docstrings() -> None:
    s1 = (
        b"def refresh_token(token: str) -> str:\n"
        b'    """Old docstring."""\n'
        b"    cleaned = token.strip()\n"
        b"    if not cleaned:\n"
        b"        raise ValueError('empty')\n"
        b"    return f'{cleaned}_refreshed'\n"
    )
    s2 = (
        b"    def rotate_token(token: str) -> str:\n"
        b'        """Updated docstring ignored."""\n'
        b"        # added comment\n"
        b"        cleaned = token.strip()\n"
        b"        if not cleaned:\n"
        b"            raise ValueError('empty')\n"
        b"        return f'{cleaned}_refreshed'\n"
    )
    f1 = compute_structural_fingerprint(s1, symbol_name="refresh_token", symbol_kind="method")
    f2 = compute_structural_fingerprint(s2, symbol_name="rotate_token", symbol_kind="method")
    assert f1.normalized_ast_hash == f2.normalized_ast_hash
    assert f1.normalized_ast_nodes >= 5
    assert f1.docstring_stripped_hash != f2.docstring_stripped_hash  # keeps own name


def test_trivial_helpers_are_below_min_ast_nodes_and_emit_ambiguous() -> None:
    old = [
        _sym(
            sv_id="sv_o1",
            ln_id="ln_a",
            addr="pkg/h.py::noop_a",
            name="noop_a",
            src="def noop_a(x):\n    return x\n",
        ),
        _sym(
            sv_id="sv_o2",
            ln_id="ln_b",
            addr="pkg/h.py::noop_b",
            name="noop_b",
            src="def noop_b(x):\n    return x\n",
        ),
    ]
    new = [
        _sym(
            sv_id="sv_n1",
            ln_id="",
            addr="pkg/h.py::stub_x",
            name="stub_x",
            src="def stub_x(x):\n    return x\n",
        ),
        _sym(
            sv_id="sv_n2",
            ln_id="",
            addr="pkg/h.py::stub_y",
            name="stub_y",
            src="def stub_y(x):\n    return x\n",
        ),
    ]
    res = resolve_lineage_and_diff(old, new, repository_id=REPO_A, target_commit_sha=COMMIT_2)
    assert res.counts_by_kind == {"ambiguous_match": 4}
    assert res.assigned_lineages["sv_n1"] not in {"ln_a", "ln_b"}
    assert res.assigned_lineages["sv_n2"] not in {"ln_a", "ln_b"}
    assert res.assigned_lineages["sv_n1"] != res.assigned_lineages["sv_n2"]


def test_reordered_duplicate_definitions_match_by_content_not_ordinal() -> None:
    plus_src = (
        "def choose(x: int) -> int:\n"
        "    res = x + 100\n"
        "    if res > 50:\n"
        "        return res * 2\n"
        "    return res\n"
    )
    minus_src = (
        "def choose(x: int) -> int:\n"
        "    res = x - 100\n"
        "    if res < -50:\n"
        "        return res * 3\n"
        "    return res\n"
    )
    old = [
        _sym(
            sv_id="sv_d1",
            ln_id="ln_plus",
            addr="pkg/dup.py::choose#def-1",
            name="choose",
            file_path="pkg/dup.py",
            src=plus_src,
        ),
        _sym(
            sv_id="sv_d2",
            ln_id="ln_minus",
            addr="pkg/dup.py::choose#def-2",
            name="choose",
            file_path="pkg/dup.py",
            src=minus_src,
        ),
    ]
    # Swapped order!
    new = [
        _sym(
            sv_id="sv_n1",
            ln_id="",
            addr="pkg/dup.py::choose#def-1",
            name="choose",
            file_path="pkg/dup.py",
            src=minus_src,
        ),
        _sym(
            sv_id="sv_n2",
            ln_id="",
            addr="pkg/dup.py::choose#def-2",
            name="choose",
            file_path="pkg/dup.py",
            src=plus_src,
        ),
    ]
    res = resolve_lineage_and_diff(old, new, repository_id=REPO_A, target_commit_sha=COMMIT_2)
    assert res.assigned_lineages["sv_n1"] == "ln_minus"
    assert res.assigned_lineages["sv_n2"] == "ln_plus"
    assert all(c.change_kind == "moved" for c in res.changes)


def test_fuzzy_margin_preserves_unique_rename_and_rejects_near_tie() -> None:
    body_base = (
        "def process_items(items):\n"
        "    out = []\n"
        "    for item in items:\n"
        "        val = item.strip().lower()\n"
        "        if val and val.startswith('ok_'):\n"
        "            out.append(val)\n"
        "    return sorted(out)\n"
    )
    body_minor_edit = body_base.replace("process_items", "normalize_items").replace(
        "return sorted(out)", "return tuple(sorted(out))"
    )
    old = [
        _sym(
            sv_id="sv_f1",
            ln_id="ln_proc",
            addr="a.py::process_items",
            name="process_items",
            file_path="a.py",
            src=body_base,
        )
    ]
    new = [
        _sym(
            sv_id="sv_f2",
            ln_id="",
            addr="a.py::normalize_items",
            name="normalize_items",
            file_path="a.py",
            src=body_minor_edit,
        )
    ]
    res = resolve_lineage_and_diff(old, new, repository_id=REPO_A, target_commit_sha=COMMIT_2)
    assert res.assigned_lineages["sv_f2"] == "ln_proc"
    assert res.changes[0].change_kind == "renamed_or_moved_fuzzy"
    assert res.changes[0].match_rule == "fuzzy_margin"
    assert res.changes[0].match_score is not None and res.changes[0].match_score >= 0.85

    # Add a second nearly identical target -> margin collapses -> ambiguous_match
    new_tie = [
        *new,
        _sym(
            sv_id="sv_f3",
            ln_id="",
            addr="a.py::normalize_items_v2",
            name="normalize_items_v2",
            file_path="a.py",
            src=body_minor_edit.replace("normalize_items", "normalize_items_v2"),
        ),
    ]
    res_tie = resolve_lineage_and_diff(
        old, new_tie, repository_id=REPO_A, target_commit_sha=COMMIT_2
    )
    assert res_tie.assigned_lineages["sv_f2"] != "ln_proc"
    assert res_tie.assigned_lineages["sv_f3"] != "ln_proc"
    assert any(c.change_kind == "ambiguous_match" for c in res_tie.changes)


def test_partial_target_file_emits_indeterminate_not_deleted() -> None:
    old = [
        _sym(
            sv_id="sv_p1",
            ln_id="ln_keep",
            addr="pkg/broken.py::alpha",
            name="alpha",
            file_path="pkg/broken.py",
            src="def alpha(x):\n    y = x + 1\n    return y * 2\n",
        )
    ]
    res = resolve_lineage_and_diff(
        old,
        [],
        repository_id=REPO_A,
        target_commit_sha=COMMIT_2,
        new_file_statuses={"pkg/broken.py": "partial"},
    )
    assert res.counts_by_kind == {"indeterminate": 1}
    assert res.changes[0].evidence["source_coverage_reason"] == "partial"

    # Cleanly removed file -> deleted
    res_del = resolve_lineage_and_diff(
        old, [], repository_id=REPO_A, target_commit_sha=COMMIT_2, new_file_statuses={}
    )
    assert res_del.counts_by_kind == {"deleted": 1}


def test_order_independence_and_manifest_determinism() -> None:
    f1_src = (
        "def f1(a, b):\n"
        "    c = a + b\n"
        "    if c > 0:\n"
        "        return c\n"
        "    return 0\n"
    )
    old = [
        _sym(sv_id="sv_1", ln_id="ln_1", addr="a.py::f1", name="f1", file_path="a.py", src=f1_src),
        _sym(
            sv_id="sv_2",
            ln_id="ln_2",
            addr="b.py::f2",
            name="f2",
            file_path="b.py",
            src="def f2(x):\n    return x * 3 + 7\n",
        ),
    ]
    new = [
        _sym(sv_id="sv_3", ln_id="", addr="c.py::f1", name="f1", file_path="c.py", src=f1_src),
        _sym(
            sv_id="sv_4",
            ln_id="",
            addr="b.py::f3",
            name="f3",
            file_path="b.py",
            src="def f3(z):\n    return z - 9\n",
        ),
    ]
    base = resolve_lineage_and_diff(old, new, repository_id=REPO_A, target_commit_sha=COMMIT_2)
    rng = random.Random(42)  # noqa: S311
    for _ in range(10):
        o_shuf = list(old)
        n_shuf = list(new)
        rng.shuffle(o_shuf)
        rng.shuffle(n_shuf)
        cur = resolve_lineage_and_diff(
            o_shuf, n_shuf, repository_id=REPO_A, target_commit_sha=COMMIT_2
        )
        assert cur.assigned_lineages == base.assigned_lineages
        assert cur.counts_by_kind == base.counts_by_kind
        assert [(c.change_kind, c.match_rule) for c in cur.changes] == [
            (c.change_kind, c.match_rule) for c in base.changes
        ]

    # Manifest SHA-256 is order-independent
    syms_a = [
        {
            "qualified_address": "b.py::x",
            "symbol_version_id": "sv_b",
            "lineage_id": "ln_b",
            "symbol_kind": "function",
            "file_path": "b.py",
            "body_hash": "1" * 64,
        },
        {
            "qualified_address": "a.py::y",
            "symbol_version_id": "sv_a",
            "lineage_id": "ln_a",
            "symbol_kind": "function",
            "file_path": "a.py",
            "body_hash": "2" * 64,
        },
    ]
    _, sha1 = build_generation_manifest(syms_a)
    _, sha2 = build_generation_manifest(list(reversed(syms_a)))
    assert sha1 == sha2

    # Different repository yields distinct lineage IDs on new symbols
    other = resolve_lineage_and_diff(old, new, repository_id=REPO_B, target_commit_sha=COMMIT_2)
    assert other.assigned_lineages["sv_4"] != base.assigned_lineages["sv_4"]
