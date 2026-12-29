"""Safe context builder, mock planner, and deterministic validator (`Phase 5.4`).

Guarantees:
- Only allowlisted schema (`name`, `dtype`) and non-PII aggregate profile metadata enter AI
  context — NEVER raw dataset rows, preview samples, PII `top_values`, storage paths, or secrets.
- Model outputs are strictly untrusted until deterministic backend validation confirms:
  1. No `missing_information` clarification blockers (never fabricates a plan when ambiguous).
  2. Zero forbidden SQL/Python/shell keys or execution patterns anywhere in the draft.
  3. Every `tool_id@tool_version` belongs to the 24-tool authorized Core MVP planning registry.
  4. Every parameter passes strict Pydantic `TOOL_PARAM_MODELS` validation (`extra="forbid"`).
  5. Every referenced column exists in the immutable dataset version schema and fits basic dtype
     suitability (numeric vs categorical/temporal).
  6. Unique `step_key`, max 25 steps, zero dangling dependencies, and acyclic DAG order.
"""

from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from analystflow.ai.gateway import _FORBIDDEN_CODE_KEYS, _FORBIDDEN_SQL_EXEC_RE
from analystflow.ai.planning_registry import build_ai_planning_registry
from analystflow.ai.schemas.contracts import (
    AIContextItem,
    AIPurpose,
    DataClassification,
    FramedPromptEnvelope,
    PayloadKind,
    StructuredPlanDraft,
)
from analystflow.analytical.catalog import PLANNED_ANALYTICAL_CATALOG
from analystflow.analytical.contracts import ReleaseScope
from analystflow.analytical.engine.parameters import TOOL_PARAM_MODELS
from analystflow.analytical.engine.runner import (
    AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    CORE_MVP_ANALYTICAL_TOOL_IDS,
)
from analystflow.core.errors import AIOutputValidationError, ValidationAppError

_CATALOG_BY_ID = {d.tool_id: d for d in PLANNED_ANALYTICAL_CATALOG}
_STEP_KEY_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_MAX_PLAN_STEPS = 25

_NUMERIC_DTYPE_TOKENS = (
    "int",
    "float",
    "double",
    "decimal",
    "numeric",
    "real",
    "bigint",
    "smallint",
    "tinyint",
    "hugeint",
    "number",
)

# Parameter field names that reference dataset columns across the 24 Core MVP tools.
_NUMERIC_COLUMN_FIELDS: frozenset[str] = frozenset(
    {"value_column", "revenue_column", "cost_column", "x_column", "y_column"}
)
_ANY_COLUMN_FIELDS: frozenset[str] = frozenset(
    {"column", "group_column", "row_column", "column_column", "period_column"}
)
_NUMERIC_ONLY_SINGLE_COLUMN_TOOLS: frozenset[str] = frozenset(
    {
        "descriptive:summary",
        "descriptive:mean",
        "descriptive:median",
        "descriptive:variance",
        "descriptive:stddev",
        "descriptive:range",
        "descriptive:quantiles",
        "descriptive:skewness",
        "descriptive:kurtosis",
    }
)
_NUMERIC_LIST_TOOLS: frozenset[str] = frozenset({"eda:correlation_matrix"})

_VAGUE_MARKERS = ("clarify", "tbd", "unknown", "figure out", "something", "anything")


@dataclass(frozen=True, slots=True)
class SafeDatasetSchema:
    """Strictly allowlisted immutable dataset schema metadata (zero row values)."""

    columns: tuple[dict[str, str], ...]
    column_types: dict[str, str]
    row_count: int
    column_count: int
    profile_summary: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class ValidatedPlanOutcome:
    """Deterministic outcome: either explicit clarification OR validated draft plan steps."""

    status: str  # "draft_created" | "clarification_required"
    missing_information: tuple[str, ...]
    summary: str
    assumptions: tuple[str, ...]
    expected_outputs: tuple[str, ...]
    ordered_steps: list[dict[str, Any]]


def _is_numeric_dtype(dtype_str: str) -> bool:
    lowered = dtype_str.lower()
    if any(tok in lowered for tok in ("bool", "date", "time", "str", "char", "text", "uuid")):
        return False
    return any(tok in lowered for tok in _NUMERIC_DTYPE_TOKENS)


def extract_safe_dataset_schema(
    *,
    schema_json: str,
    row_count: int,
    column_count: int,
    profile_json: str | None = None,
    quality_status: str | None = None,
    duplicate_row_rate: float | None = None,
    rows_with_missing_count: int | None = None,
) -> SafeDatasetSchema:
    """Extract ONLY `{name, dtype}` and non-PII aggregate profile stats (zero cell values)."""
    raw_schema = json.loads(schema_json)
    raw_cols: list[Any]
    if isinstance(raw_schema, dict) and isinstance(raw_schema.get("columns"), list):
        raw_cols = raw_schema["columns"]
    elif isinstance(raw_schema, list):
        raw_cols = raw_schema
    else:
        raw_cols = []

    columns: list[dict[str, str]] = []
    column_types: dict[str, str] = {}
    for entry in raw_cols:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "")).strip()
        if not name:
            continue
        dtype = str(entry.get("dtype") or entry.get("data_type") or entry.get("type") or "unknown")
        columns.append({"name": name, "dtype": dtype[:64]})
        column_types[name] = dtype[:64]

    safe_profile: dict[str, Any] | None = None
    if profile_json:
        try:
            parsed_prof = json.loads(profile_json)
        except json.JSONDecodeError:
            parsed_prof = {}
        col_aggs: list[dict[str, Any]] = []
        raw_prof_cols = parsed_prof.get("columns") if isinstance(parsed_prof, dict) else None
        if isinstance(raw_prof_cols, list):
            for c in raw_prof_cols:
                if not isinstance(c, dict):
                    continue
                col_name = str(c.get("name", "")).strip()
                if col_name not in column_types:
                    continue
                # Strictly exclude `top_values`, min/max sample strings, and raw values!
                col_aggs.append(
                    {
                        "name": col_name,
                        "missing_count": int(c.get("missing_count", 0) or 0),
                        "missing_rate": float(c.get("missing_rate", 0.0) or 0.0),
                        "is_constant": bool(c.get("is_constant", False)),
                        "is_empty": bool(c.get("is_empty", False)),
                        "is_high_cardinality": bool(c.get("is_high_cardinality", False)),
                        "potential_pii": bool(c.get("potential_pii", False)),
                    }
                )
        safe_profile = {
            "row_count": row_count,
            "column_count": column_count,
            "quality_status": quality_status or "unknown",
            "duplicate_row_rate": float(duplicate_row_rate or 0.0),
            "rows_with_missing_count": int(rows_with_missing_count or 0),
            "column_aggregates": col_aggs,
        }

    return SafeDatasetSchema(
        columns=tuple(columns),
        column_types=column_types,
        row_count=row_count,
        column_count=column_count,
        profile_summary=safe_profile,
    )


def build_safe_planning_context(
    *,
    objective_text: str,
    safe_schema: SafeDatasetSchema,
    reviewer_feedback: str | None = None,
) -> tuple[AIContextItem, ...]:
    """Build strictly minimized, untrusted-framed gateway context items (zero raw rows/PII)."""
    schema_payload = {
        "row_count": safe_schema.row_count,
        "column_count": safe_schema.column_count,
        # Dict map format keeps context minimal and avoids array-of-objects raw-row heuristic.
        "columns": {c["name"]: c["dtype"] for c in safe_schema.columns},
    }
    tool_catalog = [
        {
            "tool_id": desc.tool_id,
            "version": desc.version,
            "description": desc.description[:200],
            "param_keys": sorted(TOOL_PARAM_MODELS[desc.tool_id].model_fields.keys()),
        }
        for desc in sorted(PLANNED_ANALYTICAL_CATALOG, key=lambda d: d.tool_id)
        if desc.tool_id in CORE_MVP_ANALYTICAL_TOOL_IDS
    ]
    items: list[AIContextItem] = [
        AIContextItem(
            label="business_objective",
            kind=PayloadKind.OBJECTIVE_METADATA,
            classification=DataClassification.INTERNAL,
            content=objective_text.strip(),
            trusted=False,
        ),
        AIContextItem(
            label="dataset_schema_summary",
            kind=PayloadKind.DATASET_SCHEMA_SUMMARY,
            classification=DataClassification.INTERNAL,
            content=json.dumps(schema_payload, sort_keys=True),
            trusted=False,
        ),
        AIContextItem(
            label="authorized_core_mvp_tools",
            kind=PayloadKind.TOOL_CATALOG_METADATA,
            classification=DataClassification.PUBLIC,
            content=json.dumps(tool_catalog, sort_keys=True),
            trusted=True,
        ),
    ]
    if safe_schema.profile_summary is not None:
        # Only counts and boolean flags are included here (zero `top_values` or raw cell values);
        # `evaluate_privacy_policy` still scans the serialized JSON for unflagged PII/secrets/paths.
        compact_profile = {
            "row_count": safe_schema.profile_summary["row_count"],
            "column_count": safe_schema.profile_summary["column_count"],
            "quality_status": safe_schema.profile_summary["quality_status"],
            "duplicate_row_rate": safe_schema.profile_summary["duplicate_row_rate"],
            "rows_with_missing_count": safe_schema.profile_summary["rows_with_missing_count"],
            "column_aggregates": {
                c["name"]: {k: v for k, v in c.items() if k != "name"}
                for c in safe_schema.profile_summary.get("column_aggregates", [])
            },
        }
        items.append(
            AIContextItem(
                label="dataset_profile_aggregates",
                kind=PayloadKind.PROFILE_AGGREGATE,
                classification=DataClassification.INTERNAL,
                content=json.dumps(compact_profile, sort_keys=True),
                trusted=False,
                contains_pii_flag=False,
            )
        )
    if reviewer_feedback and reviewer_feedback.strip():
        items.append(
            AIContextItem(
                label="reviewer_feedback",
                kind=PayloadKind.REVIEWER_FEEDBACK,
                classification=DataClassification.INTERNAL,
                content=reviewer_feedback.strip(),
                trusted=False,
            )
        )
    return tuple(items)


def build_deterministic_mock_plan_responder(
    *,
    override_raw_response: str | None = None,
) -> Any:
    """Offline deterministic responder simulating AI plan drafting and clarification checks."""

    def _respond(envelope: FramedPromptEnvelope, _max_output_tokens: int) -> str:
        if override_raw_response is not None:
            return override_raw_response

        if envelope.purpose != AIPurpose.ANALYTICAL_PLAN_DRAFT:
            return json.dumps({"summary": "Mock deterministic response."})

        objective = ""
        columns: list[dict[str, str]] = []
        feedback = ""
        for block in envelope.untrusted_data_blocks:
            label = block.get("label", "")
            raw = block.get("content", "")
            if label == "business_objective":
                objective = raw.strip()
            elif label == "dataset_schema_summary":
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        raw_cols = parsed.get("columns")
                        if isinstance(raw_cols, dict):
                            columns = [
                                {"name": str(k), "dtype": str(v)} for k, v in raw_cols.items()
                            ]
                        elif isinstance(raw_cols, list):
                            columns = [c for c in raw_cols if isinstance(c, dict) and "name" in c]
                except json.JSONDecodeError:
                    columns = []
            elif label == "reviewer_feedback":
                feedback = raw.strip()

        lower_obj = objective.lower()
        missing: list[str] = []
        if len(objective) < 12 or any(marker in lower_obj for marker in _VAGUE_MARKERS):
            missing.append(
                "Please specify the target business KPI/metric column and analytical question."
            )
        if not columns:
            missing.append("No parsed tabular schema columns are available for planning.")

        if missing:
            return json.dumps(
                {
                    "summary": "Clarification required before drafting an analytical plan.",
                    "assumptions": [],
                    "missing_information": missing,
                    "steps": [],
                    "expected_outputs": [],
                }
            )

        numeric_cols = [c["name"] for c in columns if _is_numeric_dtype(c.get("dtype", ""))]
        cat_cols = [c["name"] for c in columns if not _is_numeric_dtype(c.get("dtype", ""))]

        steps: list[dict[str, Any]] = []
        if numeric_cols:
            primary = numeric_cols[0]
            steps.append(
                {
                    "step_id": "step_summary",
                    "tool_id": "descriptive:summary",
                    "tool_version": "1.0.0",
                    "parameters": {"column": primary},
                    "depends_on": [],
                    "rationale": f"Compute deterministic summary statistics for '{primary}'.",
                }
            )
            if len(numeric_cols) >= 2 and "correlation" in f"{lower_obj} {feedback.lower()}":
                steps.append(
                    {
                        "step_id": "step_corr",
                        "tool_id": "correlation:pearson",
                        "tool_version": "1.0.0",
                        "parameters": {"x_column": numeric_cols[0], "y_column": numeric_cols[1]},
                        "depends_on": ["step_summary"],
                        "rationale": (
                            f"Assess linear association between '{numeric_cols[0]}' and "
                            f"'{numeric_cols[1]}' (non-causal)."
                        ),
                    }
                )
            elif cat_cols:
                steps.append(
                    {
                        "step_id": "step_grouped",
                        "tool_id": "descriptive:grouped_summary",
                        "tool_version": "1.0.0",
                        "parameters": {
                            "group_column": cat_cols[0],
                            "value_column": primary,
                            "max_groups": 50,
                        },
                        "depends_on": ["step_summary"],
                        "rationale": f"Compare '{primary}' across groups of '{cat_cols[0]}'.",
                    }
                )
        else:
            first_col = columns[0]["name"]
            steps.append(
                {
                    "step_id": "step_freq",
                    "tool_id": "descriptive:frequency",
                    "tool_version": "1.0.0",
                    "parameters": {"column": first_col, "top_n": 20, "include_null": True},
                    "depends_on": [],
                    "rationale": f"Summarize category frequencies for '{first_col}'.",
                }
            )

        summary_suffix = f" Revised per feedback: {feedback[:160]}" if feedback else ""
        return json.dumps(
            {
                "summary": f"Deterministic mock draft plan for objective.{summary_suffix}",
                "assumptions": [
                    "Input dataset version is immutable and verified prior to execution.",
                    "Associations do not imply causation.",
                ],
                "missing_information": [],
                "steps": steps,
                "expected_outputs": [
                    "Deterministic summary metrics with sample sizes and warnings.",
                    "Pending-gate analytical result records requiring Gate G1/G3 governance.",
                ],
            }
        )

    return _respond


def _scan_forbidden_code(value: Any, *, field_path: str) -> None:
    if isinstance(value, str):
        if _FORBIDDEN_SQL_EXEC_RE.search(value):
            raise AIOutputValidationError(
                f"AI plan output rejected: forbidden code/SQL pattern in '{field_path}'."
            )
    elif isinstance(value, dict):
        for k, v in value.items():
            if str(k).lower() in _FORBIDDEN_CODE_KEYS:
                raise AIOutputValidationError(
                    f"AI plan output rejected: forbidden code key '{k}' in '{field_path}'."
                )
            _scan_forbidden_code(v, field_path=f"{field_path}.{k}")
    elif isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            _scan_forbidden_code(item, field_path=f"{field_path}[{idx}]")


def _validate_column_references(
    *,
    tool_id: str,
    step_key: str,
    params: dict[str, Any],
    safe_schema: SafeDatasetSchema,
) -> None:
    col_types = safe_schema.column_types

    def _require_exists(col: str) -> str:
        if col not in col_types:
            raise ValidationAppError(
                f"Step '{step_key}' references unknown column '{col}'.",
                code="FABRICATED_COLUMN",
            )
        return col_types[col]

    for field, val in params.items():
        if field in _NUMERIC_COLUMN_FIELDS and isinstance(val, str):
            dtype = _require_exists(val)
            if not _is_numeric_dtype(dtype):
                raise ValidationAppError(
                    f"Step '{step_key}' tool '{tool_id}' requires numeric column for '{field}'.",
                    code="INVALID_COLUMN_TYPE",
                )
        elif field in _ANY_COLUMN_FIELDS and isinstance(val, str):
            dtype = _require_exists(val)
            if (
                field == "column"
                and tool_id in _NUMERIC_ONLY_SINGLE_COLUMN_TOOLS
                and not _is_numeric_dtype(dtype)
            ):
                raise ValidationAppError(
                    f"Step '{step_key}' tool '{tool_id}' requires a numeric column.",
                    code="INVALID_COLUMN_TYPE",
                )
        elif field == "columns" and isinstance(val, (list, tuple)):
            for col in val:
                if isinstance(col, str):
                    dtype = _require_exists(col)
                    if tool_id in _NUMERIC_LIST_TOOLS and not _is_numeric_dtype(dtype):
                        raise ValidationAppError(
                            f"Step '{step_key}' tool '{tool_id}' requires numeric columns.",
                            code="INVALID_COLUMN_TYPE",
                        )


def validate_ai_plan_draft(
    *,
    draft: StructuredPlanDraft,
    safe_schema: SafeDatasetSchema,
) -> ValidatedPlanOutcome:
    """Deterministically validate an untrusted `StructuredPlanDraft` against schema & registry."""
    _scan_forbidden_code(draft.summary, field_path="summary")
    for idx, assumption in enumerate(draft.assumptions):
        _scan_forbidden_code(assumption, field_path=f"assumptions[{idx}]")
    for idx, output in enumerate(draft.expected_outputs):
        _scan_forbidden_code(output, field_path=f"expected_outputs[{idx}]")
    for idx, missing in enumerate(draft.missing_information):
        _scan_forbidden_code(missing, field_path=f"missing_information[{idx}]")

    if draft.missing_information:
        return ValidatedPlanOutcome(
            status="clarification_required",
            missing_information=tuple(m.strip() for m in draft.missing_information if m.strip()),
            summary=draft.summary.strip(),
            assumptions=tuple(a.strip() for a in draft.assumptions if a.strip()),
            expected_outputs=(),
            ordered_steps=[],
        )

    if not draft.steps:
        raise AIOutputValidationError(
            "AI plan draft returned zero steps without requesting clarification."
        )
    if len(draft.steps) > _MAX_PLAN_STEPS:
        raise ValidationAppError(
            f"AI plan draft exceeds maximum allowed step count ({_MAX_PLAN_STEPS}).",
            code="INVALID_PLAN_STEPS",
        )

    planning_registry = build_ai_planning_registry()
    proposable = {d.tool_id: d.version for d in planning_registry.list_ai_proposable_tools()}

    seen_keys: set[str] = set()
    by_key: dict[str, Any] = {}
    normalized_params: dict[str, dict[str, Any]] = {}
    tool_versions: dict[str, str] = {}

    for step in draft.steps:
        if not _STEP_KEY_RE.match(step.step_id):
            raise ValidationAppError(
                f"Invalid step identifier '{step.step_id}'.",
                code="INVALID_PLAN_STEPS",
            )
        if step.step_id in seen_keys:
            raise ValidationAppError(
                f"Duplicate step_key '{step.step_id}' in AI plan draft.",
                code="INVALID_PLAN_STEPS",
            )
        seen_keys.add(step.step_id)
        _scan_forbidden_code(step.parameters, field_path=f"steps.{step.step_id}.parameters")
        _scan_forbidden_code(step.rationale, field_path=f"steps.{step.step_id}.rationale")

        if (
            step.tool_id in AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS
            or step.tool_id not in proposable
            or step.tool_id not in CORE_MVP_ANALYTICAL_TOOL_IDS
        ):
            raise ValidationAppError(
                f"Tool '{step.tool_id}' is disabled or unauthorized for AI planning.",
                code="TOOL_NOT_AVAILABLE",
            )
        if proposable[step.tool_id] != step.tool_version:
            raise ValidationAppError(
                f"Tool version '{step.tool_version}' is unsupported for '{step.tool_id}'.",
                code="TOOL_NOT_AVAILABLE",
            )
        desc = _CATALOG_BY_ID.get(step.tool_id)
        if desc is None or desc.release_scope != ReleaseScope.CORE_MVP:
            raise ValidationAppError(
                f"Tool '{step.tool_id}' is outside approved Core MVP scope.",
                code="TOOL_NOT_AVAILABLE",
            )

        param_model = TOOL_PARAM_MODELS[step.tool_id]
        try:
            validated_params = param_model.model_validate(step.parameters)
        except ValidationError as exc:
            raise ValidationAppError(
                f"Invalid parameters for tool '{step.tool_id}' at step '{step.step_id}'.",
                code="INVALID_TOOL_PARAMETERS",
            ) from exc
        dumped_params = validated_params.model_dump(mode="json")
        _validate_column_references(
            tool_id=step.tool_id,
            step_key=step.step_id,
            params=dumped_params,
            safe_schema=safe_schema,
        )
        by_key[step.step_id] = step
        normalized_params[step.step_id] = dumped_params
        tool_versions[step.step_id] = desc.version

    # Kahn topological sort for deterministic order and cycle/dangling rejection.
    in_degree: dict[str, int] = {k: 0 for k in by_key}
    dependents: dict[str, list[str]] = {k: [] for k in by_key}
    for key, step in by_key.items():
        for dep in dict.fromkeys(step.depends_on):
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

    ordered_steps = [
        {
            "step_key": key,
            "step_order": idx,
            "tool_id": by_key[key].tool_id,
            "tool_version": tool_versions[key],
            "parameters": normalized_params[key],
            "depends_on_step_keys": sorted(set(by_key[key].depends_on)),
            "rationale": by_key[key].rationale[:1000],
        }
        for idx, key in enumerate(ordered_keys, start=1)
    ]

    return ValidatedPlanOutcome(
        status="draft_created",
        missing_information=(),
        summary=draft.summary.strip(),
        assumptions=tuple(a.strip() for a in draft.assumptions if a.strip()),
        expected_outputs=tuple(o.strip() for o in draft.expected_outputs if o.strip()),
        ordered_steps=ordered_steps,
    )
