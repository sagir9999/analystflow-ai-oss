"""Repository secret, untracked-file, staged-diff, and hygiene scanner.

Interim complement to dedicated history scanners such as `gitleaks` (which is not
installed locally). Never prints matched secret strings.

Traceability: SEC-CI-01 (NFR-SEC-006, DEV-005).
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_EXACT_NAMES = {".env"}
FORBIDDEN_SUFFIXES = (
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".crt",
    ".db",
    ".sqlite",
    ".sqlite3",
)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_classic_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b")),
    ("github_fine_grained_token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    (
        "openai_or_anthropic_key",
        re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,}\b"),
    ),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{16,}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("db_url_with_password", re.compile(r"postgres(?:ql)?://[^:\s/]+:[^@\s]{6,}@")),
)

PERSONAL_PATH_RE = re.compile(r"(?:C:\\Users\\|/Users/|/home/)[^\s\"'`<>]+")
PERSONAL_PATH_ALLOWLIST = {
    "AGENTS.md",
    "scripts/export_openapi.py",
    "scripts/check_secrets.py",
}
GITIGNORE_REQUIRED_RULES = (".env", ".env.*", "!.env.example", "*.pem", "*.key", "*.db")


def _git_exe() -> str:
    git_exe = shutil.which("git")
    if git_exe is None:
        raise RuntimeError("git executable is required to resolve tracked/untracked files.")
    return git_exe


def get_repo_candidate_files(repo_root: Path) -> list[Path]:
    """Return tracked AND untracked non-ignored files so new files cannot escape scanning."""
    git_exe = _git_exe()
    output = subprocess.check_output(  # noqa: S603
        [git_exe, "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=str(repo_root),
        text=True,
        encoding="utf-8",
    )
    seen: dict[str, Path] = {}
    for line in output.splitlines():
        cleaned = line.strip()
        if cleaned and cleaned not in seen:
            seen[cleaned] = repo_root / cleaned
    return [seen[k] for k in sorted(seen)]


def _scan_text_content(rel: str, name: str, raw: bytes) -> list[str]:
    findings: list[str] = []
    if name in FORBIDDEN_EXACT_NAMES or (name.startswith(".env.") and name != ".env.example"):
        findings.append(f"forbidden_env_file:{rel}")
    if name.endswith(FORBIDDEN_SUFFIXES):
        findings.append(f"forbidden_sensitive_or_db_file:{rel}")
    if b"\x00" in raw:
        return findings

    text = raw.decode("utf-8", errors="replace")
    for line in text.splitlines():
        allow_secret_literal = "gitleaks:allow" in line
        if not allow_secret_literal:
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(f"secret_pattern({label}):{rel}")
        if rel not in PERSONAL_PATH_ALLOWLIST:
            for _match in PERSONAL_PATH_RE.findall(line):
                findings.append(f"personal_path_leak:{rel}")
    return findings


def scan_paths(paths: list[Path], root: Path) -> list[str]:
    """Scan explicit filesystem paths and return findings without leaking matched secrets."""
    findings: list[str] = []
    for file_path in paths:
        if not file_path.is_file():
            continue
        try:
            rel = file_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
        except ValueError:
            rel = file_path.relative_to(root).as_posix()
        findings.extend(_scan_text_content(rel, file_path.name, file_path.read_bytes()))
    return findings


def scan_staged_index(repo_root: Path) -> list[str]:
    """Scan staged Git index entries cleanly before commit."""
    git_exe = _git_exe()
    names_raw = subprocess.check_output(  # noqa: S603
        [git_exe, "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        cwd=str(repo_root),
        text=True,
        encoding="utf-8",
    )
    findings: list[str] = []
    for rel in sorted(line.strip() for line in names_raw.splitlines() if line.strip()):
        blob = subprocess.check_output(  # noqa: S603
            [git_exe, "show", f":{rel}"],
            cwd=str(repo_root),
        )
        findings.extend(_scan_text_content(rel, Path(rel).name, blob))
    return findings


def verify_gitignore_rules(repo_root: Path) -> list[str]:
    """Verify `.gitignore` keeps required secret and local DB exclusions intact."""
    gitignore_path = repo_root / ".gitignore"
    if not gitignore_path.is_file():
        return ["missing_gitignore"]
    lines = {line.strip() for line in gitignore_path.read_text(encoding="utf-8").splitlines()}
    return [
        f"missing_gitignore_rule:{rule}" for rule in GITIGNORE_REQUIRED_RULES if rule not in lines
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scan repository tracked/untracked/staged files for secrets and hygiene issues."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--scan-dir",
        type=Path,
        default=None,
        help="Optional directory to scan instead of repository files.",
    )
    mode.add_argument(
        "--staged",
        action="store_true",
        help="Scan Git staged index contents only.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="Optional Git repository root override (used by isolated tests).",
    )
    args = parser.parse_args(argv)
    target_repo = args.repo_root.resolve()

    if args.scan_dir is not None:
        target_root = args.scan_dir.resolve()
        paths = sorted(p for p in target_root.rglob("*") if p.is_file())
        findings = scan_paths(paths, target_root)
    elif args.staged:
        findings = verify_gitignore_rules(target_repo) + scan_staged_index(target_repo)
    else:
        findings = verify_gitignore_rules(target_repo) + scan_paths(
            get_repo_candidate_files(target_repo), target_repo
        )

    if findings:
        for finding in findings:
            print(f"SECRET_SCAN_FINDING={finding}", file=sys.stderr)
        return 1

    print("SECRET_SCAN_STATUS=clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
