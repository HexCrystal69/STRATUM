"""Hardened bare-repository Git object reader (no checkout, hooks, filters, or shell).

Transport-level SSRF hardening for allowlisted HTTPS origins:
- Pre-fetch DNS resolution rejects any private/loopback/link-local/CGNAT/reserved/IPv4-mapped IP.
- Binds libcurl directly to validated IP(s) via Git ``http.curloptResolve`` (Git 2.39+) while
  preserving original TLS certificate/hostname verification (``http.sslVerify=true``).
- Disables HTTP redirects (``http.followRedirects=false``), proxies (``http.proxy=``,
  ``https.proxy=``), credential helpers, hooks, LFS filters, submodules, and config inheritance.
"""

import hashlib
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from stratum_core.errors import StratumError
from stratum_core.ingestion.limits import DEFAULT_LIMITS, IngestionLimits
from stratum_core.ingestion.policy import (
    ValidatedOrigin,
    ValidatedRef,
    format_curlopt_resolve,
    verify_host_public_dns,
)

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
DnsResolverFn = Callable[[str], list[str]]


@dataclass(frozen=True)
class CommitInfo:
    commit_sha: str
    tree_sha: str
    parent_shas: tuple[str, ...]
    author_date: datetime | None
    commit_date: datetime | None


@dataclass(frozen=True)
class AncestryResult:
    is_descendant: bool
    distance: int | None
    intermediate_commits_skipped: int
    is_shallow_truncated: bool
    first_parent_chain: tuple[str, ...]


@dataclass(frozen=True)
class TreeEntry:
    mode: str  # e.g., 100644, 100755, 120000, 160000
    obj_type: str  # blob | commit | tree
    oid: str  # 40-hex SHA-1
    size: int | None  # None for gitlinks (160000)
    raw_path_bytes: bytes


class GitAcquisitionError(StratumError):
    """Sanitized failure during hardened Git operations."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


def _find_git_executable() -> str:
    git_path = shutil.which("git")
    if not git_path:
        raise GitAcquisitionError(
            "GIT_UNAVAILABLE", "Git executable is not available in worker runtime.", 503
        )
    return str(Path(git_path).resolve())


def _hardened_git_env(
    allow_file_protocol: bool,
    *,
    global_config_path: str | None = None,
) -> dict[str, str]:
    """Build restricted environment that blocks inherited credentials, configs, and prompts."""
    allowed_proto = "file" if allow_file_protocol else "https"
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": global_config_path if global_config_path else os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
        "SSH_ASKPASS": "",
        "GIT_ALLOW_PROTOCOL": allowed_proto,
        "LC_ALL": "C",
    }
    if os.name == "nt":
        for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
            if key in os.environ:
                env[key] = os.environ[key]
    return env


def _base_git_config_args(
    allow_file_protocol: bool,
    *,
    curlopt_resolve: str | None = None,
) -> list[str]:
    allowed_proto = "file" if allow_file_protocol else "https"
    args = [
        "-c",
        "protocol.allow=never",
        "-c",
        f"protocol.{allowed_proto}.allow=always",
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        "core.symlinks=false",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "submodule.recurse=false",
        "-c",
        "fetch.recurseSubmodules=false",
        "-c",
        "filter.lfs.smudge=",
        "-c",
        "filter.lfs.clean=",
        "-c",
        "filter.lfs.process=",
        "-c",
        "filter.lfs.required=false",
        "-c",
        "http.followRedirects=false",
        "-c",
        "http.sslVerify=true",
        "-c",
        "http.proxy=",
        "-c",
        "https.proxy=",
        "-c",
        "http.emptyAuth=false",
        "-c",
        "credential.helper=",
        "-c",
        "transfer.fsckObjects=true",
    ]
    if curlopt_resolve is not None:
        args.extend(["-c", f"http.curloptResolve={curlopt_resolve}"])
    return args


def build_https_pin_value(
    origin: ValidatedOrigin,
    *,
    dns_resolver: DnsResolverFn = verify_host_public_dns,
    pin_dns: bool = True,
) -> str | None:
    """Resolve and validate public IPs for an allowlisted HTTPS origin and format curloptResolve.

    Re-resolves right before network fetch to minimize DNS rebinding windows. Fails closed if
    any returned IP is non-global/private/loopback/link-local/CGNAT/reserved/IPv4-mapped.
    """
    if origin.origin_kind != "https_allowlisted":
        return None
    if not pin_dns:
        return None
    host = origin.hostname
    if not host:
        from urllib.parse import urlsplit

        parsed = urlsplit(origin.normalized_url)
        host = (parsed.hostname or "").lower()
    ips = dns_resolver(host)
    return format_curlopt_resolve(host, 443, ips)


def _run_git(
    args: list[str],
    *,
    cwd: Path,
    allow_file_protocol: bool,
    timeout_seconds: int,
    stdin_bytes: bytes | None = None,
    curlopt_resolve: str | None = None,
    global_config_path: str | None = None,
) -> bytes:
    git_bin = _find_git_executable()
    cmd = [
        git_bin,
        *_base_git_config_args(
            allow_file_protocol,
            curlopt_resolve=curlopt_resolve,
        ),
        *args,
    ]
    try:
        proc = subprocess.run(  # noqa: S603
            cmd,
            cwd=str(cwd),
            env=_hardened_git_env(
                allow_file_protocol, global_config_path=global_config_path
            ),
            input=stdin_bytes,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitAcquisitionError(
            "GIT_TIMEOUT", "Git operation exceeded configured timeout.", 504
        ) from exc
    if proc.returncode != 0:
        raise GitAcquisitionError(
            "GIT_COMMAND_FAILED",
            "Git acquisition command failed under hardened policy.",
            422,
        )
    return proc.stdout


def _dir_size_bytes(root: Path) -> int:
    total = 0
    for entry in root.rglob("*"):
        if entry.is_file():
            total += entry.stat().st_size
    return total


def _parse_iso_dt(raw: str) -> datetime | None:
    val = raw.strip()
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val)
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def acquire_bare_repo(
    bare_dir: Path,
    origin: ValidatedOrigin,
    target_ref: ValidatedRef,
    *,
    local_fixture_path: Path | None = None,
    limits: IngestionLimits = DEFAULT_LIMITS,
    fetch_depth: int = 1,
    pin_dns: bool = True,
    dns_resolver: DnsResolverFn = verify_host_public_dns,
) -> str:
    """Acquire target commit into an isolated bare Git repository and return full SHA-1.

    Uses ``http.curloptResolve`` transport pinning for allowlisted HTTPS origins when
    ``pin_dns=True`` so libcurl connects only to validated public IP(s) with intact TLS.
    """
    if fetch_depth < 1 or fetch_depth > 500:
        raise GitAcquisitionError("INVALID_FETCH_DEPTH", "fetch_depth must be within [1, 500].")

    bare_dir.mkdir(parents=True, exist_ok=True)
    is_fixture = origin.origin_kind == "local_fixture"

    fixture_cfg_path: str | None = None
    if is_fixture:
        if local_fixture_path is None or not local_fixture_path.is_dir():
            raise GitAcquisitionError(
                "FIXTURE_UNAVAILABLE", "Trusted local fixture repository is unavailable.", 422
            )
        resolved_fixture = local_fixture_path.resolve()
        remote_url = resolved_fixture.as_uri()
        pin_value: str | None = None
        # Ephemeral safe.directory config propagated to child git-upload-pack (never '*').
        cfg_file = bare_dir.parent / ".fixture_gitconfig"
        lines = ["[safe]", f"\tdirectory = {resolved_fixture.as_posix()}"]
        git_subdir = resolved_fixture / ".git"
        if git_subdir.is_dir():
            lines.append(f"\tdirectory = {git_subdir.as_posix()}")
        cfg_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        fixture_cfg_path = str(cfg_file)
    else:
        remote_url = origin.normalized_url
        pin_value = build_https_pin_value(
            origin, dns_resolver=dns_resolver, pin_dns=pin_dns
        )

    _run_git(
        ["init", "--bare", "--quiet", "--object-format=sha1"],
        cwd=bare_dir,
        allow_file_protocol=is_fixture,
        timeout_seconds=min(30, limits.git_timeout_seconds),
    )

    fetch_target = target_ref.raw
    _run_git(
        [
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            f"--depth={fetch_depth}",
            "--",
            remote_url,
            fetch_target,
        ],
        cwd=bare_dir,
        allow_file_protocol=is_fixture,
        timeout_seconds=limits.git_timeout_seconds,
        curlopt_resolve=pin_value,
        global_config_path=fixture_cfg_path,
    )

    repo_bytes = _dir_size_bytes(bare_dir)
    if repo_bytes > limits.max_repo_bytes:
        raise GitAcquisitionError(
            "REPO_SIZE_LIMIT_EXCEEDED",
            "Acquired repository exceeded the configured byte quota.",
            422,
        )

    raw_sha = _run_git(
        ["rev-parse", "--verify", "--end-of-options", "FETCH_HEAD^{commit}"],
        cwd=bare_dir,
        allow_file_protocol=is_fixture,
        timeout_seconds=min(30, limits.git_timeout_seconds),
    ).decode("ascii", errors="strict").strip().lower()

    if not _HEX40_RE.match(raw_sha):
        raise GitAcquisitionError(
            "INVALID_COMMIT_SHA", "Resolved object is not a valid 40-char SHA-1 commit."
        )

    if target_ref.is_exact_sha and raw_sha != target_ref.raw:
        raise GitAcquisitionError(
            "COMMIT_SHA_MISMATCH", "Fetched commit SHA did not match requested SHA."
        )

    obj_type = _run_git(
        ["cat-file", "-t", "--end-of-options", raw_sha],
        cwd=bare_dir,
        allow_file_protocol=is_fixture,
        timeout_seconds=min(30, limits.git_timeout_seconds),
    ).decode("ascii", errors="strict").strip()
    if obj_type != "commit":
        raise GitAcquisitionError("NOT_A_COMMIT", "Fetched object is not a Git commit.")

    return raw_sha


def verify_first_parent_ancestry(
    bare_dir: Path,
    base_sha: str,
    target_sha: str,
    *,
    max_depth: int = 200,
    limits: IngestionLimits = DEFAULT_LIMITS,
) -> AncestryResult:
    """Prove whether ``target_sha`` descends from ``base_sha`` on the first-parent chain.

    Never relies on commit timestamps. Detects shallow-history truncation explicitly so
    unproven ancestry fails closed.
    """
    if not _HEX40_RE.match(base_sha) or not _HEX40_RE.match(target_sha):
        raise GitAcquisitionError("INVALID_COMMIT_SHA", "Commit SHA must be 40-hex SHA-1.")
    if base_sha == target_sha:
        return AncestryResult(
            is_descendant=True,
            distance=0,
            intermediate_commits_skipped=0,
            is_shallow_truncated=False,
            first_parent_chain=(target_sha,),
        )

    out = _run_git(
        [
            "rev-list",
            "--first-parent",
            f"--max-count={max_depth + 1}",
            "--end-of-options",
            target_sha,
        ],
        cwd=bare_dir,
        allow_file_protocol=False,
        timeout_seconds=min(30, limits.git_timeout_seconds),
    ).decode("ascii", errors="strict")

    chain = tuple(line.strip().lower() for line in out.splitlines() if line.strip())
    if base_sha in chain:
        idx = chain.index(base_sha)
        return AncestryResult(
            is_descendant=True,
            distance=idx,
            intermediate_commits_skipped=max(0, idx - 1),
            is_shallow_truncated=False,
            first_parent_chain=chain[: idx + 1],
        )

    shallow_file = bare_dir / "shallow"
    shallow_hits: set[str] = set()
    if shallow_file.is_file():
        shallow_hits = {
            ln.strip().lower() for ln in shallow_file.read_text(encoding="ascii").splitlines() if ln
        }
    is_truncated = len(chain) >= (max_depth + 1) or bool(
        chain and chain[-1] in shallow_hits
    )
    return AncestryResult(
        is_descendant=False,
        distance=None,
        intermediate_commits_skipped=0,
        is_shallow_truncated=is_truncated,
        first_parent_chain=chain,
    )


def read_commit_info(
    bare_dir: Path,
    commit_sha: str,
    *,
    limits: IngestionLimits = DEFAULT_LIMITS,
) -> CommitInfo:
    """Read immutable commit header metadata directly from the bare object store."""
    if not _HEX40_RE.match(commit_sha):
        raise GitAcquisitionError("INVALID_COMMIT_SHA", "Commit SHA must be 40-hex SHA-1.")
    out = _run_git(
        ["show", "-s", "--format=%H%n%T%n%P%n%aI%n%cI", "--end-of-options", commit_sha],
        cwd=bare_dir,
        allow_file_protocol=False,
        timeout_seconds=min(30, limits.git_timeout_seconds),
    ).decode("utf-8", errors="replace")
    lines = out.splitlines()
    if len(lines) < 5:
        raise GitAcquisitionError("COMMIT_READ_ERROR", "Could not parse commit metadata.")
    actual_sha = lines[0].strip().lower()
    tree_sha = lines[1].strip().lower()
    parents = tuple(p.lower() for p in lines[2].split() if _HEX40_RE.match(p.lower()))
    if actual_sha != commit_sha or not _HEX40_RE.match(tree_sha):
        raise GitAcquisitionError("COMMIT_INTEGRITY_ERROR", "Commit/tree SHA verification failed.")
    return CommitInfo(
        commit_sha=actual_sha,
        tree_sha=tree_sha,
        parent_shas=parents,
        author_date=_parse_iso_dt(lines[3]),
        commit_date=_parse_iso_dt(lines[4]),
    )


def list_tree_entries(
    bare_dir: Path,
    commit_sha: str,
    *,
    limits: IngestionLimits = DEFAULT_LIMITS,
) -> list[TreeEntry]:
    """Enumerate Git tree objects using NUL-delimited binary-safe ls-tree."""
    out = _run_git(
        ["ls-tree", "-r", "-l", "-z", "--end-of-options", commit_sha],
        cwd=bare_dir,
        allow_file_protocol=False,
        timeout_seconds=min(60, limits.git_timeout_seconds),
    )
    entries: list[TreeEntry] = []
    for record in out.split(b"\x00"):
        if not record:
            continue
        if len(entries) >= limits.max_tree_entries:
            raise GitAcquisitionError(
                "TREE_ENTRY_LIMIT_EXCEEDED",
                "Repository tree exceeded the configured entry limit.",
            )
        meta_bytes, sep, path_bytes = record.partition(b"\t")
        if not sep:
            continue
        parts = meta_bytes.decode("ascii", errors="strict").split()
        if len(parts) != 4:
            continue
        mode, obj_type, oid, size_str = parts
        size = None if size_str == "-" else int(size_str)
        entries.append(
            TreeEntry(
                mode=mode,
                obj_type=obj_type,
                oid=oid.lower(),
                size=size,
                raw_path_bytes=path_bytes,
            )
        )
    entries.sort(key=lambda e: e.raw_path_bytes)
    return entries


def read_blob_bytes(
    bare_dir: Path,
    blob_oid: str,
    *,
    max_bytes: int,
    timeout_seconds: int = 30,
) -> bytes:
    """Read a single regular blob object by OID with strict size enforcement."""
    if not _HEX40_RE.match(blob_oid):
        raise GitAcquisitionError("INVALID_BLOB_OID", "Blob OID must be 40-hex SHA-1.")
    raw = _run_git(
        ["cat-file", "-s", "--end-of-options", blob_oid],
        cwd=bare_dir,
        allow_file_protocol=False,
        timeout_seconds=timeout_seconds,
    ).decode("ascii", errors="strict").strip()
    size = int(raw)
    if size > max_bytes:
        raise GitAcquisitionError(
            "BLOB_SIZE_LIMIT_EXCEEDED",
            "Blob exceeded maximum allowed file size.",
        )
    data = _run_git(
        ["cat-file", "blob", "--end-of-options", blob_oid],
        cwd=bare_dir,
        allow_file_protocol=False,
        timeout_seconds=timeout_seconds,
    )
    if len(data) > max_bytes:
        raise GitAcquisitionError(
            "BLOB_SIZE_LIMIT_EXCEEDED",
            "Blob payload exceeded maximum allowed file size.",
        )
    # Verify Git SHA-1 blob object header hash matches OID
    header = f"blob {len(data)}\x00".encode("ascii")
    if hashlib.sha1(header + data).hexdigest() != blob_oid:  # noqa: S324
        raise GitAcquisitionError("BLOB_HASH_MISMATCH", "Git blob object hash verification failed.")
    return data
