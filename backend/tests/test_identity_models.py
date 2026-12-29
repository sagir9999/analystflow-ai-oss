"""Tests for `users` and `user_identities` ORM models, constraints, and UTC handling."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, StatementError

from analystflow.infrastructure.database import (
    Base,
    create_database_engine,
    create_session_factory,
    session_scope,
    upgrade_database,
)
from analystflow.infrastructure.database.base import UTCDateTime
from analystflow.repositories.identity_models import UserIdentityModel, UserModel

pytestmark = [pytest.mark.integration, pytest.mark.migration]


def test_identity_models_registered_without_domain_scope_creep() -> None:
    """Verify only approved Phase 3.6-4.5 tables exist in shared Base.metadata."""
    registered = set(Base.metadata.tables.keys())
    assert {"users", "user_identities"}.issubset(registered)
    assert registered <= {
        "users",
        "user_identities",
        "workspaces",
        "projects",
        "artifacts",
        "datasets",
        "worksheet_selections",
        "dataset_versions",
        "creation_intents",
        "artifact_references",
        "jobs",
        "job_attempts",
        "dataset_profiles",
        "workflows",
        "approval_policy_versions",
        "transformation_proposals",
        "approval_requests",
        "approval_decisions",
        "approval_invalidations",
        "transformation_executions",
        "idempotency_records",
        "audit_events",
        "analytical_plans",
        "plan_versions",
        "plan_steps",
        "tool_executions",
        "analytical_results",
        "validation_reports",
        "validation_checks",
        "budgets",
        "ai_usage_records",
        "conversations",
        "messages",
        "workflow_steps",
        "objective_versions",
    }


def test_users_and_identities_constraints_fk_and_utc_timestamps(tmp_path: Path) -> None:
    """Verify FK integrity, unique issuer/subject, status check, and UTC SQLite round-trip."""
    db_file = tmp_path / "models.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    upgrade_database(db_url)

    engine = create_database_engine(db_url)
    try:
        factory = create_session_factory(engine)
        user_id = str(uuid.uuid4())
        identity_id = str(uuid.uuid4())
        ist_offset = timezone(timedelta(hours=5, minutes=30))
        created_local = datetime(2026, 12, 8, 18, 0, 0, tzinfo=ist_offset)

        with session_scope(factory) as session:
            user = UserModel(
                id=user_id,
                status="active",
                display_name="Synthetic User One",
                email=None,
                row_version=1,
                created_at=created_local,
                updated_at=created_local,
            )
            identity = UserIdentityModel(
                id=identity_id,
                user_id=user_id,
                issuer="analystflow:test-issuer",
                subject="subject-001",
                auth_method="development_loopback",
                is_primary=True,
                created_at=created_local,
                updated_at=created_local,
            )
            session.add(user)
            session.flush()
            session.add(identity)

        # Duplicate (issuer, subject) must violate unique constraint even for another user.
        other_user_id = str(uuid.uuid4())
        with pytest.raises(IntegrityError), session_scope(factory) as session:
            session.add(
                UserModel(id=other_user_id, status="active", display_name="User Two", row_version=1)
            )
            session.flush()
            session.add(
                UserIdentityModel(
                    id=str(uuid.uuid4()),
                    user_id=other_user_id,
                    issuer="analystflow:test-issuer",
                    subject="subject-001",
                    auth_method="development_loopback",
                    is_primary=True,
                )
            )

        # Orphan user_identity pointing to nonexistent user must violate FK enforcement.
        with pytest.raises(IntegrityError), session_scope(factory) as session:
            session.add(
                UserIdentityModel(
                    id=str(uuid.uuid4()),
                    user_id=str(uuid.uuid4()),
                    issuer="analystflow:test-issuer",
                    subject="subject-orphan",
                    auth_method="development_loopback",
                    is_primary=True,
                )
            )

        # Invalid status violates CHECK constraint.
        with pytest.raises(IntegrityError), session_scope(factory) as session:
            session.add(
                UserModel(
                    id=str(uuid.uuid4()),
                    status="invalid_status",
                    display_name="Bad Status",
                    row_version=1,
                )
            )

        # Naive datetime rejected explicitly by UTCDateTime.
        with (
            pytest.raises(StatementError, match="timezone-aware"),
            session_scope(factory) as session,
        ):
            session.add(
                UserModel(
                    id=str(uuid.uuid4()),
                    status="active",
                    display_name="Naive Time",
                    row_version=1,
                    created_at=datetime(2026, 12, 8, 12, 0, 0),
                )
            )
    finally:
        engine.dispose()

    # Reopening DB confirms persisted UTC-aware timestamp and clean relation.
    reopened = create_database_engine(db_url)
    try:
        reopened_factory = create_session_factory(reopened)
        with session_scope(reopened_factory) as session:
            loaded = session.scalars(select(UserModel).where(UserModel.id == user_id)).one()
            assert loaded.created_at.tzinfo == UTC
            assert loaded.created_at == datetime(2026, 12, 8, 12, 30, 0, tzinfo=UTC)
            assert [ident.subject for ident in loaded.identities] == ["subject-001"]
    finally:
        reopened.dispose()

    # Verify UTCDateTime helper handles None, naive SQLite ISO strings, and invalid types cleanly.
    utc_col = UTCDateTime()
    sqlite_dialect = reopened.dialect
    assert utc_col.process_bind_param(None, sqlite_dialect) is None
    assert utc_col.process_result_value(None, sqlite_dialect) is None
    assert utc_col.process_result_value("2026-12-08T10:00:00", sqlite_dialect) == datetime(
        2026, 12, 8, 10, 0, 0, tzinfo=UTC
    )
    assert utc_col.process_result_value(
        datetime(2026, 12, 8, 10, 0, 0, tzinfo=timezone(timedelta(hours=-4))),
        sqlite_dialect,
    ) == datetime(2026, 12, 8, 14, 0, 0, tzinfo=UTC)
    with pytest.raises(TypeError, match="Unsupported timestamp"):
        utc_col.process_result_value(12345, sqlite_dialect)
