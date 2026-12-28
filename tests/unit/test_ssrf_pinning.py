"""Unit & security tests for HTTPS transport-level SSRF pinning (http.curloptResolve)."""

import ipaddress
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from stratum_core.errors import ValidationError
from stratum_core.ingestion.git_reader import (
    _base_git_config_args,
    acquire_bare_repo,
    build_https_pin_value,
)
from stratum_core.ingestion.policy import (
    ValidatedOrigin,
    ValidatedRef,
    format_curlopt_resolve,
    is_disallowed_ip,
    verify_host_public_dns,
)


@pytest.mark.parametrize(
    "raw_ip,expected_disallowed",
    [
        ("127.0.0.1", True),
        ("10.0.0.1", True),
        ("172.16.0.5", True),
        ("192.168.1.10", True),
        ("169.254.169.254", True),  # Cloud metadata
        ("100.64.0.1", True),  # CGNAT RFC 6598
        ("0.0.0.0", True),  # noqa: S104
        ("224.0.0.1", True),  # Multicast
        ("::1", True),
        ("fc00::1", True),
        ("fe80::1", True),
        ("::ffff:127.0.0.1", True),  # IPv4-mapped IPv6 loopback
        ("::ffff:169.254.169.254", True),  # IPv4-mapped IPv6 metadata
        ("::ffff:10.0.0.1", True),  # IPv4-mapped IPv6 private
        ("140.82.121.4", False),  # Public IPv4
        ("1.1.1.1", False),
        ("2606:2800:220:1:248:1893:25c8:1946", False),  # Public IPv6
    ],
)
def test_is_disallowed_ip(raw_ip: str, expected_disallowed: bool) -> None:
    assert is_disallowed_ip(ipaddress.ip_address(raw_ip)) is expected_disallowed


def test_format_curlopt_resolve_valid_ipv4_and_ipv6() -> None:
    val = format_curlopt_resolve(
        "github.com",
        443,
        ["140.82.121.4", "2606:2800:220:1:248:1893:25c8:1946", "140.82.121.4"],
    )
    assert not val.startswith("+"), "Leading '+' creates expiring libcurl DNS entry"
    assert val == "github.com:443:140.82.121.4,2606:2800:220:1:248:1893:25c8:1946"


@pytest.mark.parametrize(
    "host,port,ips",
    [
        ("github.com", 443, ["140.82.121.4", "127.0.0.1"]),  # Mixed safe + unsafe
        ("github.com", 443, ["169.254.169.254"]),
        ("github.com", 443, ["::ffff:127.0.0.1"]),
        ("github.com", 443, []),
        ("github.com", 8443, ["140.82.121.4"]),
        ("github.com:443", 443, ["140.82.121.4"]),
        ("+github.com", 443, ["140.82.121.4"]),
        ("github.com,evil.com", 443, ["140.82.121.4"]),
        ("github.com", 443, ["not-an-ip"]),
    ],
)
def test_format_curlopt_resolve_fails_closed(
    host: str, port: int, ips: list[str]
) -> None:
    with pytest.raises(ValidationError):
        format_curlopt_resolve(host, port, ips)


def test_verify_host_public_dns_rejects_mixed_safe_and_private() -> None:
    fake_infos = [
        (2, 1, 6, "", ("140.82.121.4", 443)),
        (2, 1, 6, "", ("10.0.0.2", 443)),
    ]
    with (
        patch("socket.getaddrinfo", return_value=fake_infos),
        pytest.raises(ValidationError, match="disallowed non-public"),
    ):
        verify_host_public_dns("github.com")


def test_base_git_config_enforces_pinning_tls_no_redirects_no_proxy() -> None:
    args = _base_git_config_args(
        allow_file_protocol=False,
        curlopt_resolve="github.com:443:140.82.121.4",
    )
    joined = " ".join(args)
    assert "protocol.allow=never" in joined
    assert "protocol.https.allow=always" in joined
    assert "http.followRedirects=false" in joined
    assert "http.sslVerify=true" in joined
    assert "http.proxy=" in joined
    assert "https.proxy=" in joined
    assert "credential.helper=" in joined
    assert "http.curloptResolve=github.com:443:140.82.121.4" in joined
    assert "http.curloptResolve=+" not in joined


def test_acquire_bare_repo_pins_dns_and_blocks_rebinding_before_subprocess(
    tmp_path: Path,
) -> None:
    origin = ValidatedOrigin(
        origin_kind="https_allowlisted",
        normalized_url="https://github.com/pytest-dev/pluggy",
        default_license_id="MIT",
        hostname="github.com",
    )
    ref = ValidatedRef(raw="0" * 40, is_exact_sha=True)

    # DNS returning private IP must fail BEFORE spawning git
    with patch("subprocess.run") as mock_run, pytest.raises(ValidationError):
        acquire_bare_repo(
            tmp_path / "bare1",
            origin,
            ref,
            pin_dns=True,
            dns_resolver=lambda _h: ["127.0.0.1"],
        )
        mock_run.assert_not_called()

    # Valid public DNS must inject http.curloptResolve into the fetch command
    captured_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        captured_cmds.append(cmd)
        if "rev-parse" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=("0" * 40 + "\n").encode())
        if "cat-file" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=b"commit\n")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"")

    with patch("subprocess.run", side_effect=fake_run):
        sha = acquire_bare_repo(
            tmp_path / "bare2",
            origin,
            ref,
            pin_dns=True,
            dns_resolver=lambda _h: ["140.82.121.4"],
        )
    assert sha == "0" * 40
    fetch_cmd = next(c for c in captured_cmds if "fetch" in c)
    assert "http.curloptResolve=github.com:443:140.82.121.4" in fetch_cmd
    assert "http.sslVerify=true" in fetch_cmd
    assert "http.followRedirects=false" in fetch_cmd


def test_build_https_pin_value_skips_local_fixture() -> None:
    fx = ValidatedOrigin(
        origin_kind="local_fixture",
        normalized_url="fixture://stratum-fixture-py",
        default_license_id="Apache-2.0",
    )
    assert build_https_pin_value(fx, pin_dns=True) is None
