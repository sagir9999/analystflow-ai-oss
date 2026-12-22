"""Persistence repository for Phase 4.11 analytical plans, executions, results, and validation."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from analystflow.repositories.analytical_models import (
    AnalyticalPlanModel,
    AnalyticalResultModel,
    PlanStepModel,
    PlanVersionModel,
    ToolExecutionModel,
    ValidationCheckModel,
    ValidationReportModel,
)


class AnalyticalRepository:
    """Strictly tenant-scoped persistence operations for analytical plans and results."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add_plan(self, model: AnalyticalPlanModel) -> None:
        self._session.add(model)

    def add_plan_version(self, model: PlanVersionModel) -> None:
        self._session.add(model)

    def add_plan_step(self, model: PlanStepModel) -> None:
        self._session.add(model)

    def add_tool_execution(self, model: ToolExecutionModel) -> None:
        self._session.add(model)

    def add_result(self, model: AnalyticalResultModel) -> None:
        self._session.add(model)

    def add_validation_report(self, model: ValidationReportModel) -> None:
        self._session.add(model)

    def add_validation_check(self, model: ValidationCheckModel) -> None:
        self._session.add(model)

    def get_plan_by_id_and_scope(
        self, *, plan_id: str, workspace_id: str
    ) -> AnalyticalPlanModel | None:
        stmt = select(AnalyticalPlanModel).where(
            AnalyticalPlanModel.id == plan_id,
            AnalyticalPlanModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def list_project_plans(
        self, *, project_id: str, workspace_id: str, limit: int = 50
    ) -> list[AnalyticalPlanModel]:
        stmt = (
            select(AnalyticalPlanModel)
            .where(
                AnalyticalPlanModel.project_id == project_id,
                AnalyticalPlanModel.workspace_id == workspace_id,
            )
            .order_by(AnalyticalPlanModel.created_at.desc(), AnalyticalPlanModel.id.desc())
            .limit(limit + 1)
        )
        return list(self._session.scalars(stmt).all())

    def get_plan_version_by_id_and_scope(
        self, *, plan_version_id: str, workspace_id: str
    ) -> PlanVersionModel | None:
        stmt = select(PlanVersionModel).where(
            PlanVersionModel.id == plan_version_id,
            PlanVersionModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def list_plan_versions(self, *, plan_id: str, workspace_id: str) -> list[PlanVersionModel]:
        stmt = (
            select(PlanVersionModel)
            .where(
                PlanVersionModel.analytical_plan_id == plan_id,
                PlanVersionModel.workspace_id == workspace_id,
            )
            .order_by(PlanVersionModel.version_number.desc())
        )
        return list(self._session.scalars(stmt).all())

    def list_plan_versions_for_dataset_versions(
        self, *, dataset_version_ids: set[str], workspace_id: str
    ) -> list[PlanVersionModel]:
        if not dataset_version_ids:
            return []
        stmt = (
            select(PlanVersionModel)
            .where(
                PlanVersionModel.workspace_id == workspace_id,
                PlanVersionModel.dataset_version_id.in_(dataset_version_ids),
            )
            .order_by(PlanVersionModel.created_at.asc(), PlanVersionModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def count_tool_executions_for_dataset_versions(
        self, *, dataset_version_ids: set[str], workspace_id: str
    ) -> int:
        if not dataset_version_ids:
            return 0
        stmt = select(func.count(ToolExecutionModel.id)).where(
            ToolExecutionModel.workspace_id == workspace_id,
            ToolExecutionModel.dataset_version_id.in_(dataset_version_ids),
        )
        return int(self._session.scalar(stmt) or 0)

    def count_results_for_dataset_versions(
        self, *, dataset_version_ids: set[str], workspace_id: str
    ) -> int:
        if not dataset_version_ids:
            return 0
        stmt = select(func.count(AnalyticalResultModel.id)).where(
            AnalyticalResultModel.workspace_id == workspace_id,
            AnalyticalResultModel.dataset_version_id.in_(dataset_version_ids),
        )
        return int(self._session.scalar(stmt) or 0)

    def list_plan_steps(self, *, plan_version_id: str, workspace_id: str) -> list[PlanStepModel]:
        stmt = (
            select(PlanStepModel)
            .where(
                PlanStepModel.plan_version_id == plan_version_id,
                PlanStepModel.workspace_id == workspace_id,
            )
            .order_by(PlanStepModel.step_order.asc())
        )
        return list(self._session.scalars(stmt).all())

    def list_workflow_tool_executions(
        self, *, workflow_id: str, workspace_id: str
    ) -> list[ToolExecutionModel]:
        stmt = (
            select(ToolExecutionModel)
            .where(
                ToolExecutionModel.workflow_id == workflow_id,
                ToolExecutionModel.workspace_id == workspace_id,
            )
            .order_by(ToolExecutionModel.created_at.asc(), ToolExecutionModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def list_plan_version_tool_executions(
        self, *, plan_version_id: str, workspace_id: str
    ) -> list[ToolExecutionModel]:
        stmt = (
            select(ToolExecutionModel)
            .where(
                ToolExecutionModel.plan_version_id == plan_version_id,
                ToolExecutionModel.workspace_id == workspace_id,
            )
            .order_by(ToolExecutionModel.created_at.asc(), ToolExecutionModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def get_tool_execution_by_id_and_scope(
        self, *, execution_id: str, workspace_id: str
    ) -> ToolExecutionModel | None:
        stmt = select(ToolExecutionModel).where(
            ToolExecutionModel.id == execution_id,
            ToolExecutionModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def get_tool_execution_by_job(
        self, *, job_id: str, workspace_id: str
    ) -> list[ToolExecutionModel]:
        stmt = (
            select(ToolExecutionModel)
            .where(
                ToolExecutionModel.job_id == job_id,
                ToolExecutionModel.workspace_id == workspace_id,
            )
            .order_by(ToolExecutionModel.created_at.asc(), ToolExecutionModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def list_workflow_results(
        self, *, workflow_id: str, workspace_id: str
    ) -> list[AnalyticalResultModel]:
        stmt = (
            select(AnalyticalResultModel)
            .where(
                AnalyticalResultModel.workflow_id == workflow_id,
                AnalyticalResultModel.workspace_id == workspace_id,
            )
            .order_by(AnalyticalResultModel.created_at.asc(), AnalyticalResultModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def get_result_by_id_and_scope(
        self, *, result_id: str, workspace_id: str
    ) -> AnalyticalResultModel | None:
        stmt = select(AnalyticalResultModel).where(
            AnalyticalResultModel.id == result_id,
            AnalyticalResultModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def list_workflow_validation_reports(
        self, *, workflow_id: str, workspace_id: str
    ) -> list[ValidationReportModel]:
        stmt = (
            select(ValidationReportModel)
            .where(
                ValidationReportModel.workflow_id == workflow_id,
                ValidationReportModel.workspace_id == workspace_id,
            )
            .order_by(ValidationReportModel.created_at.asc(), ValidationReportModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def get_validation_report_by_id_and_scope(
        self, *, report_id: str, workspace_id: str
    ) -> ValidationReportModel | None:
        stmt = select(ValidationReportModel).where(
            ValidationReportModel.id == report_id,
            ValidationReportModel.workspace_id == workspace_id,
        )
        return self._session.scalars(stmt).first()

    def list_validation_checks(self, *, report_id: str) -> list[ValidationCheckModel]:
        stmt = (
            select(ValidationCheckModel)
            .where(ValidationCheckModel.validation_report_id == report_id)
            .order_by(ValidationCheckModel.created_at.asc(), ValidationCheckModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())
