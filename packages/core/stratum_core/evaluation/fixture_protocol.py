"""Allowlisted fixture smoke evaluation protocol & safe CSV export sanitization.

Strictly deterministic fixture-only smoke queries derived from `stratum-fixture-py`
C0–C4 commits. NEVER used for research superiority claims (Phase 09 uses the
independently reviewed hard-semantic and version-absence benchmark).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

FIXTURE_SMOKE_PROTOCOL_ID = "fixture_smoke_v1"
FIXTURE_SMOKE_DATASET_ID = "stratum-fixture-py"


@dataclass(frozen=True, slots=True)
class FixtureSmokeQuery:
    query_id: str
    query_text: str
    expected_addresses: tuple[str, ...]
    category: str
    commit_shas: tuple[str, ...] | None = None  # None = applicable to any commit containing check


# Fixed C0–C4 commit SHAs from data/manifests/fixture_generated_v1.json
FIXTURE_C0_SHA = "0e73dbe4b51dc28748cba6f125284d17460396f8"
FIXTURE_C1_SHA = "dfe2eb27a7fda76e784d8154038c4a689263d0f0"
FIXTURE_C2_SHA = "e4cc9987ea1d0c2dd2978294884c62118f37d0f2"
FIXTURE_C3_SHA = "cd0fdcfd1433a5d761525e0913124cbca37c4306"
FIXTURE_C4_SHA = "4b0016e379e658c8aa7168c58bfd3343fc5bd3eb"

FIXTURE_SMOKE_QUERIES: tuple[FixtureSmokeQuery, ...] = (
    FixtureSmokeQuery(
        query_id="fs_01_validate_token",
        query_text="validate authentication token",
        expected_addresses=("pkg/auth/tokens.py::TokenService.validate_token",),
        category="unchanged_anchor",
    ),
    FixtureSmokeQuery(
        query_id="fs_02_refresh_token",
        query_text="refresh authentication token",
        expected_addresses=("pkg/auth/tokens.py::TokenService.refresh_token",),
        category="unchanged_anchor",
        commit_shas=(FIXTURE_C0_SHA, FIXTURE_C1_SHA),
    ),
    FixtureSmokeQuery(
        query_id="fs_03_digest_bytes",
        query_text="digest bytes hash helper",
        expected_addresses=(
            "pkg/utils/hash.py::digest_bytes",
            "pkg/security/hash.py::digest_bytes",
        ),
        category="moved_or_anchor",
    ),
    FixtureSmokeQuery(
        query_id="fs_04_make_validator",
        query_text="make validator closure",
        expected_addresses=("pkg/validators.py::make_validator",),
        category="unchanged_anchor",
    ),
    FixtureSmokeQuery(
        query_id="fs_05_old_verify_c0",
        query_text="old legacy verify function",
        expected_addresses=("pkg/auth/legacy.py::old_verify",),
        category="historical_present",
        commit_shas=(FIXTURE_C0_SHA, FIXTURE_C1_SHA, FIXTURE_C2_SHA),
    ),
    FixtureSmokeQuery(
        query_id="fs_06_old_verify_deleted_c3",
        query_text="old legacy verify function",
        expected_addresses=(),
        category="deleted_no_answer",
        commit_shas=(FIXTURE_C3_SHA, FIXTURE_C4_SHA),
    ),
    FixtureSmokeQuery(
        query_id="fs_07_invoice_billing",
        query_text="invoice billing compute total",
        expected_addresses=("pkg/billing/invoice.py::compute_total",),
        category="added_since_c0",
        commit_shas=(FIXTURE_C1_SHA, FIXTURE_C2_SHA, FIXTURE_C3_SHA, FIXTURE_C4_SHA),
    ),
    FixtureSmokeQuery(
        query_id="fs_08_rotate_token",
        query_text="rotate authentication token",
        expected_addresses=("pkg/auth/tokens.py::TokenService.rotate_token",),
        category="renamed_since_c0",
        commit_shas=(FIXTURE_C2_SHA, FIXTURE_C3_SHA, FIXTURE_C4_SHA),
    ),
    FixtureSmokeQuery(
        query_id="fs_09_ood_no_answer",
        query_text="kubernetes ingress TLS cert rotation controller",
        expected_addresses=(),
        category="out_of_domain_no_answer",
    ),
)

ALLOWED_EVAL_PROTOCOLS: frozenset[str] = frozenset({FIXTURE_SMOKE_PROTOCOL_ID})


def fixture_smoke_protocol_sha256() -> str:
    payload = [
        {
            "query_id": q.query_id,
            "query_text": q.query_text,
            "expected_addresses": list(q.expected_addresses),
            "category": q.category,
            "commit_shas": list(q.commit_shas) if q.commit_shas else None,
        }
        for q in FIXTURE_SMOKE_QUERIES
    ]
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def select_fixture_queries_for_commit(
    commit_sha: str, active_addresses: set[str]
) -> list[dict[str, Any]]:
    """Return applicable smoke queries & resolved expected active addresses for one commit."""
    selected: list[dict[str, Any]] = []
    for q in FIXTURE_SMOKE_QUERIES:
        if q.commit_shas is not None and commit_sha not in q.commit_shas:
            continue
        matched_expected = [a for a in q.expected_addresses if a in active_addresses]
        if q.expected_addresses and not matched_expected:
            # Skip queries whose positive target doesn't exist in this snapshot unless explicit neg
            continue
        selected.append(
            {
                "query_id": q.query_id,
                "query_text": q.query_text,
                "expected_addresses": matched_expected,
                "is_no_answer": len(matched_expected) == 0,
                "category": q.category,
            }
        )
    return selected


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection (=, +, -, @, tab, CR, leading-space formulas)."""
    text = "" if value is None else str(value)
    if not text:
        return text
    stripped = text.lstrip(" \t\r\n")
    if text[0] in ("=", "+", "-", "@", "\t", "\r") or (
        stripped and stripped[0] in ("=", "+", "-", "@")
    ):
        return "'" + text
    return text
