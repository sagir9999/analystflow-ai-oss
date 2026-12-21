"""Deterministic OpenAPI contract exporter and parity checker (no DB mutation)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import SecretStr

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from analystflow.core.config import Settings  # noqa: E402
from analystflow.main import create_app  # noqa: E402

DEFAULT_SNAPSHOT = REPO_ROOT / "contracts" / "openapi.foundation.json"
FORBIDDEN_FRAGMENTS = ("C:\\Users\\", "/Users/", "/home/", "SecretStr", "dev_secret")


def build_deterministic_openapi_text() -> str:
    """Export sorted, normalized JSON OpenAPI schema using memory-only test settings."""
    settings = Settings(app_env="test", database_url=SecretStr("sqlite:///:memory:"))
    app = create_app(settings)
    schema = app.openapi()
    rendered = json.dumps(schema, sort_keys=True, indent=2) + "\n"
    for fragment in FORBIDDEN_FRAGMENTS:
        if fragment in rendered:
            raise RuntimeError(f"Unexpected local path or sensitive marker in OpenAPI: {fragment}")
    return rendered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export or verify AnalystFlow AI OpenAPI contract."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="Write deterministic snapshot to disk.")
    mode.add_argument(
        "--check", action="store_true", help="Verify snapshot matches backend OpenAPI."
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_SNAPSHOT,
        help="Target OpenAPI JSON snapshot path.",
    )
    args = parser.parse_args(argv)
    target: Path = args.snapshot.resolve()

    rendered = build_deterministic_openapi_text()
    if args.write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"OPENAPI_WRITTEN={target}")
        return 0

    if not target.exists():
        print(f"OPENAPI_SNAPSHOT_MISSING={target}", file=sys.stderr)
        return 1

    existing = target.read_text(encoding="utf-8")
    if existing != rendered:
        print(
            f"OPENAPI_CONTRACT_DRIFT=detected snapshot={target}",
            file=sys.stderr,
        )
        return 1

    parsed = json.loads(rendered)
    print(f"OPENAPI_CONTRACT_PARITY=ok paths={len(parsed.get('paths', {}))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
