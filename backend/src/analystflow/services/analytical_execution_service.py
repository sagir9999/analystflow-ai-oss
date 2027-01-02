"""Application service for Phase 4.11 analytical plans, G1 approvals, execution, and results.

Design & security guarantees:
- Manual governed plans only (zero AI generation or LangGraph orchestration).
- Exposes all 24 Core MVP analytical tools for manual plans while keeping all 32 Conditional V1
  tools disabled and `build_default_analytical_registry()` frozen at 0 enabled AI tools.
- Validates strict typed parameters, unique step keys, DAG dependencies, and cycle freedom.
- Binds Gate G1 approvals to exact immutable `plan_version`, `dataset_version_id`,
  `dataset_sha256`, `policy_version_id`, ordered steps, and RFC 8785 JCS `canonical_hash`.
- Option A execution: G1 `approve` atomically enqueues one `execute_analytical_plan` job
  (`max_attempts=1`, no silent retry) plus one `tool_executions` row per step.
- Worker revalidates approval, canonical hash, immutable artifact SHA-256, and job fencing token
  before persisting results.
- Results are ALWAYS persisted as `pending_gate` or `blocked` (never `approved`); Gate G3 review
  of downstream insights/reports/passports is deferred to a later phase.
- Never logs raw dataset cell values or sensitive numerical result payloads.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from analystflow.analytical.canonical_jcs import (
    CanonicalSerializationError,
    compute_canonical_proposal_hash,
    compute_request_fingerprint,
)
from analystflow.analytical.catalog import PLANNED_ANALYTICAL_CATALOG
from analystflow.analytical.contracts import ExecutionResult, ReleaseScope
from analystflow.analytical.engine import (
    DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    MANUAL_ENABLED_ANALYTICAL_TOOL_IDS,
    PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS,
    PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS,
    PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS,
    PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS,
    PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS,
    execute_internal_analytical_tool,
    is_manual_analytical_tool,
)
from analystflow.analytical.engine.parameters import ALL_MANUAL_TOOL_PARAM_MODELS
from analystflow.core.config import Settings, get_repo_root
from analystflow.core.errors import (
    AppError,
    ArtifactIntegrityError,
    AuthorizationDeniedError,
    DatasetValidationError,
    IdempotencyConflictError,
    ResourceNotFoundError,
    StaleApprovalError,
    StaleVersionConflictError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.analytical_plans import (
    AnalyticalPlanCreateRequest,
    AnalyticalPlanDetailRead,
    AnalyticalPlanListResponse,
    AnalyticalPlanRead,
    AnalyticalPlanRevisionRequest,
    AnalyticalPlanStatus,
    AnalyticalResultListResponse,
    AnalyticalResultMethodologyRead,
    AnalyticalResultRead,
    AnalyticalToolListResponse,
    AnalyticalToolRead,
    AnalyticalToolSchemaRead,
    PlanSourceMode,
    PlanStepInput,
    PlanStepListResponse,
    PlanStepRead,
    PlanVersionListResponse,
    PlanVersionRead,
    PlanVersionStatus,
    ResultGovernanceStatus,
    ToolExecutionListResponse,
    ToolExecutionRead,
    ToolExecutionStatus,
    ValidationCheckListResponse,
    ValidationCheckRead,
    ValidationReportListResponse,
    ValidationReportRead,
)
from analystflow.domain.identity import AuthenticatedUser, Permission, ResourceOwnershipContext
from analystflow.domain.preprocessing import (
    ApprovalRequestRead,
    ApprovalRequestStatus,
    ReviewRequestCreatePayload,
)
from analystflow.infrastructure.database.session import immediate_write_session_scope, session_scope
from analystflow.repositories.analytical_models import (
    AnalyticalPlanModel,
    AnalyticalResultModel,
    PlanStepModel,
    PlanVersionModel,
    ToolExecutionModel,
    ValidationCheckModel,
    ValidationReportModel,
)
from analystflow.repositories.analytical_repository import AnalyticalRepository
from analystflow.repositories.preprocessing_models import (
    ApprovalInvalidationModel,
    ApprovalPolicyVersionModel,
    ApprovalRequestModel,
    AuditEventModel,
    IdempotencyRecordModel,
)
from analystflow.repositories.preprocessing_repository import PreprocessingRepository
from analystflow.repositories.profiling_models import JobAttemptModel
from analystflow.repositories.profiling_repository import ProfilingRepository
from analystflow.repositories.storage_metadata_repository import StorageMetadataRepository
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.repositories.workspace_project_repository import (
    ProjectRepository,
    WorkspaceRepository,
)
from analystflow.services.authorization import require_authorized
from analystflow.storage.contracts import StorageScope
from analystflow.storage.local_adapter import LocalFilesystemStorageAdapter

_logger = get_logger("analystflow.analytical_execution")

_G1_POLICY_KEY = "g1_analytical_plan_policy"
_G1_POLICY_RULES: dict[str, Any] = {
    "policy_name": "core_mvp_mandatory_g1_pre_execution",
    "g1_required_before_execution": True,
    "allow_ai_self_approval": False,
    "allow_timeout_auto_approval": False,
    "conditional_v1_tools_enabled": False,
    "g3_deferred_results_pending_gate_only": True,
}
_INTERPRETATION_DISCLAIMER = (
    "Results represent deterministic computations on the referenced immutable dataset version. "
    "Observed summaries and statistical associations do not establish causation. "
    "Governance status remains 'pending_gate' (or 'blocked' on critical failure) and is NOT an "
    "approved Gate G3 insight, report, or Analysis Passport."
)
_LEASE_SECONDS = 300
_IDEMPOTENCY_TTL_HOURS = 24
_PLAN_TIMEOUT_SECONDS = 120.0
_MAX_AGGREGATE_OUTPUT_BYTES = 16 * 1024 * 1024
_CATALOG_BY_ID = {desc.tool_id: desc for desc in PLANNED_ANALYTICAL_CATALOG}


def _compute_result_sha256(
    *,
    tool_id: str,
    tool_version: str,
    dataset_sha256: str,
    values: dict[str, Any],
    units: dict[str, str],
    undefined_explanations: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    governance_status: str,
) -> str:
    digest_src = json.dumps(
        {
            "tool_id": tool_id,
            "tool_version": tool_version,
            "dataset_sha256": dataset_sha256.lower(),
            "values": values,
            "units": units,
            "undefined_explanations": undefined_explanations,
            "warnings": warnings,
            "governance_status": governance_status,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(digest_src.encode("utf-8")).hexdigest()


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _validate_uuid(value: str, field_name: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise ValidationAppError(f"Invalid UUID for {field_name}.") from exc


def _validate_idempotency_key(raw: str | None) -> str:
    if raw is None or not raw.strip():
        raise ValidationAppError(
            "Idempotency-Key header is required for this consequential operation.",
            code="IDEMPOTENCY_KEY_REQUIRED",
        )
    key = raw.strip()
    if len(key) > 128:
        raise ValidationAppError("Idempotency-Key header exceeds 128 characters.")
    return key


def _resolve_active_owned_workspace(
    session: Session,
    current_user: AuthenticatedUser,
    permission: Permission,
) -> WorkspaceModel:
    workspace = WorkspaceRepository(session).get_personal_workspace_for_owner(current_user.user_id)
    if workspace is None or workspace.status != "active":
        require_authorized(
            current_user,
            permission,
            ownership=ResourceOwnershipContext(owner_user_id=None),
        )
        raise AuthorizationDeniedError("No active personal workspace is available.")
    require_authorized(
        current_user,
        permission,
        ownership=ResourceOwnershipContext(
            owner_user_id=workspace.owner_user_id,
            workspace_id=workspace.id,
            require_workspace_match=True,
        ),
    )
    return workspace


def _verify_project_ownership(
    session: Session,
    current_user: AuthenticatedUser,
    workspace: WorkspaceModel,
    project_id: str,
) -> ProjectModel:
    project = ProjectRepository(session).get_by_id_and_workspace(
        project_id=project_id, workspace_id=workspace.id
    )
    if project is None:
        raise ResourceNotFoundError("Project was not found.")
    require_authorized(
        current_user,
        Permission.PROJECT_READ,
        ownership=ResourceOwnershipContext(
            owner_user_id=workspace.owner_user_id,
            workspace_id=project.workspace_id,
            require_workspace_match=True,
        ),
    )
    return project


def _ensure_active_g1_policy(
    repo: PreprocessingRepository, now: datetime
) -> ApprovalPolicyVersionModel:
    policy = repo.get_active_policy(_G1_POLICY_KEY)
    if policy is not None:
        return policy
    policy = ApprovalPolicyVersionModel(
        id=str(uuid.uuid4()),
        policy_key=_G1_POLICY_KEY,
        version_number=1,
        rules_json=json.dumps(_G1_POLICY_RULES, sort_keys=True),
        is_active=True,
        created_at=now,
    )
    repo.add_policy_version(policy)
    return policy


def _validate_and_order_steps(
    steps: tuple[PlanStepInput, ...],
) -> list[dict[str, Any]]:
    """Validate Core MVP allowlist, typed params, unique keys, and DAG acyclicity."""
    seen_keys: set[str] = set()
    by_key: dict[str, PlanStepInput] = {}
    normalized_params: dict[str, dict[str, Any]] = {}
    tool_versions: dict[str, str] = {}

    for step in steps:
        if step.step_key in seen_keys:
            raise ValidationAppError(
                f"Duplicate step_key '{step.step_key}' in analytical plan.",
                code="INVALID_PLAN_STEPS",
            )
        seen_keys.add(step.step_key)
        if not is_manual_analytical_tool(step.tool_id):
            raise ValidationAppError(
                f"Tool '{step.tool_id}' is disabled or outside approved manual analytical scope.",
                code="TOOL_NOT_AVAILABLE",
            )
        descriptor = _CATALOG_BY_ID.get(step.tool_id)
        if descriptor is None or (
            descriptor.release_scope != ReleaseScope.CORE_MVP
            and step.tool_id not in PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS
            and step.tool_id not in PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS
            and step.tool_id not in PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS
            and step.tool_id not in PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS
            and step.tool_id not in PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS
        ):
            raise ValidationAppError(
                f"Tool '{step.tool_id}' is not authorized for manual execution.",
                code="TOOL_NOT_AVAILABLE",
            )
        param_model = ALL_MANUAL_TOOL_PARAM_MODELS[step.tool_id]
        try:
            validated = param_model.model_validate(step.parameters)
        except ValidationError as exc:
            raise ValidationAppError(
                f"Invalid parameters for tool '{step.tool_id}' at step '{step.step_key}'.",
                code="INVALID_TOOL_PARAMETERS",
            ) from exc
        by_key[step.step_key] = step
        normalized_params[step.step_key] = validated.model_dump(mode="json")
        tool_versions[step.step_key] = descriptor.version

    # Kahn's topological sort for deterministic order and cycle rejection.
    in_degree: dict[str, int] = {k: 0 for k in by_key}
    dependents: dict[str, list[str]] = {k: [] for k in by_key}
    for key, step in by_key.items():
        unique_deps = list(dict.fromkeys(step.depends_on_step_keys))
        for dep in unique_deps:
            if dep == key:
                raise ValidationAppError(
                    f"Step '{key}' cannot depend on itself.",
                    code="PLAN_DEPENDENCY_CYCLE",
                )
            if dep not in by_key:
                raise ValidationAppError(
                    f"Step '{key}' references unknown dependency '{dep}'.",
                    code="INVALID_PLAN_STEPS",
                )
            dependents[dep].append(key)
            in_degree[key] += 1

    queue: deque[str] = deque(sorted(k for k, deg in in_degree.items() if deg == 0))
    ordered_keys: list[str] = []
    while queue:
        cur = queue.popleft()
        ordered_keys.append(cur)
        for nxt in sorted(dependents[cur]):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if len(ordered_keys) != len(by_key):
        raise ValidationAppError(
            "Analytical plan step dependencies contain a cycle.",
            code="PLAN_DEPENDENCY_CYCLE",
        )

    ordered_steps: list[dict[str, Any]] = []
    for idx, key in enumerate(ordered_keys, start=1):
        step = by_key[key]
        ordered_steps.append(
            {
                "step_key": key,
                "step_order": idx,
                "tool_id": step.tool_id,
                "tool_version": tool_versions[key],
                "parameters": normalized_params[key],
                "depends_on_step_keys": sorted(set(step.depends_on_step_keys)),
                "rationale": step.rationale,
            }
        )
    return ordered_steps


def _build_canonical_g1_payload(
    *,
    workspace_id: str,
    project_id: str,
    workflow_id: str,
    analytical_plan_id: str,
    proposal_version: int,
    dataset_version_id: str,
    dataset_sha256: str,
    policy_version_id: str,
    assumptions: tuple[str, ...],
    expected_outputs: tuple[str, ...],
    ordered_steps: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "canonical_schema_version": "1.0",
        "gate": "G1",
        "workspace_id": workspace_id,
        "project_id": project_id,
        "workflow_id": workflow_id,
        "analytical_plan_id": analytical_plan_id,
        "proposal_version": proposal_version,
        "dataset_version_id": dataset_version_id,
        "dataset_sha256": dataset_sha256.lower(),
        "policy_version_id": policy_version_id,
        "assumptions": list(assumptions),
        "expected_outputs": list(expected_outputs),
        "steps": [
            {
                "step_key": s["step_key"],
                "step_order": s["step_order"],
                "tool_id": s["tool_id"],
                "tool_version": s["tool_version"],
                "parameters": s["parameters"],
                "depends_on_step_keys": s["depends_on_step_keys"],
            }
            for s in ordered_steps
        ],
    }


def _to_plan_read(m: AnalyticalPlanModel) -> AnalyticalPlanRead:
    return AnalyticalPlanRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        created_by_user_id=m.created_by_user_id,
        title=m.title,
        objective=m.objective,
        active_plan_version_id=m.active_plan_version_id,
        status=AnalyticalPlanStatus(m.status),
        row_version=m.row_version,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_plan_version_read(m: PlanVersionModel) -> PlanVersionRead:
    return PlanVersionRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        analytical_plan_id=m.analytical_plan_id,
        dataset_version_id=m.dataset_version_id,
        dataset_sha256=m.dataset_sha256,
        policy_version_id=m.policy_version_id,
        created_by_user_id=m.created_by_user_id,
        version_number=m.version_number,
        supersedes_plan_version_id=m.supersedes_plan_version_id,
        assumptions=tuple(json.loads(m.assumptions_json)),
        expected_outputs=tuple(json.loads(m.expected_outputs_json)),
        rationale=m.rationale,
        canonical_schema_version=m.canonical_schema_version,
        canonical_hash=m.canonical_hash,
        source_mode=cast(PlanSourceMode, m.source_mode),
        objective_version_id=m.objective_version_id,
        ai_usage_record_id=m.ai_usage_record_id,
        status=PlanVersionStatus(m.status),
        row_version=m.row_version,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_step_read(m: PlanStepModel) -> PlanStepRead:
    return PlanStepRead(
        id=m.id,
        plan_version_id=m.plan_version_id,
        step_key=m.step_key,
        step_order=m.step_order,
        tool_id=m.tool_id,
        tool_version=m.tool_version,
        parameters=json.loads(m.parameters_json),
        depends_on_step_keys=tuple(json.loads(m.depends_on_step_keys_json)),
        rationale=m.rationale,
        created_at=m.created_at,
    )


def _to_approval_read(m: ApprovalRequestModel) -> ApprovalRequestRead:
    return ApprovalRequestRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        gate=cast(Literal["G1", "G2", "G3", "G4"], m.gate),
        target_type=m.target_type,
        target_id=m.target_id,
        proposal_version=m.proposal_version,
        canonical_hash=m.canonical_hash,
        dependency_refs=json.loads(m.dependency_refs_json),
        policy_version_id=m.policy_version_id,
        status=ApprovalRequestStatus(m.status),
        rationale=m.rationale,
        row_version=m.row_version,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_execution_read(m: ToolExecutionModel) -> ToolExecutionRead:
    return ToolExecutionRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        job_id=m.job_id,
        plan_version_id=m.plan_version_id,
        plan_step_id=m.plan_step_id,
        dataset_version_id=m.dataset_version_id,
        approval_request_id=m.approval_request_id,
        created_by_user_id=m.created_by_user_id,
        tool_id=m.tool_id,
        tool_version=m.tool_version,
        parameters=json.loads(m.parameters_json),
        status=ToolExecutionStatus(m.status),
        fencing_token=m.fencing_token,
        error_code=m.error_code,
        error_detail=m.error_detail,
        created_at=m.created_at,
        started_at=m.started_at,
        completed_at=m.completed_at,
    )


def _to_result_read(m: AnalyticalResultModel) -> AnalyticalResultRead:
    gov_status = cast(ResultGovernanceStatus, m.governance_status)
    return AnalyticalResultRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        tool_execution_id=m.tool_execution_id,
        plan_version_id=m.plan_version_id,
        dataset_version_id=m.dataset_version_id,
        dataset_sha256=m.dataset_sha256,
        tool_id=m.tool_id,
        tool_version=m.tool_version,
        method_name=m.method_name,
        valid_sample_count=m.valid_sample_count,
        values=json.loads(m.values_json),
        units=json.loads(m.units_json),
        undefined_explanations=tuple(json.loads(m.undefined_explanations_json)),
        warnings=tuple(json.loads(m.warnings_json)),
        reproducibility=json.loads(m.reproducibility_json),
        governance_status=gov_status,
        result_sha256=m.result_sha256,
        interpretation_disclaimer=_INTERPRETATION_DISCLAIMER,
        created_at=m.created_at,
    )


def _to_report_read(m: ValidationReportModel) -> ValidationReportRead:
    return ValidationReportRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        tool_execution_id=m.tool_execution_id,
        analytical_result_id=m.analytical_result_id,
        has_critical_failure=m.has_critical_failure,
        summary=json.loads(m.summary_json),
        created_at=m.created_at,
    )


def _to_check_read(m: ValidationCheckModel) -> ValidationCheckRead:
    return ValidationCheckRead(
        id=m.id,
        validation_report_id=m.validation_report_id,
        check_code=m.check_code,
        level=m.level,
        severity=m.severity,
        passed=m.passed,
        message=m.message,
        created_at=m.created_at,
    )


class AnalyticalExecutionService:
    """Orchestrates manual analytical plans, G1 approvals, Option A jobs, and immutable results."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        adapter: LocalFilesystemStorageAdapter,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._adapter = adapter

    def _record_audit(
        self,
        repo: PreprocessingRepository,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str | None,
        actor_user_id: str,
        event_type: str,
        entity_type: str,
        entity_id: str,
        summary: str,
        details: dict[str, Any],
        now: datetime,
    ) -> None:
        repo.add_audit_event(
            AuditEventModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace_id,
                project_id=project_id,
                workflow_id=workflow_id,
                actor_user_id=actor_user_id,
                event_type=event_type,
                entity_type=entity_type,
                entity_id=entity_id,
                summary=summary[:500],
                details_json=json.dumps(details, sort_keys=True),
                created_at=now,
            )
        )

    def _check_idempotency(
        self,
        repo: PreprocessingRepository,
        *,
        actor_user_id: str,
        operation: str,
        target_id: str,
        idempotency_key: str,
        fingerprint: str,
    ) -> tuple[int, dict[str, Any]] | None:
        rec = repo.get_idempotency_record(
            actor_user_id=actor_user_id,
            operation=operation,
            target_id=target_id,
            idempotency_key=idempotency_key,
        )
        if rec is None:
            return None
        if rec.request_fingerprint != fingerprint:
            raise IdempotencyConflictError(
                "Idempotency-Key was already used with a different request payload."
            )
        return rec.response_status_code, json.loads(rec.response_body_json)

    def _store_idempotency(
        self,
        repo: PreprocessingRepository,
        *,
        workspace_id: str,
        actor_user_id: str,
        operation: str,
        target_id: str,
        idempotency_key: str,
        fingerprint: str,
        status_code: int,
        body: dict[str, Any],
        now: datetime,
    ) -> None:
        repo.add_idempotency_record(
            IdempotencyRecordModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                operation=operation,
                target_id=target_id,
                idempotency_key=idempotency_key,
                request_fingerprint=fingerprint,
                response_status_code=status_code,
                response_body_json=json.dumps(body, sort_keys=True),
                created_at=now,
                expires_at=now + timedelta(hours=_IDEMPOTENCY_TTL_HOURS),
            )
        )

    # ------------------------------------------------------------------
    # Tool discovery (32 manual: 24 Core MVP + 8 Phase 6.2; 24 disabled; 0 AI)
    # ------------------------------------------------------------------
    def list_tools(self) -> AnalyticalToolListResponse:
        items: list[AnalyticalToolRead] = []
        for desc in PLANNED_ANALYTICAL_CATALOG:
            manual_ok = is_manual_analytical_tool(desc.tool_id)
            items.append(
                AnalyticalToolRead(
                    tool_id=desc.tool_id,
                    namespace=desc.tool_id.split(":", 1)[0],
                    version=desc.version,
                    release_scope=desc.release_scope.value,
                    materiality_tier=desc.risk_tier.value,
                    available_for_manual_plans=manual_ok,
                    enabled_for_ai_agents=False,
                    description=desc.description,
                )
            )
        items.sort(key=lambda t: t.tool_id)
        return AnalyticalToolListResponse(
            items=tuple(items),
            core_mvp_manual_count=len(MANUAL_ENABLED_ANALYTICAL_TOOL_IDS),
            conditional_v1_disabled_count=len(DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS),
            ai_enabled_count=0,
        )

    def get_tool(self, *, tool_id: str) -> AnalyticalToolRead:
        desc = _CATALOG_BY_ID.get(tool_id)
        if desc is None:
            raise ResourceNotFoundError(f"Analytical tool '{tool_id}' was not found.")
        return AnalyticalToolRead(
            tool_id=desc.tool_id,
            namespace=desc.tool_id.split(":", 1)[0],
            version=desc.version,
            release_scope=desc.release_scope.value,
            materiality_tier=desc.risk_tier.value,
            available_for_manual_plans=is_manual_analytical_tool(desc.tool_id),
            enabled_for_ai_agents=False,
            description=desc.description,
        )

    def get_tool_schema(self, *, tool_id: str) -> AnalyticalToolSchemaRead:
        desc = _CATALOG_BY_ID.get(tool_id)
        if desc is None:
            raise ResourceNotFoundError(f"Analytical tool '{tool_id}' was not found.")
        manual_ok = is_manual_analytical_tool(desc.tool_id)
        schema = ALL_MANUAL_TOOL_PARAM_MODELS[tool_id].model_json_schema() if manual_ok else None
        return AnalyticalToolSchemaRead(
            tool_id=desc.tool_id,
            version=desc.version,
            available_for_manual_plans=manual_ok,
            enabled_for_ai_agents=False,
            parameters_schema=schema,
        )

    # ------------------------------------------------------------------
    # Manual analytical plans, immutable revisions & Gate G1 review
    # ------------------------------------------------------------------
    def create_analytical_plan(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str,
        payload: AnalyticalPlanCreateRequest,
    ) -> AnalyticalPlanDetailRead:
        pid = _validate_uuid(project_id, "project_id")
        wf_id = _validate_uuid(payload.workflow_id, "workflow_id")
        dv_id = _validate_uuid(payload.dataset_version_id, "dataset_version_id")
        ordered_steps = _validate_and_order_steps(payload.steps)

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            project = _verify_project_ownership(session, current_user, workspace, pid)
            prep_repo = PreprocessingRepository(session)
            storage_repo = StorageMetadataRepository(session)
            repo = AnalyticalRepository(session)

            wf = prep_repo.get_workflow_by_id_and_scope(
                workflow_id=wf_id, workspace_id=workspace.id
            )
            if wf is None or wf.project_id != project.id:
                raise ResourceNotFoundError("Workflow was not found.")

            dv = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=dv_id, workspace_id=workspace.id
            )
            if dv is None or dv.project_id != project.id:
                raise ResourceNotFoundError("Dataset version was not found.")
            parent_ds = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=dv.dataset_id, workspace_id=workspace.id
            )
            if parent_ds is None or parent_ds.status != "active":
                raise WorkflowStateConflictError(
                    "Dataset is not active and cannot accept new analytical plans."
                )
            artifact = storage_repo.get_artifact_by_id_and_scope(
                artifact_id=dv.artifact_id, workspace_id=workspace.id
            )
            if artifact is None or artifact.lifecycle_state != "available":
                raise ArtifactIntegrityError("Dataset version artifact is unavailable.")
            if dv.version_number == 0:
                raise ValidationAppError(
                    "Analytical plans require a parsed tabular Parquet dataset version (V1+).",
                    code="DATASET_NOT_READY_FOR_ANALYSIS",
                )

            now = _utc_now()
            policy = _ensure_active_g1_policy(prep_repo, now)
            plan_id = str(uuid.uuid4())
            pv_id = str(uuid.uuid4())
            canonical_payload = _build_canonical_g1_payload(
                workspace_id=workspace.id,
                project_id=project.id,
                workflow_id=wf.id,
                analytical_plan_id=plan_id,
                proposal_version=1,
                dataset_version_id=dv.id,
                dataset_sha256=artifact.sha256,
                policy_version_id=policy.id,
                assumptions=payload.assumptions,
                expected_outputs=payload.expected_outputs,
                ordered_steps=ordered_steps,
            )
            try:
                _canonical_json, canonical_hash = compute_canonical_proposal_hash(canonical_payload)
            except CanonicalSerializationError as exc:
                raise ValidationAppError(f"Canonical plan hashing failed: {exc}") from exc

            plan = AnalyticalPlanModel(
                id=plan_id,
                workspace_id=workspace.id,
                project_id=project.id,
                workflow_id=wf.id,
                created_by_user_id=current_user.user_id,
                title=payload.title.strip(),
                objective=payload.objective.strip() if payload.objective else None,
                active_plan_version_id=pv_id,
                status=AnalyticalPlanStatus.DRAFT.value,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            repo.add_plan(plan)
            session.flush()

            pv = PlanVersionModel(
                id=pv_id,
                workspace_id=workspace.id,
                project_id=project.id,
                workflow_id=wf.id,
                analytical_plan_id=plan_id,
                dataset_version_id=dv.id,
                dataset_sha256=artifact.sha256.lower(),
                policy_version_id=policy.id,
                created_by_user_id=current_user.user_id,
                version_number=1,
                supersedes_plan_version_id=None,
                assumptions_json=json.dumps(list(payload.assumptions)),
                expected_outputs_json=json.dumps(list(payload.expected_outputs)),
                rationale=payload.rationale,
                canonical_schema_version="1.0",
                canonical_hash=canonical_hash,
                status=PlanVersionStatus.DRAFT.value,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            repo.add_plan_version(pv)
            session.flush()

            step_models: list[PlanStepModel] = []
            for s in ordered_steps:
                sm = PlanStepModel(
                    id=str(uuid.uuid4()),
                    workspace_id=workspace.id,
                    project_id=project.id,
                    plan_version_id=pv_id,
                    step_key=s["step_key"],
                    step_order=s["step_order"],
                    tool_id=s["tool_id"],
                    tool_version=s["tool_version"],
                    parameters_json=json.dumps(s["parameters"], sort_keys=True),
                    depends_on_step_keys_json=json.dumps(s["depends_on_step_keys"]),
                    rationale=s["rationale"],
                    created_at=now,
                )
                repo.add_plan_step(sm)
                step_models.append(sm)

            self._record_audit(
                prep_repo,
                workspace_id=workspace.id,
                project_id=project.id,
                workflow_id=wf.id,
                actor_user_id=current_user.user_id,
                event_type="analytical_plan_created",
                entity_type="analytical_plan",
                entity_id=plan_id,
                summary="Created manual analytical plan v1 bound to canonical hash.",
                details={
                    "plan_version_id": pv_id,
                    "dataset_version_id": dv.id,
                    "step_count": len(step_models),
                    "canonical_hash": canonical_hash,
                },
                now=now,
            )
            return AnalyticalPlanDetailRead(
                plan=_to_plan_read(plan),
                active_version=_to_plan_version_read(pv),
                steps=tuple(_to_step_read(sm) for sm in step_models),
            )

    def list_project_plans(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str,
        limit: int = 20,
    ) -> AnalyticalPlanListResponse:
        pid = _validate_uuid(project_id, "project_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            project = _verify_project_ownership(session, current_user, workspace, pid)
            repo = AnalyticalRepository(session)
            rows = repo.list_project_plans(
                project_id=project.id, workspace_id=workspace.id, limit=limit
            )
            has_more = len(rows) > limit
            sliced = rows[:limit]
            return AnalyticalPlanListResponse(
                items=tuple(_to_plan_read(r) for r in sliced),
                cursor=None,
                limit=limit,
                has_more=has_more,
            )

    def get_analytical_plan(
        self, current_user: AuthenticatedUser, *, plan_id: str
    ) -> AnalyticalPlanDetailRead:
        pid = _validate_uuid(plan_id, "plan_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            repo = AnalyticalRepository(session)
            plan = repo.get_plan_by_id_and_scope(plan_id=pid, workspace_id=workspace.id)
            if plan is None:
                raise ResourceNotFoundError("Analytical plan was not found.")
            active_pv = (
                repo.get_plan_version_by_id_and_scope(
                    plan_version_id=plan.active_plan_version_id,
                    workspace_id=workspace.id,
                )
                if plan.active_plan_version_id is not None
                else None
            )
            steps = (
                repo.list_plan_steps(plan_version_id=active_pv.id, workspace_id=workspace.id)
                if active_pv is not None
                else []
            )
            return AnalyticalPlanDetailRead(
                plan=_to_plan_read(plan),
                active_version=_to_plan_version_read(active_pv) if active_pv else None,
                steps=tuple(_to_step_read(s) for s in steps),
            )

    def list_plan_versions(
        self, current_user: AuthenticatedUser, *, plan_id: str
    ) -> PlanVersionListResponse:
        pid = _validate_uuid(plan_id, "plan_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            repo = AnalyticalRepository(session)
            plan = repo.get_plan_by_id_and_scope(plan_id=pid, workspace_id=workspace.id)
            if plan is None:
                raise ResourceNotFoundError("Analytical plan was not found.")
            rows = repo.list_plan_versions(plan_id=pid, workspace_id=workspace.id)
            return PlanVersionListResponse(items=tuple(_to_plan_version_read(r) for r in rows))

    def get_plan_version(
        self, current_user: AuthenticatedUser, *, plan_version_id: str
    ) -> PlanVersionRead:
        pv_id = _validate_uuid(plan_version_id, "plan_version_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            repo = AnalyticalRepository(session)
            pv = repo.get_plan_version_by_id_and_scope(
                plan_version_id=pv_id, workspace_id=workspace.id
            )
            if pv is None:
                raise ResourceNotFoundError("Plan version was not found.")
            return _to_plan_version_read(pv)

    def list_plan_version_steps(
        self, current_user: AuthenticatedUser, *, plan_version_id: str
    ) -> PlanStepListResponse:
        pv_id = _validate_uuid(plan_version_id, "plan_version_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            repo = AnalyticalRepository(session)
            pv = repo.get_plan_version_by_id_and_scope(
                plan_version_id=pv_id, workspace_id=workspace.id
            )
            if pv is None:
                raise ResourceNotFoundError("Plan version was not found.")
            steps = repo.list_plan_steps(plan_version_id=pv.id, workspace_id=workspace.id)
            return PlanStepListResponse(items=tuple(_to_step_read(s) for s in steps))

    def create_plan_revision(
        self,
        current_user: AuthenticatedUser,
        *,
        plan_id: str,
        payload: AnalyticalPlanRevisionRequest,
        idempotency_key: str | None,
    ) -> tuple[int, PlanVersionRead]:
        pid = _validate_uuid(plan_id, "plan_id")
        dv_id = _validate_uuid(payload.dataset_version_id, "dataset_version_id")
        idem_key = _validate_idempotency_key(idempotency_key)
        ordered_steps = _validate_and_order_steps(payload.steps)
        fingerprint = compute_request_fingerprint(
            {"plan_id": pid, **payload.model_dump(mode="json")}
        )

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            prep_repo = PreprocessingRepository(session)
            storage_repo = StorageMetadataRepository(session)
            repo = AnalyticalRepository(session)

            plan = repo.get_plan_by_id_and_scope(plan_id=pid, workspace_id=workspace.id)
            if plan is None:
                raise ResourceNotFoundError("Analytical plan was not found.")

            replayed = self._check_idempotency(
                prep_repo,
                actor_user_id=current_user.user_id,
                operation="create_plan_revision",
                target_id=pid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                code, body = replayed
                return code, PlanVersionRead.model_validate(body)

            if plan.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Analytical plan row_version mismatch; reload latest plan state."
                )

            dv = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=dv_id, workspace_id=workspace.id
            )
            if dv is None or dv.project_id != plan.project_id:
                raise ResourceNotFoundError("Dataset version was not found.")
            parent_ds = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=dv.dataset_id, workspace_id=workspace.id
            )
            if parent_ds is None or parent_ds.status != "active":
                raise WorkflowStateConflictError(
                    "Dataset is not active and cannot accept analytical plan revisions."
                )
            artifact = storage_repo.get_artifact_by_id_and_scope(
                artifact_id=dv.artifact_id, workspace_id=workspace.id
            )
            if artifact is None or artifact.lifecycle_state != "available":
                raise ArtifactIntegrityError("Dataset version artifact is unavailable.")
            if dv.version_number == 0:
                raise ValidationAppError(
                    "Analytical plans require a parsed tabular Parquet dataset version (V1+).",
                    code="DATASET_NOT_READY_FOR_ANALYSIS",
                )

            now = _utc_now()
            policy = _ensure_active_g1_policy(prep_repo, now)
            existing_versions = repo.list_plan_versions(plan_id=pid, workspace_id=workspace.id)
            next_num = (existing_versions[0].version_number + 1) if existing_versions else 1
            prior_pv = existing_versions[0] if existing_versions else None

            # Invalidate/supersede prior active plan versions and any pending/approved G1 requests.
            for old_pv in existing_versions:
                if old_pv.status in (
                    PlanVersionStatus.DRAFT.value,
                    PlanVersionStatus.PENDING_REVIEW.value,
                    PlanVersionStatus.APPROVED.value,
                    PlanVersionStatus.REVISION_REQUIRED.value,
                ):
                    old_pv.status = PlanVersionStatus.SUPERSEDED.value
                    old_pv.row_version += 1
                    old_pv.updated_at = now
                for req in prep_repo.list_approval_requests_for_target(
                    target_type="plan_version",
                    target_id=old_pv.id,
                    workspace_id=workspace.id,
                ):
                    if req.status == ApprovalRequestStatus.PENDING.value:
                        req.status = ApprovalRequestStatus.SUPERSEDED.value
                        req.row_version += 1
                        req.updated_at = now
                    elif req.status == ApprovalRequestStatus.APPROVED.value:
                        req.status = ApprovalRequestStatus.INVALIDATED.value
                        req.row_version += 1
                        req.updated_at = now
                        prep_repo.add_approval_invalidation(
                            ApprovalInvalidationModel(
                                id=str(uuid.uuid4()),
                                approval_request_id=req.id,
                                workspace_id=workspace.id,
                                project_id=plan.project_id,
                                reason_code="PLAN_REVISED",
                                reason_detail=(
                                    "Analytical plan revised; fresh Gate G1 approval required."
                                ),
                                triggered_by_user_id=current_user.user_id,
                                created_at=now,
                            )
                        )

            pv_id = str(uuid.uuid4())
            canonical_payload = _build_canonical_g1_payload(
                workspace_id=workspace.id,
                project_id=plan.project_id,
                workflow_id=plan.workflow_id,
                analytical_plan_id=plan.id,
                proposal_version=next_num,
                dataset_version_id=dv.id,
                dataset_sha256=artifact.sha256,
                policy_version_id=policy.id,
                assumptions=payload.assumptions,
                expected_outputs=payload.expected_outputs,
                ordered_steps=ordered_steps,
            )
            _canonical_json, canonical_hash = compute_canonical_proposal_hash(canonical_payload)

            pv = PlanVersionModel(
                id=pv_id,
                workspace_id=workspace.id,
                project_id=plan.project_id,
                workflow_id=plan.workflow_id,
                analytical_plan_id=plan.id,
                dataset_version_id=dv.id,
                dataset_sha256=artifact.sha256.lower(),
                policy_version_id=policy.id,
                created_by_user_id=current_user.user_id,
                version_number=next_num,
                supersedes_plan_version_id=prior_pv.id if prior_pv else None,
                assumptions_json=json.dumps(list(payload.assumptions)),
                expected_outputs_json=json.dumps(list(payload.expected_outputs)),
                rationale=payload.rationale,
                canonical_schema_version="1.0",
                canonical_hash=canonical_hash,
                status=PlanVersionStatus.DRAFT.value,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            repo.add_plan_version(pv)
            session.flush()

            for s in ordered_steps:
                repo.add_plan_step(
                    PlanStepModel(
                        id=str(uuid.uuid4()),
                        workspace_id=workspace.id,
                        project_id=plan.project_id,
                        plan_version_id=pv_id,
                        step_key=s["step_key"],
                        step_order=s["step_order"],
                        tool_id=s["tool_id"],
                        tool_version=s["tool_version"],
                        parameters_json=json.dumps(s["parameters"], sort_keys=True),
                        depends_on_step_keys_json=json.dumps(s["depends_on_step_keys"]),
                        rationale=s["rationale"],
                        created_at=now,
                    )
                )

            plan.active_plan_version_id = pv_id
            plan.status = AnalyticalPlanStatus.DRAFT.value
            plan.row_version += 1
            plan.updated_at = now

            self._record_audit(
                prep_repo,
                workspace_id=workspace.id,
                project_id=plan.project_id,
                workflow_id=plan.workflow_id,
                actor_user_id=current_user.user_id,
                event_type="analytical_plan_revised",
                entity_type="plan_version",
                entity_id=pv_id,
                summary=f"Created analytical plan revision v{next_num}; prior G1 invalidated.",
                details={
                    "analytical_plan_id": plan.id,
                    "version_number": next_num,
                    "canonical_hash": canonical_hash,
                },
                now=now,
            )
            read = _to_plan_version_read(pv)
            self._store_idempotency(
                prep_repo,
                workspace_id=workspace.id,
                actor_user_id=current_user.user_id,
                operation="create_plan_revision",
                target_id=pid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=201,
                body=read.model_dump(mode="json"),
                now=now,
            )
            return 201, read

    def create_g1_review_request(
        self,
        current_user: AuthenticatedUser,
        *,
        plan_version_id: str,
        payload: ReviewRequestCreatePayload,
        idempotency_key: str | None,
    ) -> tuple[int, ApprovalRequestRead]:
        pv_id = _validate_uuid(plan_version_id, "plan_version_id")
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(
            {"plan_version_id": pv_id, **payload.model_dump(mode="json")}
        )

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            prep_repo = PreprocessingRepository(session)
            repo = AnalyticalRepository(session)
            pv = repo.get_plan_version_by_id_and_scope(
                plan_version_id=pv_id, workspace_id=workspace.id
            )
            if pv is None:
                raise ResourceNotFoundError("Plan version was not found.")

            replayed = self._check_idempotency(
                prep_repo,
                actor_user_id=current_user.user_id,
                operation="create_g1_review_request",
                target_id=pv_id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                code, body = replayed
                return code, ApprovalRequestRead.model_validate(body)

            if pv.status not in (
                PlanVersionStatus.DRAFT.value,
                PlanVersionStatus.REVISION_REQUIRED.value,
            ):
                raise WorkflowStateConflictError(
                    f"Cannot request Gate G1 review for plan version in status '{pv.status}'."
                )

            plan = repo.get_plan_by_id_and_scope(
                plan_id=pv.analytical_plan_id, workspace_id=workspace.id
            )
            if plan is None or plan.active_plan_version_id != pv.id:
                raise StaleApprovalError("Only the active plan version may be submitted for G1.")

            steps = repo.list_plan_steps(plan_version_id=pv.id, workspace_id=workspace.id)
            ordered_steps = [
                {
                    "step_key": s.step_key,
                    "step_order": s.step_order,
                    "tool_id": s.tool_id,
                    "tool_version": s.tool_version,
                    "parameters": json.loads(s.parameters_json),
                    "depends_on_step_keys": json.loads(s.depends_on_step_keys_json),
                }
                for s in steps
            ]
            _recomputed_json, recomputed = compute_canonical_proposal_hash(
                _build_canonical_g1_payload(
                    workspace_id=workspace.id,
                    project_id=pv.project_id,
                    workflow_id=pv.workflow_id,
                    analytical_plan_id=pv.analytical_plan_id,
                    proposal_version=pv.version_number,
                    dataset_version_id=pv.dataset_version_id,
                    dataset_sha256=pv.dataset_sha256,
                    policy_version_id=pv.policy_version_id,
                    assumptions=tuple(json.loads(pv.assumptions_json)),
                    expected_outputs=tuple(json.loads(pv.expected_outputs_json)),
                    ordered_steps=ordered_steps,
                )
            )
            if recomputed != pv.canonical_hash:
                raise StaleApprovalError("Plan version canonical hash verification failed.")

            now = _utc_now()
            req = ApprovalRequestModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace.id,
                project_id=pv.project_id,
                workflow_id=pv.workflow_id,
                gate="G1",
                target_type="plan_version",
                target_id=pv.id,
                proposal_version=pv.version_number,
                canonical_hash=pv.canonical_hash,
                dependency_refs_json=json.dumps(
                    {
                        "analytical_plan_id": pv.analytical_plan_id,
                        "dataset_version_id": pv.dataset_version_id,
                        "dataset_sha256": pv.dataset_sha256,
                        "step_count": len(steps),
                    },
                    sort_keys=True,
                ),
                policy_version_id=pv.policy_version_id,
                status=ApprovalRequestStatus.PENDING.value,
                requested_by_user_id=current_user.user_id,
                rationale=payload.rationale,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            prep_repo.add_approval_request(req)
            pv.status = PlanVersionStatus.PENDING_REVIEW.value
            pv.row_version += 1
            pv.updated_at = now
            plan.status = AnalyticalPlanStatus.PENDING_REVIEW.value
            plan.row_version += 1
            plan.updated_at = now
            wf = prep_repo.get_workflow_by_id_and_scope(
                workflow_id=pv.workflow_id, workspace_id=workspace.id
            )
            if wf is not None:
                wf.stage = "planning_g1"
                wf.status = "awaiting_approval"
                wf.row_version += 1
                wf.updated_at = now

            self._record_audit(
                prep_repo,
                workspace_id=workspace.id,
                project_id=pv.project_id,
                workflow_id=pv.workflow_id,
                actor_user_id=current_user.user_id,
                event_type="g1_review_requested",
                entity_type="approval_request",
                entity_id=req.id,
                summary="Created Gate G1 approval request bound to exact plan canonical hash.",
                details={
                    "plan_version_id": pv.id,
                    "canonical_hash": pv.canonical_hash,
                    "version_number": pv.version_number,
                },
                now=now,
            )
            read = _to_approval_read(req)
            self._store_idempotency(
                prep_repo,
                workspace_id=workspace.id,
                actor_user_id=current_user.user_id,
                operation="create_g1_review_request",
                target_id=pv_id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=201,
                body=read.model_dump(mode="json"),
                now=now,
            )
            return 201, read

    # ------------------------------------------------------------------
    # Option A background execution worker (fenced, transactional, no silent retry)
    # ------------------------------------------------------------------
    def execute_analytical_plan_job(
        self,
        *,
        job_id: str,
        workspace_id: str,
        actor_user: AuthenticatedUser,
    ) -> None:
        """Claim and execute an approved Gate G1 analytical plan job strictly once."""
        now = _utc_now()
        claimed_token: int | None = None
        attempt_id: str | None = None
        project_id = ""
        workflow_id: str | None = None
        dataset_id = ""
        storage_key = ""
        expected_sha256 = ""
        expected_size = 0
        plan_id = ""
        plan_version_id = ""
        approval_request_id = ""
        step_exec_specs: list[dict[str, Any]] = []

        with immediate_write_session_scope(self._session_factory) as session:
            job_repo = ProfilingRepository(session)
            prep_repo = PreprocessingRepository(session)
            storage_repo = StorageMetadataRepository(session)
            repo = AnalyticalRepository(session)

            job = job_repo.claim_queued_job(
                job_id=job_id,
                workspace_id=workspace_id,
                lease_owner="local-analytical-worker",
                lease_expires_at=now + timedelta(seconds=_LEASE_SECONDS),
                now=now,
            )
            if job is None:
                return

            claimed_token = job.fencing_token
            attempt_id = str(uuid.uuid4())
            project_id = job.project_id
            workflow_id = job.workflow_id
            job_repo.add_job_attempt(
                JobAttemptModel(
                    id=attempt_id,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    job_id=job.id,
                    attempt_number=job.attempt_count,
                    fencing_token=claimed_token,
                    status="running",
                    started_at=now,
                )
            )

            execs = repo.get_tool_execution_by_job(job_id=job.id, workspace_id=workspace_id)
            if not execs:
                self._fail_attempt_in_tx(
                    job_repo=job_repo,
                    prep_repo=prep_repo,
                    repo=repo,
                    job_id=job.id,
                    workspace_id=workspace_id,
                    attempt_id=attempt_id,
                    fencing_token=claimed_token,
                    error_code="EXECUTION_STATE_MISSING",
                    error_detail="No tool execution rows found for analytical plan job.",
                    now=now,
                )
                return

            plan_version_id = execs[0].plan_version_id
            approval_request_id = execs[0].approval_request_id
            pv = repo.get_plan_version_by_id_and_scope(
                plan_version_id=plan_version_id, workspace_id=workspace_id
            )
            req = prep_repo.get_approval_request_by_id_and_scope(
                request_id=approval_request_id, workspace_id=workspace_id
            )
            approve_dec = (
                prep_repo.get_approve_decision_for_request(
                    request_id=req.id, workspace_id=workspace_id
                )
                if req is not None
                else None
            )
            if (
                pv is None
                or req is None
                or req.gate != "G1"
                or req.target_type != "plan_version"
                or req.target_id != pv.id
                or req.status != ApprovalRequestStatus.APPROVED.value
                or req.canonical_hash != pv.canonical_hash
                or approve_dec is None
                or approve_dec.canonical_hash != pv.canonical_hash
                or pv.status
                not in (PlanVersionStatus.APPROVED.value, PlanVersionStatus.EXECUTING.value)
            ):
                self._fail_attempt_in_tx(
                    job_repo=job_repo,
                    prep_repo=prep_repo,
                    repo=repo,
                    job_id=job.id,
                    workspace_id=workspace_id,
                    attempt_id=attempt_id,
                    fencing_token=claimed_token,
                    error_code="STALE_APPROVAL",
                    error_detail="Gate G1 approval is no longer valid at execution claim.",
                    now=now,
                )
                return

            plan = repo.get_plan_by_id_and_scope(
                plan_id=pv.analytical_plan_id, workspace_id=workspace_id
            )
            if plan is None or plan.active_plan_version_id != pv.id:
                self._fail_attempt_in_tx(
                    job_repo=job_repo,
                    prep_repo=prep_repo,
                    repo=repo,
                    job_id=job.id,
                    workspace_id=workspace_id,
                    attempt_id=attempt_id,
                    fencing_token=claimed_token,
                    error_code="STALE_APPROVAL",
                    error_detail="Approved plan version is no longer active.",
                    now=now,
                )
                return

            dv = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=pv.dataset_version_id, workspace_id=workspace_id
            )
            ds_claim = (
                storage_repo.get_dataset_by_id_and_scope(
                    dataset_id=dv.dataset_id, workspace_id=workspace_id
                )
                if dv is not None
                else None
            )
            if ds_claim is None or ds_claim.status != "active":
                self._fail_attempt_in_tx(
                    job_repo=job_repo,
                    prep_repo=prep_repo,
                    repo=repo,
                    job_id=job.id,
                    workspace_id=workspace_id,
                    attempt_id=attempt_id,
                    fencing_token=claimed_token,
                    error_code="WORKFLOW_STATE_CONFLICT",
                    error_detail="Dataset is no longer active at analytical execution claim.",
                    now=now,
                )
                return
            artifact = (
                storage_repo.get_artifact_by_id_and_scope(
                    artifact_id=dv.artifact_id, workspace_id=workspace_id
                )
                if dv is not None
                else None
            )
            if dv is None or artifact is None or artifact.sha256.lower() != pv.dataset_sha256:
                self._fail_attempt_in_tx(
                    job_repo=job_repo,
                    prep_repo=prep_repo,
                    repo=repo,
                    job_id=job.id,
                    workspace_id=workspace_id,
                    attempt_id=attempt_id,
                    fencing_token=claimed_token,
                    error_code="ARTIFACT_INTEGRITY_FAILURE",
                    error_detail="Bound dataset artifact missing or SHA-256 mismatch.",
                    now=now,
                )
                return

            plan_id = plan.id
            dataset_id = dv.dataset_id
            storage_key = artifact.storage_key
            expected_sha256 = artifact.sha256
            expected_size = artifact.size_bytes

            pv.status = PlanVersionStatus.EXECUTING.value
            pv.row_version += 1
            pv.updated_at = now
            plan.status = AnalyticalPlanStatus.EXECUTING.value
            plan.row_version += 1
            plan.updated_at = now
            wf = (
                prep_repo.get_workflow_by_id_and_scope(
                    workflow_id=workflow_id, workspace_id=workspace_id
                )
                if workflow_id is not None
                else None
            )
            if wf is not None:
                wf.status = "running"
                wf.stage = "execution_g3"
                wf.row_version += 1
                wf.updated_at = now

            steps_by_id = {
                s.id: s
                for s in repo.list_plan_steps(plan_version_id=pv.id, workspace_id=workspace_id)
            }
            execs_sorted = sorted(execs, key=lambda e: steps_by_id[e.plan_step_id].step_order)
            for ex in execs_sorted:
                ex.status = ToolExecutionStatus.RUNNING.value
                ex.fencing_token = claimed_token
                ex.started_at = now
                step_exec_specs.append(
                    {
                        "exec_id": ex.id,
                        "tool_id": ex.tool_id,
                        "tool_version": ex.tool_version,
                        "parameters": json.loads(ex.parameters_json),
                    }
                )

        # Compute deterministically OUTSIDE DB transaction so connection pool stays free.
        scope = StorageScope(
            workspace_id=workspace_id, project_id=project_id, dataset_id=dataset_id
        )
        computed_results: list[tuple[str, ExecutionResult]] = []
        uv_lock_path = get_repo_root() / "backend" / "uv.lock"
        plan_deadline = time.monotonic() + _PLAN_TIMEOUT_SECONDS
        aggregate_output_bytes = 0
        try:
            ver_check = self._adapter.verify_hash(
                scope=scope,
                storage_key=storage_key,
                expected_sha256=expected_sha256,
                expected_size_bytes=expected_size,
            )
            if not ver_check.verified:
                raise ArtifactIntegrityError("Dataset artifact failed SHA-256 verification.")

            for spec in step_exec_specs:
                remaining = plan_deadline - time.monotonic()
                if remaining <= 0.0:
                    raise ValidationAppError(
                        "Analytical plan exceeded the aggregate execution timeout.",
                        code="EXECUTION_TIMEOUT",
                    )
                res = self._adapter.inspect_finalized_file(
                    scope=scope,
                    storage_key=storage_key,
                    inspector=lambda p, s=spec, rem=remaining: execute_internal_analytical_tool(
                        tool_id=s["tool_id"],
                        parquet_path=p,
                        parameters=s["parameters"],
                        expected_sha256=expected_sha256,
                        max_rows=self._settings.max_dataset_rows,
                        max_columns=self._settings.max_dataset_columns,
                        max_input_bytes=self._adapter.quota_config.project_storage_quota_bytes,
                        timeout_seconds=min(120.0, rem),
                        code_revision="phase-4.11-local",
                        uv_lock_path=uv_lock_path if uv_lock_path.is_file() else None,
                    ),
                )
                if res.version != spec["tool_version"]:
                    raise ValidationAppError(
                        f"Executed tool version '{res.version}' does not match approved "
                        f"plan version '{spec['tool_version']}'.",
                        code="TOOL_VERSION_MISMATCH",
                    )
                step_bytes = len(json.dumps(res.values, sort_keys=True).encode("utf-8"))
                aggregate_output_bytes += step_bytes
                if aggregate_output_bytes > _MAX_AGGREGATE_OUTPUT_BYTES:
                    raise ValidationAppError(
                        "Analytical plan aggregate results exceed maximum allowed size.",
                        code="OUTPUT_TOO_LARGE",
                    )
                computed_results.append((spec["exec_id"], res))
        except (
            AppError,
            ArtifactIntegrityError,
            DatasetValidationError,
            ValidationAppError,
            OSError,
            ValueError,
            RuntimeError,
        ) as exc:
            err_code = exc.code if isinstance(exc, AppError) else "ANALYTICAL_EXECUTION_FAILED"
            err_detail = exc.detail if isinstance(exc, AppError) else "Analytical execution failed."
            fail_now = _utc_now()
            with immediate_write_session_scope(self._session_factory) as session:
                self._fail_attempt_in_tx(
                    job_repo=ProfilingRepository(session),
                    prep_repo=PreprocessingRepository(session),
                    repo=AnalyticalRepository(session),
                    job_id=job_id,
                    workspace_id=workspace_id,
                    attempt_id=attempt_id,
                    fencing_token=claimed_token,
                    error_code=err_code,
                    error_detail=err_detail,
                    now=fail_now,
                )
            _logger.warning(
                "analytical_plan_execution_failed",
                job_id=job_id,
                error_code=err_code,
            )
            return

        # Fenced transactional publication of immutable results + validation reports.
        done_now = _utc_now()
        try:
            with immediate_write_session_scope(self._session_factory) as session:
                job_repo = ProfilingRepository(session)
                prep_repo = PreprocessingRepository(session)
                repo = AnalyticalRepository(session)
                storage_repo = StorageMetadataRepository(session)

                # TOCTOU guard: revalidate active plan & G1 approval BEFORE publishing results.
                pv_pub = repo.get_plan_version_by_id_and_scope(
                    plan_version_id=plan_version_id, workspace_id=workspace_id
                )
                plan_pub = repo.get_plan_by_id_and_scope(plan_id=plan_id, workspace_id=workspace_id)
                req_pub = prep_repo.get_approval_request_by_id_and_scope(
                    request_id=approval_request_id, workspace_id=workspace_id
                )
                dec_pub = (
                    prep_repo.get_approve_decision_for_request(
                        request_id=req_pub.id, workspace_id=workspace_id
                    )
                    if req_pub is not None
                    else None
                )
                ds_pub = storage_repo.get_dataset_by_id_and_scope(
                    dataset_id=dataset_id, workspace_id=workspace_id
                )
                if (
                    pv_pub is None
                    or plan_pub is None
                    or ds_pub is None
                    or ds_pub.status != "active"
                    or req_pub is None
                    or dec_pub is None
                    or plan_pub.active_plan_version_id != pv_pub.id
                    or pv_pub.status != PlanVersionStatus.EXECUTING.value
                    or req_pub.gate != "G1"
                    or req_pub.target_type != "plan_version"
                    or req_pub.target_id != pv_pub.id
                    or req_pub.status != ApprovalRequestStatus.APPROVED.value
                    or req_pub.canonical_hash != pv_pub.canonical_hash
                    or dec_pub.canonical_hash != pv_pub.canonical_hash
                ):
                    self._fail_attempt_in_tx(
                        job_repo=job_repo,
                        prep_repo=prep_repo,
                        repo=repo,
                        job_id=job_id,
                        workspace_id=workspace_id,
                        attempt_id=attempt_id,
                        fencing_token=claimed_token,
                        error_code="STALE_APPROVAL",
                        error_detail=(
                            "Gate G1 approval or active plan changed before result publication."
                        ),
                        now=done_now,
                    )
                    return

                succeeded = job_repo.mark_job_succeeded(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    expected_fencing_token=claimed_token,
                    now=done_now,
                )
                if not succeeded:
                    return

                attempt = job_repo.get_attempt_by_id(
                    attempt_id=attempt_id, workspace_id=workspace_id
                )
                if attempt is not None and attempt.fencing_token == claimed_token:
                    attempt.status = "succeeded"
                    attempt.completed_at = done_now

                any_critical = False
                for exec_id, res in computed_results:
                    ex = repo.get_tool_execution_by_id_and_scope(
                        execution_id=exec_id, workspace_id=workspace_id
                    )
                    if ex is None:
                        continue
                    ex.status = ToolExecutionStatus.SUCCEEDED.value
                    ex.completed_at = done_now

                    gov_status: ResultGovernanceStatus = (
                        "blocked" if res.validation.has_critical_failure else "pending_gate"
                    )
                    if res.validation.has_critical_failure:
                        any_critical = True

                    values_json = json.dumps(res.values, sort_keys=True)
                    units_json = json.dumps(res.units, sort_keys=True)
                    undef_list = [u.model_dump(mode="json") for u in res.undefined_explanations]
                    warn_list = [w.model_dump(mode="json") for w in res.warnings]
                    undef_json = json.dumps(undef_list, sort_keys=True)
                    warn_json = json.dumps(warn_list, sort_keys=True)
                    repro_json = json.dumps(
                        res.reproducibility.model_dump(mode="json"), sort_keys=True
                    )
                    result_sha256 = _compute_result_sha256(
                        tool_id=res.tool_id,
                        tool_version=res.version,
                        dataset_sha256=expected_sha256,
                        values=res.values,
                        units=res.units,
                        undefined_explanations=undef_list,
                        warnings=warn_list,
                        governance_status=gov_status,
                    )

                    result_id = str(uuid.uuid4())
                    repo.add_result(
                        AnalyticalResultModel(
                            id=result_id,
                            workspace_id=workspace_id,
                            project_id=project_id,
                            workflow_id=workflow_id,
                            tool_execution_id=ex.id,
                            plan_version_id=plan_version_id,
                            dataset_version_id=ex.dataset_version_id,
                            dataset_sha256=expected_sha256.lower(),
                            tool_id=res.tool_id,
                            tool_version=res.version,
                            method_name=res.method_name,
                            valid_sample_count=res.valid_sample_count,
                            values_json=values_json,
                            units_json=units_json,
                            undefined_explanations_json=undef_json,
                            warnings_json=warn_json,
                            reproducibility_json=repro_json,
                            governance_status=gov_status,
                            result_sha256=result_sha256,
                            created_at=done_now,
                        )
                    )
                    session.flush()

                    report_id = str(uuid.uuid4())
                    repo.add_validation_report(
                        ValidationReportModel(
                            id=report_id,
                            workspace_id=workspace_id,
                            project_id=project_id,
                            workflow_id=workflow_id,
                            tool_execution_id=ex.id,
                            analytical_result_id=result_id,
                            has_critical_failure=res.validation.has_critical_failure,
                            summary_json=json.dumps(
                                {
                                    "total_checks": len(res.validation.checks),
                                    "failed_checks": sum(
                                        1 for c in res.validation.checks if not c.passed
                                    ),
                                    "warning_checks": sum(
                                        1
                                        for c in res.validation.checks
                                        if c.severity.value == "warning"
                                    ),
                                    "has_critical_failure": res.validation.has_critical_failure,
                                    "governance_status": gov_status,
                                },
                                sort_keys=True,
                            ),
                            created_at=done_now,
                        )
                    )
                    session.flush()
                    for chk in res.validation.checks:
                        repo.add_validation_check(
                            ValidationCheckModel(
                                id=str(uuid.uuid4()),
                                validation_report_id=report_id,
                                check_code=chk.check_code,
                                level=chk.level.value,
                                severity=chk.severity.value,
                                passed=chk.passed,
                                message=chk.message[:500],
                                created_at=done_now,
                            )
                        )

                pv = repo.get_plan_version_by_id_and_scope(
                    plan_version_id=plan_version_id, workspace_id=workspace_id
                )
                if pv is not None:
                    pv.status = PlanVersionStatus.COMPLETED.value
                    pv.row_version += 1
                    pv.updated_at = done_now
                plan = repo.get_plan_by_id_and_scope(plan_id=plan_id, workspace_id=workspace_id)
                if plan is not None:
                    plan.status = AnalyticalPlanStatus.COMPLETED.value
                    plan.row_version += 1
                    plan.updated_at = done_now
                wf = (
                    prep_repo.get_workflow_by_id_and_scope(
                        workflow_id=workflow_id, workspace_id=workspace_id
                    )
                    if workflow_id is not None
                    else None
                )
                if wf is not None:
                    wf.status = "validation_failed" if any_critical else "completed"
                    wf.row_version += 1
                    wf.updated_at = done_now

                self._record_audit(
                    prep_repo,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    workflow_id=workflow_id,
                    actor_user_id=actor_user.user_id,
                    event_type="analytical_plan_executed",
                    entity_type="plan_version",
                    entity_id=plan_version_id,
                    summary="Executed approved analytical plan; results stored as pending_gate.",
                    details={
                        "job_id": job_id,
                        "step_count": len(computed_results),
                        "has_critical_failure": any_critical,
                    },
                    now=done_now,
                )
        except IntegrityError:
            # Duplicate publication prevented atomically by DB unique constraints.
            _logger.warning("analytical_result_publication_conflict", job_id=job_id)

    def _fail_attempt_in_tx(
        self,
        *,
        job_repo: ProfilingRepository,
        prep_repo: PreprocessingRepository,
        repo: AnalyticalRepository,
        job_id: str,
        workspace_id: str,
        attempt_id: str,
        fencing_token: int,
        error_code: str,
        error_detail: str,
        now: datetime,
    ) -> None:
        marked = job_repo.mark_job_failed(
            job_id=job_id,
            workspace_id=workspace_id,
            expected_fencing_token=fencing_token,
            error_code=error_code,
            error_detail=error_detail,
            now=now,
        )
        if not marked:
            return
        attempt = job_repo.get_attempt_by_id(attempt_id=attempt_id, workspace_id=workspace_id)
        if attempt is not None and attempt.fencing_token == fencing_token:
            attempt.status = "failed"
            attempt.error_code = error_code[:64]
            attempt.error_detail = error_detail[:500]
            attempt.completed_at = now
        execs = repo.get_tool_execution_by_job(job_id=job_id, workspace_id=workspace_id)
        for ex in execs:
            if ex.status in (ToolExecutionStatus.QUEUED.value, ToolExecutionStatus.RUNNING.value):
                ex.status = ToolExecutionStatus.FAILED.value
                ex.error_code = error_code[:64]
                ex.error_detail = error_detail[:500]
                ex.completed_at = now
        if execs:
            pv = repo.get_plan_version_by_id_and_scope(
                plan_version_id=execs[0].plan_version_id, workspace_id=workspace_id
            )
            if pv is not None:
                pv.status = PlanVersionStatus.FAILED.value
                pv.row_version += 1
                pv.updated_at = now
                plan = repo.get_plan_by_id_and_scope(
                    plan_id=pv.analytical_plan_id, workspace_id=workspace_id
                )
                if plan is not None:
                    plan.status = AnalyticalPlanStatus.FAILED.value
                    plan.row_version += 1
                    plan.updated_at = now
            wf = (
                prep_repo.get_workflow_by_id_and_scope(
                    workflow_id=execs[0].workflow_id, workspace_id=workspace_id
                )
                if execs[0].workflow_id is not None
                else None
            )
            if wf is not None:
                wf.status = "failed"
                wf.row_version += 1
                wf.updated_at = now

    # ------------------------------------------------------------------
    # Read-only executions, results, methodology, export & validations
    # ------------------------------------------------------------------
    def list_workflow_executions(
        self, current_user: AuthenticatedUser, *, workflow_id: str
    ) -> ToolExecutionListResponse:
        wf_id = _validate_uuid(workflow_id, "workflow_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            prep_repo = PreprocessingRepository(session)
            wf = prep_repo.get_workflow_by_id_and_scope(
                workflow_id=wf_id, workspace_id=workspace.id
            )
            if wf is None:
                raise ResourceNotFoundError("Workflow was not found.")
            rows = AnalyticalRepository(session).list_workflow_tool_executions(
                workflow_id=wf_id, workspace_id=workspace.id
            )
            return ToolExecutionListResponse(items=tuple(_to_execution_read(r) for r in rows))

    def get_tool_execution(
        self, current_user: AuthenticatedUser, *, execution_id: str
    ) -> ToolExecutionRead:
        eid = _validate_uuid(execution_id, "execution_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            row = AnalyticalRepository(session).get_tool_execution_by_id_and_scope(
                execution_id=eid, workspace_id=workspace.id
            )
            if row is None:
                raise ResourceNotFoundError("Tool execution was not found.")
            return _to_execution_read(row)

    def list_workflow_results(
        self, current_user: AuthenticatedUser, *, workflow_id: str
    ) -> AnalyticalResultListResponse:
        wf_id = _validate_uuid(workflow_id, "workflow_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            wf = PreprocessingRepository(session).get_workflow_by_id_and_scope(
                workflow_id=wf_id, workspace_id=workspace.id
            )
            if wf is None:
                raise ResourceNotFoundError("Workflow was not found.")
            rows = AnalyticalRepository(session).list_workflow_results(
                workflow_id=wf_id, workspace_id=workspace.id
            )
            return AnalyticalResultListResponse(items=tuple(_to_result_read(r) for r in rows))

    def get_analytical_result(
        self, current_user: AuthenticatedUser, *, result_id: str
    ) -> AnalyticalResultRead:
        rid = _validate_uuid(result_id, "result_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            row = AnalyticalRepository(session).get_result_by_id_and_scope(
                result_id=rid, workspace_id=workspace.id
            )
            if row is None:
                raise ResourceNotFoundError("Analytical result was not found.")
            return _to_result_read(row)

    def get_result_methodology(
        self, current_user: AuthenticatedUser, *, result_id: str
    ) -> AnalyticalResultMethodologyRead:
        rid = _validate_uuid(result_id, "result_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            repo = AnalyticalRepository(session)
            row = repo.get_result_by_id_and_scope(result_id=rid, workspace_id=workspace.id)
            if row is None:
                raise ResourceNotFoundError("Analytical result was not found.")
            pv = repo.get_plan_version_by_id_and_scope(
                plan_version_id=row.plan_version_id, workspace_id=workspace.id
            )
            assumptions = tuple(json.loads(pv.assumptions_json)) if pv else ()
            return AnalyticalResultMethodologyRead(
                result_id=row.id,
                tool_id=row.tool_id,
                tool_version=row.tool_version,
                method_name=row.method_name,
                governance_status=cast(ResultGovernanceStatus, row.governance_status),
                dataset_version_id=row.dataset_version_id,
                dataset_sha256=row.dataset_sha256,
                plan_version_id=row.plan_version_id,
                assumptions=assumptions,
                warnings=tuple(json.loads(row.warnings_json)),
                undefined_explanations=tuple(json.loads(row.undefined_explanations_json)),
                reproducibility=json.loads(row.reproducibility_json),
                interpretation_disclaimer=_INTERPRETATION_DISCLAIMER,
                limitations=(
                    "Gate G3 insight/deliverable approval is deferred to a later phase.",
                    "Conditional V1 statistical tests and regression models remain disabled.",
                ),
            )

    def export_result_json(
        self, current_user: AuthenticatedUser, *, result_id: str
    ) -> dict[str, Any]:
        """Return structured JSON export after verifying stored canonical result SHA-256."""
        read = self.get_analytical_result(current_user, result_id=result_id)
        recomputed_sha = _compute_result_sha256(
            tool_id=read.tool_id,
            tool_version=read.tool_version,
            dataset_sha256=read.dataset_sha256,
            values=read.values,
            units=read.units,
            undefined_explanations=[dict(u) for u in read.undefined_explanations],
            warnings=[dict(w) for w in read.warnings],
            governance_status=read.governance_status,
        )
        if recomputed_sha != read.result_sha256:
            raise ArtifactIntegrityError(
                "Persisted analytical result failed SHA-256 integrity verification."
            )
        return {
            "export_format": "analystflow_analytical_result_v1",
            "approved_for_publication": False,
            "result": read.model_dump(mode="json"),
        }

    def list_workflow_validation_reports(
        self, current_user: AuthenticatedUser, *, workflow_id: str
    ) -> ValidationReportListResponse:
        wf_id = _validate_uuid(workflow_id, "workflow_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            wf = PreprocessingRepository(session).get_workflow_by_id_and_scope(
                workflow_id=wf_id, workspace_id=workspace.id
            )
            if wf is None:
                raise ResourceNotFoundError("Workflow was not found.")
            rows = AnalyticalRepository(session).list_workflow_validation_reports(
                workflow_id=wf_id, workspace_id=workspace.id
            )
            return ValidationReportListResponse(items=tuple(_to_report_read(r) for r in rows))

    def get_validation_report(
        self, current_user: AuthenticatedUser, *, report_id: str
    ) -> ValidationReportRead:
        rid = _validate_uuid(report_id, "report_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            row = AnalyticalRepository(session).get_validation_report_by_id_and_scope(
                report_id=rid, workspace_id=workspace.id
            )
            if row is None:
                raise ResourceNotFoundError("Validation report was not found.")
            return _to_report_read(row)

    def list_validation_checks(
        self, current_user: AuthenticatedUser, *, report_id: str
    ) -> ValidationCheckListResponse:
        rid = _validate_uuid(report_id, "report_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            repo = AnalyticalRepository(session)
            rep = repo.get_validation_report_by_id_and_scope(
                report_id=rid, workspace_id=workspace.id
            )
            if rep is None:
                raise ResourceNotFoundError("Validation report was not found.")
            rows = repo.list_validation_checks(report_id=rep.id)
            return ValidationCheckListResponse(items=tuple(_to_check_read(r) for r in rows))
