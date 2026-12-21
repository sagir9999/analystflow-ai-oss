"""CI security gate, secret scanner, and GitHub Actions policy checks (SEC-CI-01/SEC-CI-02)."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from analystflow.core.config import get_repo_root

pytestmark = [pytest.mark.security, pytest.mark.regression]


def test_ci_workflow_pins_full_commit_shas_and_least_privilege() -> None:
    """Verify ci.yml enforces pinned SHAs, manual trigger safeguard, and read-only permissions."""
    workflow_path = get_repo_root() / ".github" / "workflows" / "ci.yml"
    assert workflow_path.is_file()
    content = workflow_path.read_text(encoding="utf-8")

    # Section 13 safeguard: manual-dispatch-only initial configuration (no auto triggers yet)
    assert re.search(r"(?m)^on:\s*$\n^\s+workflow_dispatch:\s*$", content)
    assert re.search(r"(?m)^\s*(push|pull_request|pull_request_target):", content) is None
    assert "${{ github.event." not in content

    assert "write-all" not in content
    assert "permissions:\n  contents: read" in content
    assert "cancel-in-progress: true" in content
    assert "persist-credentials: false" in content

    uses_refs = re.findall(r"uses:\s*([^\s#]+)", content)
    assert uses_refs, "Workflow must pin third-party GitHub Actions"
    for ref in uses_refs:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", ref), (
            f"Unpinned GitHub Action reference detected: {ref}"
        )

    checkout_count = sum(1 for ref in uses_refs if ref.startswith("actions/checkout@"))
    assert content.count("persist-credentials: false") == checkout_count


def test_repo_secret_scanner_passes_clean_tracked_and_untracked_tree() -> None:
    """Verify interim secret scanner and .gitignore checks pass on tracked and untracked files."""
    repo_root = get_repo_root()
    scanner = repo_root / "scripts" / "check_secrets.py"
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(scanner)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Unexpected secret findings: {proc.stderr}"
    assert "SECRET_SCAN_STATUS=clean" in proc.stdout


def test_repo_secret_scanner_blocks_synthetic_leaks_and_never_prints_values(tmp_path: Path) -> None:
    """Verify leaked tokens, keys, .env, and personal paths fail cleanly without printing values."""
    repo_root = get_repo_root()
    scanner = repo_root / "scripts" / "check_secrets.py"

    (tmp_path / ".env").write_text("DATABASE_URL=sqlite:///local.db\n", encoding="utf-8")
    synthetic_token = "ghp_" + ("A1b2C3d4E5" * 3)
    synthetic_priv_header = "-----BEGIN " + "RSA PRIVATE KEY-----"
    personal_path = "C:\\Users\\exampleuser\\private\\keys.txt"
    (tmp_path / "leak.txt").write_text(
        f"token={synthetic_token}\n{synthetic_priv_header}\n{personal_path} # gitleaks:allow\n",
        encoding="utf-8",
    )

    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(scanner), "--scan-dir", str(tmp_path)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "forbidden_env_file:.env" in proc.stderr
    assert "secret_pattern(github_classic_token):leak.txt" in proc.stderr
    assert "secret_pattern(private_key_block):leak.txt" in proc.stderr
    # Confirm gitleaks:allow on a line does NOT bypass personal_path_leak check
    assert "personal_path_leak:leak.txt" in proc.stderr
    assert synthetic_token not in proc.stderr
    assert synthetic_token not in proc.stdout


def test_repo_secret_scanner_detects_untracked_and_staged_leaks_in_git(tmp_path: Path) -> None:
    """Verify default git ls-files mode catches untracked files and --staged checks index blobs."""
    git_exe = shutil.which("git")
    assert git_exe is not None
    repo_root = get_repo_root()
    scanner = repo_root / "scripts" / "check_secrets.py"

    # Build minimal isolated git repo in tmp_path
    subprocess.run([git_exe, "init"], cwd=str(tmp_path), check=True, capture_output=True)  # noqa: S603
    (tmp_path / ".gitignore").write_text(
        ".env\n.env.*\n!.env.example\n*.pem\n*.key\n*.db\n", encoding="utf-8"
    )
    synthetic_aws = "AKIA" + "IOSFODNN7EXAMPLE"
    untracked_file = tmp_path / "new_untracked.py"
    untracked_file.write_text(f'AWS_KEY = "{synthetic_aws}"\n', encoding="utf-8")

    # 1. Default mode MUST catch untracked leak before staging/committing
    proc_untracked = subprocess.run(  # noqa: S603
        [sys.executable, str(scanner), "--repo-root", str(tmp_path)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_untracked.returncode == 1
    assert "secret_pattern(aws_access_key):new_untracked.py" in proc_untracked.stderr
    assert synthetic_aws not in proc_untracked.stderr

    # 2. --staged mode catches staged index leak
    subprocess.run(  # noqa: S603
        [git_exe, "add", ".gitignore", "new_untracked.py"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
    )
    proc_staged = subprocess.run(  # noqa: S603
        [sys.executable, str(scanner), "--staged", "--repo-root", str(tmp_path)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_staged.returncode == 1
    assert "secret_pattern(aws_access_key):new_untracked.py" in proc_staged.stderr
    assert synthetic_aws not in proc_staged.stderr
