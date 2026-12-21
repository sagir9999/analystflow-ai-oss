"""Validated local development CLI launcher (`python -m analystflow`).

Note: This launcher enforces validated loopback settings when invoked through
`python -m analystflow`, but cannot prevent a separate direct `uvicorn --host` CLI override
and does not provide OS-level network isolation.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from typing import Any

import uvicorn

from analystflow.core.config import LOOPBACK_HOSTS, Settings, load_settings
from analystflow.core.logging import configure_logging, get_logger
from analystflow.main import create_app
from analystflow.services.identity_bootstrap import bootstrap_development_identity
from analystflow.services.workspace_bootstrap import bootstrap_development_workspace

_logger = get_logger("analystflow.cli")


def run_dev_server(
    settings: Settings | None = None,
    runner: Callable[..., Any] | None = None,
) -> None:
    """Validate local development policy and launch single-process Uvicorn on loopback."""
    active_settings = settings or load_settings()
    active_settings.validate_startup_policy()

    if active_settings.app_env != "development":
        raise RuntimeError(
            f"Launcher blocked: only app_env='development' is supported, got "
            f"{active_settings.app_env!r}."
        )

    normalized_host = active_settings.backend_host.strip().lower()
    if normalized_host not in LOOPBACK_HOSTS:
        raise RuntimeError(
            f"Launcher blocked: non-loopback host {active_settings.backend_host!r} is forbidden."
        )

    app = create_app(active_settings)
    serve = runner or uvicorn.run
    # Disable Uvicorn access_log and proxy_headers so raw URLs and forged X-Forwarded-* headers
    # cannot bypass structlog redaction or local loopback trust boundaries.
    serve(
        app,
        host=active_settings.backend_host,
        port=active_settings.backend_port,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        log_level="info",
    )


def run_provision_dev_identity(settings: Settings | None = None) -> int:
    """Execute explicit, idempotent development identity provisioning cleanly."""
    configure_logging()
    result = bootstrap_development_identity(settings=settings)
    _logger.info(
        "dev_identity_bootstrap_cli",
        outcome=result.outcome,
        user_id=result.user_id,
        account_status=result.account_status,
    )
    print(
        f"dev_identity outcome={result.outcome} user_id={result.user_id} "
        f"status={result.account_status}"
    )
    return 0


def run_provision_dev_workspace(settings: Settings | None = None) -> int:
    """Execute explicit, idempotent personal workspace provisioning cleanly."""
    configure_logging()
    result = bootstrap_development_workspace(settings=settings)
    _logger.info(
        "dev_workspace_bootstrap_cli",
        outcome=result.outcome,
        workspace_id=result.workspace_id,
        owner_user_id=result.owner_user_id,
        status=result.status,
    )
    print(
        f"dev_workspace outcome={result.outcome} workspace_id={result.workspace_id} "
        f"status={result.status}"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> None:
    """CLI entrypoint for `python -m analystflow`."""
    parser = argparse.ArgumentParser(prog="python -m analystflow")
    parser.add_argument(
        "command",
        nargs="?",
        default="serve",
        choices=("serve", "provision-dev-identity", "provision-dev-workspace"),
        help="Subcommand to execute (defaults to 'serve').",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "provision-dev-identity":
        raise SystemExit(run_provision_dev_identity())
    if args.command == "provision-dev-workspace":
        raise SystemExit(run_provision_dev_workspace())
    run_dev_server()


if __name__ == "__main__":
    main()
