"""Generate the deterministic multi-commit Python fixture repo (stratum-fixture-py).

Matches data/manifests/fixture_spec_v1.yaml with fixed author, committer, and timestamps
so Git commit SHAs are 100% reproducible. Writes actual commit SHAs to
data/manifests/fixture_generated_v1.json (never fabricates hashes).
"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = REPO_ROOT / "data" / "fixtures" / "stratum-fixture-py"
MANIFEST_OUT = REPO_ROOT / "data" / "manifests" / "fixture_generated_v1.json"

FIXED_ENV_BASE = {
    "GIT_AUTHOR_NAME": "STRATUM Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@stratum.local",
    "GIT_COMMITTER_NAME": "STRATUM Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@stratum.local",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "LC_ALL": "C",
}


def _git(args: list[str], cwd: Path, timestamp: str = "2026-01-01T00:00:00+00:00") -> str:
    git_bin = shutil.which("git")
    if not git_bin:
        raise RuntimeError("git executable not found.")
    env = dict(FIXED_ENV_BASE)
    env["GIT_AUTHOR_DATE"] = timestamp
    env["GIT_COMMITTER_DATE"] = timestamp
    if os.name == "nt":
        for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH"):
            if key in os.environ:
                env[key] = os.environ[key]
    else:
        env["PATH"] = os.environ.get("PATH", "/usr/bin:/bin")
    proc = subprocess.run(  # noqa: S603
        [git_bin, "-c", f"core.hooksPath={os.devnull}", "-c", "commit.gpgsign=false", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        check=True,
    )
    return proc.stdout.decode("utf-8").strip()


def _write_text(base: Path, rel: str, text: str) -> str:
    target = base / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = text.encode("utf-8")
    target.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _write_bytes(base: Path, rel: str, data: bytes) -> str:
    target = base / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _remove(base: Path, rel: str) -> None:
    target = base / rel
    if target.exists():
        target.unlink()


def _force_remove_readonly(func: Callable[[str], Any], path: str, _exc: Any) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def generate_fixture(out_dir: Path = FIXTURE_DIR) -> dict[str, object]:
    if out_dir.exists():
        shutil.rmtree(out_dir, onerror=_force_remove_readonly)
    out_dir.mkdir(parents=True, exist_ok=True)

    _git(["init", "--quiet", "--initial-branch=main", "--object-format=sha1"], out_dir)

    commits_meta: list[dict[str, object]] = []

    # C0: Base snapshot
    c0_files = {
        "pkg/__init__.py": '"""STRATUM deterministic fixture package."""\n',
        "pkg/auth/__init__.py": "",
        "pkg/auth/tokens.py": (
            '"""Token lifecycle service."""\n\n\n'
            "class TokenService:\n"
            '    """Manages session tokens."""\n\n'
            "    def __init__(self, secret: str) -> None:\n"
            "        self._value = secret\n\n"
            "    @property\n"
            "    def value(self) -> str:\n"
            "        return self._value\n\n"
            "    @value.setter\n"
            "    def value(self, new_val: str) -> None:\n"
            "        self._value = new_val\n\n"
            "    def validate_token(self, token: str) -> bool:\n"
            "        return bool(token and token.startswith('tok_'))\n\n"
            "    def refresh_token(self, token: str) -> str:\n"
            "        cleaned = token.strip()\n"
            "        if not cleaned:\n"
            "            raise ValueError('empty token')\n"
            "        return f'{cleaned}_refreshed'\n"
        ),
        "pkg/auth/legacy.py": (
            "def old_verify(sig: str) -> bool:\n"
            '    """Legacy verification helper removed in C3."""\n'
            "    return len(sig) == 64\n"
        ),
        "pkg/utils/hash.py": (
            "import hashlib\n\n\n"
            "def digest_bytes(data: bytes, rounds: int = 1) -> str:\n"
            '    """Compute iterative SHA-256 digest (>= 5 AST nodes)."""\n'
            "    cur = data\n"
            "    for _ in range(max(1, rounds)):\n"
            "        cur = hashlib.sha256(cur).digest()\n"
            "    return cur.hex()\n"
        ),
        "pkg/validators.py": (
            "from typing import overload\n\n\n"
            "def make_validator(min_len: int):\n"
            "    def check(text: str) -> bool:\n"
            "        return len(text) >= min_len\n\n"
            "    return check\n\n\n"
            "@overload\n"
            "def parse(raw: str) -> str: ...\n\n\n"
            "def parse(raw: str) -> str:\n"
            "    return raw.strip()\n"
        ),
        "pkg/helpers.py": (
            "def noop_a(x):\n"
            "    return x\n\n\n"
            "def noop_b(x):\n"
            "    return x\n"
        ),
        "pkg/async_io.py": (
            "async def fetch_record(record_id: str) -> dict[str, str]:\n"
            "    return {'id': record_id, 'status': 'ok'}\n"
        ),
    }
    for rel, txt in c0_files.items():
        _write_text(out_dir, rel, txt)
    _git(["add", "-A"], out_dir, "2026-01-01T10:00:00+00:00")
    _git(
        ["commit", "--quiet", "-m", "C0: base fixture snapshot"],
        out_dir,
        "2026-01-01T10:00:00+00:00",
    )
    c0_sha = _git(["rev-parse", "HEAD"], out_dir)
    commits_meta.append({"logical_id": "C0", "commit_sha": c0_sha, "parent_sha": None})

    # C1: Addition + modification + nested helper
    _write_text(
        out_dir,
        "pkg/billing/invoice.py",
        (
            "def compute_total(subtotal: float, tax_rate: float) -> float:\n"
            "    def apply_tax(amount: float) -> float:\n"
            "        return round(amount * (1.0 + tax_rate), 2)\n\n"
            "    return apply_tax(subtotal)\n"
        ),
    )
    _write_text(
        out_dir,
        "pkg/auth/tokens.py",
        c0_files["pkg/auth/tokens.py"].replace(
            "return bool(token and token.startswith('tok_'))",
            "return bool(token and token.startswith('tok_') and len(token) >= 12)",
        ),
    )
    _git(["add", "-A"], out_dir, "2026-01-02T10:00:00+00:00")
    _git(
        ["commit", "--quiet", "-m", "C1: add invoice module and modify validate_token"],
        out_dir,
        "2026-01-02T10:00:00+00:00",
    )
    c1_sha = _git(["rev-parse", "HEAD"], out_dir)
    commits_meta.append({"logical_id": "C1", "commit_sha": c1_sha, "parent_sha": c0_sha})

    # C2: Move digest_bytes + rename refresh_token -> rotate_token
    _remove(out_dir, "pkg/utils/hash.py")
    _write_text(out_dir, "pkg/security/crypto.py", c0_files["pkg/utils/hash.py"])
    _write_text(
        out_dir,
        "pkg/auth/tokens.py",
        c0_files["pkg/auth/tokens.py"]
        .replace(
            "return bool(token and token.startswith('tok_'))",
            "return bool(token and token.startswith('tok_') and len(token) >= 12)",
        )
        .replace("def refresh_token(", "def rotate_token("),
    )
    _git(["add", "-A"], out_dir, "2026-01-03T10:00:00+00:00")
    _git(
        ["commit", "--quiet", "-m", "C2: move digest_bytes and rename refresh_token"],
        out_dir,
        "2026-01-03T10:00:00+00:00",
    )
    c2_sha = _git(["rev-parse", "HEAD"], out_dir)
    commits_meta.append({"logical_id": "C2", "commit_sha": c2_sha, "parent_sha": c1_sha})

    # C3: Deletion of legacy.py + ambiguous helper rename
    _remove(out_dir, "pkg/auth/legacy.py")
    _write_text(
        out_dir,
        "pkg/helpers.py",
        (
            "def stub_x(x):\n"
            "    return x\n\n\n"
            "def stub_y(x):\n"
            "    return x\n"
        ),
    )
    _git(["add", "-A"], out_dir, "2026-01-04T10:00:00+00:00")
    _git(
        ["commit", "--quiet", "-m", "C3: delete old_verify and swap trivial helpers"],
        out_dir,
        "2026-01-04T10:00:00+00:00",
    )
    c3_sha = _git(["rev-parse", "HEAD"], out_dir)
    commits_meta.append({"logical_id": "C3", "commit_sha": c3_sha, "parent_sha": c2_sha})

    # C4: Malformed syntax, binary asset, conditional dup def, LFS pointer, README
    _write_text(
        out_dir,
        "pkg/broken.py",
        (
            "def intact_before() -> int:\n"
            "    return 1\n\n"
            "def broken_sig(x:\n"
            "    return x\n"
        ),
    )
    _write_bytes(out_dir, "pkg/assets/sample.bin", b"\x00\x01\x02\x03STRATUM_BIN\xff\xfe")
    _write_text(
        out_dir,
        "pkg/dup_cond.py",
        (
            "FLAG = True\n"
            "if FLAG:\n"
            "    def choose(x: int) -> int:\n"
            "        return x + 1\n"
            "else:\n"
            "    def choose(x: int) -> int:\n"
            "        return x - 1\n"
        ),
    )
    _write_text(
        out_dir,
        "pkg/lfs_stub.py",
        (
            "version https://git-lfs.github.com/spec/v1\n"
            "oid sha256:0000000000000000000000000000000000000000000000000000000000000000\n"
            "size 1234\n"
        ),
    )
    _write_text(out_dir, "README.md", "# stratum-fixture-py\nSynthetic fixture.\n")
    _git(["add", "-A"], out_dir, "2026-01-05T10:00:00+00:00")
    _git(
        ["commit", "--quiet", "-m", "C4: malformed, binary, conditional dup, lfs stub"],
        out_dir,
        "2026-01-05T10:00:00+00:00",
    )
    c4_sha = _git(["rev-parse", "HEAD"], out_dir)
    commits_meta.append({"logical_id": "C4", "commit_sha": c4_sha, "parent_sha": c3_sha})

    manifest = {
        "fixture_id": "stratum-fixture-py",
        "spec_version": "1.0.0",
        "fixture_path": "data/fixtures/stratum-fixture-py",
        "commits": commits_meta,
    }
    MANIFEST_OUT.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_OUT.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    manifest = generate_fixture()
    print(f"Generated deterministic fixture at {FIXTURE_DIR}")
    for c in manifest["commits"]:  # type: ignore[union-attr]
        print(f"  {c['logical_id']}: {c['commit_sha']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
