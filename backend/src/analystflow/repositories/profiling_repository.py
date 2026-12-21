"""Parameterized SQLAlchemy repository for durable jobs, attempts, and dataset profiles."""

from __future__ import annotations

from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.orm import Session

from analystflow.repositories.profiling_models import (
    DatasetProfileModel,
    JobAttemptModel,
    JobModel,
)


class ProfilingRepository:
    """Tenant-scoped data access for `jobs`, `job_attempts`, and `dataset_profiles`."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add_job(self, job: JobModel) -> None:
        self._session.add(job)
        self._session.flush()

    def get_job_by_id_and_workspace(self, *, job_id: str, workspace_id: str) -> JobModel | None:
        stmt = select(JobModel).where(
            JobModel.id == job_id,
            JobModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def claim_queued_job(
        self,
        *,
        job_id: str,
        workspace_id: str,
        lease_owner: str,
        lease_expires_at: datetime,
        now: datetime,
    ) -> JobModel | None:
        """Atomically claim a queued job with incremented fencing token."""
        stmt = (
            update(JobModel)
            .where(
                JobModel.id == job_id,
                JobModel.workspace_id == workspace_id,
                JobModel.status == "queued",
                JobModel.attempt_count < JobModel.max_attempts,
            )
            .values(
                status="running",
                fencing_token=JobModel.fencing_token + 1,
                attempt_count=JobModel.attempt_count + 1,
                lease_owner=lease_owner,
                lease_expires_at=lease_expires_at,
                heartbeat_at=now,
                started_at=now,
                row_version=JobModel.row_version + 1,
                updated_at=now,
            )
        )
        result = cast(CursorResult[Any], self._session.execute(stmt))
        if int(result.rowcount or 0) != 1:
            return None
        return self.get_job_by_id_and_workspace(job_id=job_id, workspace_id=workspace_id)

    def add_job_attempt(self, attempt: JobAttemptModel) -> None:
        self._session.add(attempt)
        self._session.flush()

    def get_attempt_by_id(self, *, attempt_id: str, workspace_id: str) -> JobAttemptModel | None:
        stmt = select(JobAttemptModel).where(
            JobAttemptModel.id == attempt_id,
            JobAttemptModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def list_attempts_for_job(self, *, job_id: str, workspace_id: str) -> list[JobAttemptModel]:
        stmt = (
            select(JobAttemptModel)
            .where(
                JobAttemptModel.job_id == job_id,
                JobAttemptModel.workspace_id == workspace_id,
            )
            .order_by(JobAttemptModel.attempt_number.asc(), JobAttemptModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def mark_job_succeeded(
        self,
        *,
        job_id: str,
        workspace_id: str,
        expected_fencing_token: int,
        now: datetime,
    ) -> bool:
        """Complete job atomically only if worker holds matching active fencing token."""
        stmt = (
            update(JobModel)
            .where(
                JobModel.id == job_id,
                JobModel.workspace_id == workspace_id,
                JobModel.status == "running",
                JobModel.fencing_token == expected_fencing_token,
            )
            .values(
                status="succeeded",
                lease_expires_at=None,
                heartbeat_at=now,
                completed_at=now,
                row_version=JobModel.row_version + 1,
                updated_at=now,
            )
        )
        result = cast(CursorResult[Any], self._session.execute(stmt))
        return int(result.rowcount or 0) == 1

    def mark_job_failed(
        self,
        *,
        job_id: str,
        workspace_id: str,
        expected_fencing_token: int,
        error_code: str,
        error_detail: str,
        now: datetime,
    ) -> bool:
        stmt = (
            update(JobModel)
            .where(
                JobModel.id == job_id,
                JobModel.workspace_id == workspace_id,
                JobModel.status == "running",
                JobModel.fencing_token == expected_fencing_token,
            )
            .values(
                status="failed",
                lease_expires_at=None,
                heartbeat_at=now,
                completed_at=now,
                error_code=error_code[:64],
                error_detail=error_detail[:500],
                row_version=JobModel.row_version + 1,
                updated_at=now,
            )
        )
        result = cast(CursorResult[Any], self._session.execute(stmt))
        return int(result.rowcount or 0) == 1

    def get_profile_by_version_and_workspace(
        self, *, dataset_version_id: str, workspace_id: str
    ) -> DatasetProfileModel | None:
        stmt = select(DatasetProfileModel).where(
            DatasetProfileModel.dataset_version_id == dataset_version_id,
            DatasetProfileModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def upsert_profile(self, profile: DatasetProfileModel) -> DatasetProfileModel:
        existing = self.get_profile_by_version_and_workspace(
            dataset_version_id=profile.dataset_version_id,
            workspace_id=profile.workspace_id,
        )
        if existing is None:
            self._session.add(profile)
            self._session.flush()
            return profile

        existing.job_id = profile.job_id
        existing.row_count = profile.row_count
        existing.column_count = profile.column_count
        existing.exact_duplicate_rows = profile.exact_duplicate_rows
        existing.duplicate_row_rate = profile.duplicate_row_rate
        existing.rows_with_missing_count = profile.rows_with_missing_count
        existing.total_missing_cells = profile.total_missing_cells
        existing.constant_column_count = profile.constant_column_count
        existing.empty_column_count = profile.empty_column_count
        existing.potential_pii_column_count = profile.potential_pii_column_count
        existing.quality_status = profile.quality_status
        existing.profile_json = profile.profile_json
        existing.quality_json = profile.quality_json
        existing.computed_at = profile.computed_at
        self._session.flush()
        return existing
