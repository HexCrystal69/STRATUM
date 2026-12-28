"""Strict URL, ref, IP/SSRF, and relative path validation policies (fail-closed)."""

import ipaddress
import re
import socket
import urllib.parse
from dataclasses import dataclass

from stratum_core.errors import ValidationError
from stratum_core.ingestion.limits import ALLOWLISTED_PUBLIC_ORIGINS, TRUSTED_FIXTURE_ID

_FULL_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/\-]{1,200}$")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class ValidatedOrigin:
    origin_kind: str  # "https_allowlisted" | "local_fixture"
    normalized_url: str
    default_license_id: str | None
    hostname: str | None = None
    pinned_ips: tuple[str, ...] = ()


@dataclass(frozen=True)
class ValidatedRef:
    raw: str
    is_exact_sha: bool


def is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if IP is private, loopback, link-local, CGNAT, reserved, or non-global.

    Explicitly unwraps IPv4-mapped IPv6 addresses (e.g., ::ffff:127.0.0.1).
    """
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return is_disallowed_ip(ip.ipv4_mapped)
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return is_disallowed_ip(ip)


def format_curlopt_resolve(hostname: str, port: int, ips: tuple[str, ...] | list[str]) -> str:
    """Format and validate a non-expiring per-process libcurl CURLOPT_RESOLVE pin.

    Per libcurl official docs (CURLOPT_RESOLVE):
    - ``HOST:PORT:IP[,IP...]`` (WITHOUT leading ``+``) inserts a non-expiring entry
      into that single process's DNS cache, preventing mid-fetch DNS expiry/fallback.
    - Leading ``+`` creates an expiring cache entry and is intentionally forbidden here.
    Fails closed if hostname is invalid, port != 443, list is empty, or any IP is non-global.
    """
    host = hostname.strip().lower()
    if not host or any(c.isspace() or c in ":/,[]+" for c in host):
        raise ValidationError(
            "Invalid hostname for transport pinning.",
            details={"reason": "invalid_pin_host"},
        )
    if port != 443:
        raise ValidationError(
            "Only HTTPS port 443 may be pinned.",
            details={"reason": "invalid_pin_port"},
        )
    cleaned: list[str] = []
    for raw_ip in ips:
        candidate = raw_ip.strip()
        if candidate.startswith("[") and candidate.endswith("]"):
            candidate = candidate[1:-1]
        try:
            ip_obj = ipaddress.ip_address(candidate)
        except ValueError as exc:
            raise ValidationError(
                "Resolved address is not a valid IP literal.",
                details={"reason": "invalid_pin_ip"},
            ) from exc
        if is_disallowed_ip(ip_obj):
            raise ValidationError(
                "Refusing to pin non-public IP address.",
                details={"reason": "disallowed_ip"},
            )
        norm = str(ip_obj)
        if norm not in cleaned:
            cleaned.append(norm)
    if not cleaned:
        raise ValidationError(
            "No valid public IP addresses available for transport pinning.",
            details={"reason": "empty_dns"},
        )
    return f"{host}:{port}:{','.join(cleaned)}"


def verify_host_public_dns(hostname: str) -> list[str]:
    """Resolve hostname and reject any private, loopback, link-local, or reserved IP.

    Note: Pre-resolution check reduces SSRF risk; combine with host/egress firewalling
    for full protection against DNS rebinding (see docs/threat-model.md).
    """
    try:
        infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValidationError(
            "Origin hostname could not be resolved.",
            details={"reason": "dns_resolution_failed"},
        ) from exc

    resolved: list[str] = []
    for info in infos:
        raw_ip = str(info[4][0])
        ip_obj = ipaddress.ip_address(raw_ip)
        if _is_disallowed_ip(ip_obj):
            raise ValidationError(
                "Origin resolves to a disallowed non-public IP address.",
                details={"reason": "disallowed_ip"},
            )
        if raw_ip not in resolved:
            resolved.append(raw_ip)

    if not resolved:
        raise ValidationError(
            "Origin resolved to no addresses.",
            details={"reason": "empty_dns"},
        )
    return resolved


def validate_repository_origin(
    origin_kind: str,
    origin_url: str,
    *,
    allow_local_fixture: bool = False,
    allowlisted_origins: dict[str, str] | None = None,
    check_dns: bool = False,
) -> ValidatedOrigin:
    """Validate and canonicalize repository origin under a strict fail-closed policy."""
    raw = origin_url.strip()
    if not raw or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValidationError("Origin value is empty or contains control characters.")
    if raw.startswith("-"):
        raise ValidationError("Origin must not start with '-'.")

    if origin_kind == "local_fixture":
        if not allow_local_fixture:
            raise ValidationError(
                "Local fixture ingestion is disabled in this environment.",
                details={"reason": "local_fixture_disabled"},
            )
        if raw != TRUSTED_FIXTURE_ID:
            raise ValidationError(
                "Only the configured trusted logical fixture ID is permitted.",
                details={"allowed_fixture_id": TRUSTED_FIXTURE_ID},
            )
        return ValidatedOrigin(
            origin_kind="local_fixture",
            normalized_url=f"fixture://{TRUSTED_FIXTURE_ID}",
            default_license_id="Apache-2.0",
        )

    if origin_kind != "https_allowlisted":
        raise ValidationError("Unsupported origin_kind.")

    # Reject percent-encoded slashes, backslashes, or whitespace before parsing
    if "\\" in raw or any(ch.isspace() for ch in raw):
        raise ValidationError("Origin URL contains disallowed characters.")
    lower_raw = raw.lower()
    if "%2f" in lower_raw or "%5c" in lower_raw or "%00" in lower_raw:
        raise ValidationError("Origin URL contains disallowed encoded sequences.")

    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() != "https":
        raise ValidationError("Only HTTPS origins are permitted.")
    if parsed.username is not None or parsed.password is not None:
        raise ValidationError("Embedded credentials in origin URL are prohibited.")
    if parsed.query or parsed.fragment:
        raise ValidationError("Query strings and fragments in origin URL are prohibited.")
    if parsed.port is not None and parsed.port != 443:
        raise ValidationError("Non-default HTTPS ports are prohibited.")
    if not parsed.hostname:
        raise ValidationError("Origin URL must include a valid hostname.")

    host = parsed.hostname.lower()
    if host in {"localhost"}:
        raise ValidationError("Loopback hosts are prohibited.")
    try:
        ip_literal = ipaddress.ip_address(host)
        if _is_disallowed_ip(ip_literal):
            raise ValidationError("IP literal origin is prohibited.")
    except ValueError:
        pass

    path = parsed.path
    if not path or "/../" in path or path.endswith("/..") or "/./" in path or "//" in path:
        raise ValidationError("Origin URL path is invalid.")
    path = path.rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]

    canonical = f"https://{host}{path}"
    allowed = ALLOWLISTED_PUBLIC_ORIGINS if allowlisted_origins is None else allowlisted_origins
    if canonical not in allowed:
        raise ValidationError(
            "Origin is not in the configured repository allowlist.",
            details={"reason": "origin_not_allowlisted"},
        )

    pinned_ips: tuple[str, ...] = ()
    if check_dns:
        pinned_ips = tuple(verify_host_public_dns(host))

    return ValidatedOrigin(
        origin_kind="https_allowlisted",
        normalized_url=canonical,
        default_license_id=allowed[canonical],
        hostname=host,
        pinned_ips=pinned_ips,
    )


def validate_commit_or_ref(value: str, *, require_exact_sha: bool = False) -> ValidatedRef:
    """Validate an exact 40-hex SHA-1 commit or strictly bounded safe Git ref."""
    raw = value.strip()
    if not raw or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValidationError("Commit or ref must be non-empty without control characters.")
    if raw.startswith("-") or raw.endswith(".") or raw.endswith("/"):
        raise ValidationError("Invalid commit or ref syntax.")
    if _FULL_SHA1_RE.match(raw.lower()):
        return ValidatedRef(raw=raw.lower(), is_exact_sha=True)
    if require_exact_sha:
        raise ValidationError(
            "An exact full 40-character hexadecimal Git SHA-1 commit is required.",
            details={"reason": "exact_sha_required"},
        )
    # Reject truncated hex-only SHAs (7-39 chars) to prevent ambiguous prefix guesses
    if 7 <= len(raw) <= 39 and all(ch in "0123456789abcdefABCDEF" for ch in raw):
        raise ValidationError(
            "Truncated commit SHAs are prohibited; supply a full 40-char SHA-1.",
            details={"reason": "truncated_sha_rejected"},
        )
    forbidden_substrings = ("..", "@{", "//", "\\", ":", "~", "^", "?", "*", "[", " ")
    if any(tok in raw for tok in forbidden_substrings) or not _SAFE_REF_RE.match(raw):
        raise ValidationError(
            "Ref contains disallowed characters or revspec operators.",
            details={"reason": "unsafe_ref"},
        )
    return ValidatedRef(raw=raw, is_exact_sha=False)


def validate_repo_relative_path(raw_path: str, max_chars: int = 512) -> tuple[bool, str | None]:
    """Validate a Git tree path is safe, relative, POSIX-formatted, and traversal-free.

    Returns (is_valid, reason_code). Never treats Git paths as trusted OS filesystem paths.
    """
    if not raw_path:
        return False, "empty_path"
    if len(raw_path) > max_chars:
        return False, "path_too_long"
    if "\x00" in raw_path or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_path):
        return False, "control_char_in_path"
    if raw_path.startswith("/") or "\\" in raw_path:
        return False, "absolute_or_backslash_path"
    if _WINDOWS_DRIVE_RE.match(raw_path):
        return False, "windows_drive_path"
    segments = raw_path.split("/")
    for seg in segments:
        if seg in ("", ".", ".."):
            return False, "traversal_segment"
        if seg.lower() == ".git":
            return False, "dot_git_segment"
    return True, None
