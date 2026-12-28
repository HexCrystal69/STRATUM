"""Security tests verifying hardened Git acquisition never executes hooks/symlinks/submodules."""

import os
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

from stratum_core.ingestion.git_reader import acquire_bare_repo, list_tree_entries
from stratum_core.ingestion.policy import ValidatedOrigin, ValidatedRef


def _rm_ro(func: Any, path: str, _exc: Any) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def test_bare_acquisition_skips_symlinks_hooks_and_checks_object_modes(tmp_path: Path) -> None:
    git_bin = shutil.which("git")
    assert git_bin is not None

    src_repo = tmp_path / "hostile_src"
    src_repo.mkdir()
    sentinel = tmp_path / "hook_executed.flag"
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t.local",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t.local",
        "GIT_CONFIG_NOSYSTEM": "1",
    }

    subprocess.run(  # noqa: S603
        [git_bin, "init", "--quiet", "--initial-branch=main"],
        cwd=src_repo,
        env=env,
        check=True,
    )
    # Plant a hostile executable hook inside the source repo (must never execute)
    hook_path = src_repo / ".git" / "hooks" / "post-checkout"
    hook_path.write_text(f"#!/bin/sh\necho pwned > '{sentinel}'\n", encoding="utf-8")

    # Add normal Python file + symlink blob entry (mode 120000 via index)
    (src_repo / "app.py").write_text("def safe() -> int:\n    return 42\n", encoding="utf-8")
    subprocess.run([git_bin, "add", "app.py"], cwd=src_repo, env=env, check=True)  # noqa: S603

    # Create a Git symlink object directly in index (works even on Windows without admin)
    blob_oid = (
        subprocess.run(  # noqa: S603
            [git_bin, "hash-object", "-w", "--stdin"],
            cwd=src_repo,
            env=env,
            input=b"/etc/passwd",
            capture_output=True,
            check=True,
        )
        .stdout.decode("ascii")
        .strip()
    )
    subprocess.run(  # noqa: S603
        [git_bin, "update-index", "--add", "--cacheinfo", f"120000,{blob_oid},escape_link.py"],
        cwd=src_repo,
        env=env,
        check=True,
    )
    subprocess.run(  # noqa: S603
        [git_bin, "commit", "--quiet", "-m", "hostile"], cwd=src_repo, env=env, check=True
    )
    sha = (
        subprocess.run(  # noqa: S603
            [git_bin, "rev-parse", "HEAD"],
            cwd=src_repo,
            env=env,
            capture_output=True,
            check=True,
        )
        .stdout.decode("ascii")
        .strip()
    )

    bare_dir = tmp_path / "bare.git"
    try:
        resolved = acquire_bare_repo(
            bare_dir,
            ValidatedOrigin(
                origin_kind="local_fixture",
                normalized_url="fixture://stratum-fixture-py",
                default_license_id="Apache-2.0",
            ),
            ValidatedRef(raw=sha, is_exact_sha=True),
            local_fixture_path=src_repo,
        )
        assert resolved == sha
        assert not sentinel.exists()

        entries = list_tree_entries(bare_dir, resolved)
        modes = {e.raw_path_bytes.decode("utf-8"): e.mode for e in entries}
        assert modes["app.py"] == "100644"
        assert modes["escape_link.py"] == "120000"
    finally:
        shutil.rmtree(bare_dir, onerror=_rm_ro)
        shutil.rmtree(src_repo, onerror=_rm_ro)
