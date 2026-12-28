"""Unit and property tests for URL, SSRF, ref, and path validation policies."""

import uuid

import pytest
from hypothesis import given
from hypothesis import strategies as st

from stratum_core.errors import ValidationError
from stratum_core.ingestion.pipeline import make_symbol_version_id
from stratum_core.ingestion.policy import (
    validate_commit_or_ref,
    validate_repo_relative_path,
    validate_repository_origin,
)


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://github.com/pytest-dev/pluggy",
        "file:///etc/passwd",
        "ssh://git@github.com/pytest-dev/pluggy.git",
        "git://github.com/pytest-dev/pluggy.git",
        "https://user:pass@github.com/pytest-dev/pluggy",
        "https://github.com/pytest-dev/pluggy?ref=main",
        "https://github.com/pytest-dev/pluggy#frag",
        "https://github.com:8443/pytest-dev/pluggy",
        "https://127.0.0.1/pytest-dev/pluggy",
        "https://169.254.169.254/latest/meta-data",
        "https://localhost/pytest-dev/pluggy",
        "https://github.com/unauthorized/repo",
        "https://github.com/pytest-dev/%2e%2e/pluggy",
        "https://github.com/pytest-dev/pluggy%2fextra",
        "-upload-pack=evil",
        "",
    ],
)
def test_rejects_disallowed_or_unsafe_origins(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        validate_repository_origin("https_allowlisted", bad_url, check_dns=False)


def test_accepts_canonical_allowlisted_https_origin() -> None:
    res = validate_repository_origin(
        "https_allowlisted",
        "https://github.com/pytest-dev/pluggy.git/",
        check_dns=False,
    )
    assert res.normalized_url == "https://github.com/pytest-dev/pluggy"
    assert res.default_license_id == "MIT"


def test_local_fixture_policy_gated_and_rejects_arbitrary_paths() -> None:
    with pytest.raises(ValidationError):
        validate_repository_origin("local_fixture", "stratum-fixture-py", allow_local_fixture=False)
    with pytest.raises(ValidationError):
        validate_repository_origin("local_fixture", "/var/evil", allow_local_fixture=True)
    ok = validate_repository_origin(
        "local_fixture", "stratum-fixture-py", allow_local_fixture=True
    )
    assert ok.normalized_url == "fixture://stratum-fixture-py"


@pytest.mark.parametrize(
    "bad_ref",
    [
        "",
        "abc1234",  # truncated SHA
        "main..dev",
        "HEAD~1",
        "HEAD^",
        "refs/heads/main@{0}",
        "-c",
        "bad ref with spaces",
        "refs/heads/a:b",
    ],
)
def test_rejects_unsafe_refs_and_truncated_shas(bad_ref: str) -> None:
    with pytest.raises(ValidationError):
        validate_commit_or_ref(bad_ref, require_exact_sha=False)


def test_accepts_exact_40_hex_sha_and_rejects_branch_when_required() -> None:
    sha = "0484f3b0ac17c056a1ddcb0edf1cde924146b63f"
    assert validate_commit_or_ref(sha, require_exact_sha=True).is_exact_sha is True
    with pytest.raises(ValidationError):
        validate_commit_or_ref("refs/heads/main", require_exact_sha=True)


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "/etc/passwd",
        "../secret.py",
        "pkg/../secret.py",
        "pkg\\evil.py",
        "C:/Windows/System32/a.py",
        "pkg/.git/config",
        "pkg/bad\x00.py",
        "pkg//dup.py",
    ],
)
def test_rejects_unsafe_repo_paths(bad_path: str) -> None:
    ok, reason = validate_repo_relative_path(bad_path)
    assert ok is False
    assert reason is not None


@given(
    addr1=st.text(min_size=1, max_size=60),
    addr2=st.text(min_size=1, max_size=60),
)
def test_symbol_version_id_deterministic_and_distinct(addr1: str, addr2: str) -> None:
    rid = uuid.UUID("11111111-1111-1111-1111-111111111111")
    sha = "a" * 40
    id1a = make_symbol_version_id(rid, sha, addr1)
    id1b = make_symbol_version_id(rid, sha, addr1)
    assert id1a == id1b
    assert id1a.startswith("sv_") and len(id1a) == 35
    if addr1 != addr2:
        assert id1a != make_symbol_version_id(rid, sha, addr2)
