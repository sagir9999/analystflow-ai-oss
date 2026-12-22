"""Tenant-scoped SQLAlchemy repository for Phase 4.8 workflows, preprocessing, and G2."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from analystflow.repositories.preprocessing_models import (
    ApprovalDecisionModel,
    ApprovalInvalidationModel,
    ApprovalPolicyVersionModel,
    ApprovalRequestModel,
    AuditEventModel,
    IdempotencyRecordModel,
    TransformationExecutionModel,
    TransformationProposalModel,
    WorkflowModel,
)


class PreprocessingRepository:
    """Strict workspace/project-scoped data access layer for preprocessing and governance."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # --- Workflows ---
    def add_workflow(self, model: WorkflowModel) -> None:
        self._session.add(model)
        self._session.flush()

    def get_workflow_by_id_and_scope(
        self, *, workflow_id: str, workspace_id: str
    ) -> WorkflowModel | None:
        stmt = select(WorkflowModel).where(
            WorkflowModel.id == workflow_id,
            WorkflowModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def list_workflows_for_project(
        self,
        *,
        workspace_id: str,
        project_id: str,
        limit: int,
        after_created_at: datetime | None = None,
        after_id: str | None = None,
    ) -> list[WorkflowModel]:
        stmt = select(WorkflowModel).where(
            WorkflowModel.workspace_id == workspace_id,
            WorkflowModel.project_id == project_id,
        )
        if after_created_at is not None and after_id is not None:
            stmt = stmt.where(
                or_(
                    WorkflowModel.created_at < after_created_at,
                    and_(
                        WorkflowModel.created_at == after_created_at,
                        WorkflowModel.id < after_id,
                    ),
                )
            )
        stmt = stmt.order_by(WorkflowModel.created_at.desc(), WorkflowModel.id.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    # --- Policy versions ---
    def get_active_policy(self, policy_key: str) -> ApprovalPolicyVersionModel | None:
        stmt = (
            select(ApprovalPolicyVersionModel)
            .where(
                ApprovalPolicyVersionModel.policy_key == policy_key,
                ApprovalPolicyVersionModel.is_active.is_(True),
            )
            .order_by(ApprovalPolicyVersionModel.version_number.desc())
        )
        return self._session.scalars(stmt).first()

    def add_policy_version(self, model: ApprovalPolicyVersionModel) -> None:
        self._session.add(model)
        self._session.flush()

    # --- Proposals ---
    def add_proposal(self, model: TransformationProposalModel) -> None:
        self._session.add(model)
        self._session.flush()

    def get_proposal_by_id_and_scope(
        self, *, proposal_id: str, workspace_id: str
    ) -> TransformationProposalModel | None:
        stmt = select(TransformationProposalModel).where(
            TransformationProposalModel.id == proposal_id,
            TransformationProposalModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def list_proposals_for_workflow(
        self, *, workflow_id: str, workspace_id: str
    ) -> list[TransformationProposalModel]:
        stmt = (
            select(TransformationProposalModel)
            .where(
                TransformationProposalModel.workflow_id == workflow_id,
                TransformationProposalModel.workspace_id == workspace_id,
            )
            .order_by(
                TransformationProposalModel.created_at.desc(),
                TransformationProposalModel.proposal_version.desc(),
            )
        )
        return list(self._session.scalars(stmt).all())

    def list_proposals_for_dataset(
        self, *, dataset_id: str, workspace_id: str
    ) -> list[TransformationProposalModel]:
        stmt = (
            select(TransformationProposalModel)
            .where(
                TransformationProposalModel.dataset_id == dataset_id,
                TransformationProposalModel.workspace_id == workspace_id,
            )
            .order_by(
                TransformationProposalModel.created_at.desc(),
                TransformationProposalModel.proposal_version.desc(),
            )
        )
        return list(self._session.scalars(stmt).all())

    # --- Approval Requests / Decisions / Invalidations ---
    def add_approval_request(self, model: ApprovalRequestModel) -> None:
        self._session.add(model)
        self._session.flush()

    def get_approval_request_by_id_and_scope(
        self, *, request_id: str, workspace_id: str
    ) -> ApprovalRequestModel | None:
        stmt = select(ApprovalRequestModel).where(
            ApprovalRequestModel.id == request_id,
            ApprovalRequestModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def list_approval_requests_for_workspace(
        self, *, workspace_id: str
    ) -> list[ApprovalRequestModel]:
        stmt = (
            select(ApprovalRequestModel)
            .where(ApprovalRequestModel.workspace_id == workspace_id)
            .order_by(ApprovalRequestModel.created_at.desc(), ApprovalRequestModel.id.desc())
        )
        return list(self._session.scalars(stmt).all())

    def list_approval_requests_for_target(
        self, *, target_type: str, target_id: str, workspace_id: str
    ) -> list[ApprovalRequestModel]:
        stmt = (
            select(ApprovalRequestModel)
            .where(
                ApprovalRequestModel.target_type == target_type,
                ApprovalRequestModel.target_id == target_id,
                ApprovalRequestModel.workspace_id == workspace_id,
            )
            .order_by(ApprovalRequestModel.created_at.desc())
        )
        return list(self._session.scalars(stmt).all())

    def get_latest_approved_request_for_proposal(
        self, *, proposal_id: str, workspace_id: str
    ) -> ApprovalRequestModel | None:
        stmt = (
            select(ApprovalRequestModel)
            .where(
                ApprovalRequestModel.target_type == "transformation_proposal",
                ApprovalRequestModel.target_id == proposal_id,
                ApprovalRequestModel.workspace_id == workspace_id,
                ApprovalRequestModel.gate == "G2",
                ApprovalRequestModel.status == "approved",
            )
            .order_by(ApprovalRequestModel.created_at.desc())
        )
        return self._session.scalars(stmt).first()

    def add_approval_decision(self, model: ApprovalDecisionModel) -> None:
        self._session.add(model)
        self._session.flush()

    def list_decisions_for_request(
        self, *, request_id: str, workspace_id: str
    ) -> list[ApprovalDecisionModel]:
        stmt = (
            select(ApprovalDecisionModel)
            .where(
                ApprovalDecisionModel.approval_request_id == request_id,
                ApprovalDecisionModel.workspace_id == workspace_id,
            )
            .order_by(ApprovalDecisionModel.created_at.asc(), ApprovalDecisionModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def get_approve_decision_for_request(
        self, *, request_id: str, workspace_id: str
    ) -> ApprovalDecisionModel | None:
        stmt = select(ApprovalDecisionModel).where(
            ApprovalDecisionModel.approval_request_id == request_id,
            ApprovalDecisionModel.workspace_id == workspace_id,
            ApprovalDecisionModel.decision == "approve",
        )
        return self._session.scalars(stmt).first()

    def add_approval_invalidation(self, model: ApprovalInvalidationModel) -> None:
        self._session.add(model)
        self._session.flush()

    def list_invalidations_for_request(
        self, *, request_id: str, workspace_id: str
    ) -> list[ApprovalInvalidationModel]:
        stmt = (
            select(ApprovalInvalidationModel)
            .where(
                ApprovalInvalidationModel.approval_request_id == request_id,
                ApprovalInvalidationModel.workspace_id == workspace_id,
            )
            .order_by(
                ApprovalInvalidationModel.created_at.asc(),
                ApprovalInvalidationModel.id.asc(),
            )
        )
        return list(self._session.scalars(stmt).all())

    # --- Executions ---
    def add_execution(self, model: TransformationExecutionModel) -> None:
        self._session.add(model)
        self._session.flush()

    def get_execution_by_proposal_and_scope(
        self, *, proposal_id: str, workspace_id: str
    ) -> TransformationExecutionModel | None:
        stmt = select(TransformationExecutionModel).where(
            TransformationExecutionModel.proposal_id == proposal_id,
            TransformationExecutionModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def get_execution_by_job_and_scope(
        self, *, job_id: str, workspace_id: str
    ) -> TransformationExecutionModel | None:
        stmt = select(TransformationExecutionModel).where(
            TransformationExecutionModel.job_id == job_id,
            TransformationExecutionModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    # --- Idempotency ---
    def get_idempotency_record(
        self,
        *,
        actor_user_id: str,
        operation: str,
        target_id: str,
        idempotency_key: str,
    ) -> IdempotencyRecordModel | None:
        stmt = select(IdempotencyRecordModel).where(
            IdempotencyRecordModel.actor_user_id == actor_user_id,
            IdempotencyRecordModel.operation == operation,
            IdempotencyRecordModel.target_id == target_id,
            IdempotencyRecordModel.idempotency_key == idempotency_key,
        )
        return self._session.scalars(stmt).first()

    def add_idempotency_record(self, model: IdempotencyRecordModel) -> None:
        self._session.add(model)
        self._session.flush()

    # --- Audit ---
    def add_audit_event(self, model: AuditEventModel) -> None:
        self._session.add(model)
        self._session.flush()

    def list_audit_events_for_project(
        self, *, workspace_id: str, project_id: str, limit: int = 100
    ) -> list[AuditEventModel]:
        stmt = (
            select(AuditEventModel)
            .where(
                AuditEventModel.workspace_id == workspace_id,
                AuditEventModel.project_id == project_id,
            )
            .order_by(AuditEventModel.created_at.desc(), AuditEventModel.id.desc())
            .limit(limit)
        )
        return list(self._session.scalars(stmt).all())
