"""Unit tests for Argon2id password hashing, opaque token hashing, CSRF, and rate limiting."""

from stratum_api.auth.passwords import hash_password, verify_password
from stratum_api.auth.rate_limit import LoginRateLimiter
from stratum_api.auth.sessions import hash_token, verify_csrf_token


def test_argon2id_hash_and_verify() -> None:
    pw = "StrongPassphrase!2026"
    digest = hash_password(pw)
    assert pw not in digest
    assert digest.startswith("$argon2id$")
    assert verify_password(digest, pw) is True
    assert verify_password(digest, "wrong-password") is False
    assert verify_password("not-a-valid-hash", pw) is False


def test_token_hash_is_deterministic_sha256_hex() -> None:
    h1 = hash_token("opaque-token-123")
    h2 = hash_token("opaque-token-123")
    h3 = hash_token("opaque-token-124")
    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 64


def test_csrf_constant_time_check() -> None:
    assert verify_csrf_token("abc123", "abc123") is True
    assert verify_csrf_token("abc123", "abc124") is False
    assert verify_csrf_token("abc123", None) is False
    assert verify_csrf_token("abc123", "") is False


def test_login_rate_limiter_blocks_and_resets() -> None:
    limiter = LoginRateLimiter(max_attempts=3, window_seconds=60)
    key = "127.0.0.1:alice"
    assert limiter.is_limited(key) is False
    limiter.record_failure(key)
    limiter.record_failure(key)
    assert limiter.is_limited(key) is False
    limiter.record_failure(key)
    assert limiter.is_limited(key) is True
    limiter.reset(key)
    assert limiter.is_limited(key) is False
