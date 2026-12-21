"""Establish initial Alembic schema version baseline (no domain tables yet).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-08 18:00:00+00:00

Notes:
- This baseline establishes controlled Alembic version tracking (`alembic_version`)
  without prematurely materializing the 36 domain entities or 5 auxiliary entities
  deferred to subsequent Phase 3+/4+ increments.
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Establish schema version 0001_initial_schema baseline."""


def downgrade() -> None:
    """Revert initial schema baseline cleanly."""
