"""Domain contracts for workspaces and Core MVP projects."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

WorkspaceStatus = Literal["active", "suspended"]
ProjectStatus = Literal["draft", "active", "deleted"]


class ProjectDomain(StrEnum):
    """Allowlisted analytical domains aligned with PRD.md representative cases."""

    GENERAL = "general"
    SALES = "sales"
    PROFITABILITY = "profitability"
    FINANCE = "finance"
    SURVEY = "survey"
    CHURN = "churn"
    SEGMENTATION = "segmentation"
    FORECASTING = "forecasting"
    INVENTORY = "inventory"


class WorkspaceRead(BaseModel):
    """Sanitized public representation of a personal workspace."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    owner_user_id: str
    name: str
    status: WorkspaceStatus
    row_version: int
    created_at: datetime
    updated_at: datetime


class WorkspaceListResponse(BaseModel):
    """Cursor-paginated workspace collection contract."""

    items: list[WorkspaceRead]
    cursor: str | None = None
    limit: int
    has_more: bool


class ProjectCreateRequest(BaseModel):
    """Validated project creation payload rejecting extra or privileged client fields."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    business_objective: str = Field(min_length=1, max_length=2000)
    description: str | None = Field(default=None, max_length=4000)
    domain: ProjectDomain = ProjectDomain.GENERAL

    @field_validator("name", "business_objective")
    @classmethod
    def _strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must contain non-whitespace text.")
        return cleaned

    @field_validator("description")
    @classmethod
    def _strip_optional_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class ProjectUpdateRequest(BaseModel):
    """Validated allowlisted project metadata update requiring `expected_row_version`."""

    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    business_objective: str | None = Field(default=None, min_length=1, max_length=2000)
    description: str | None = Field(default=None, max_length=4000)
    domain: ProjectDomain | None = None

    @field_validator("name", "business_objective")
    @classmethod
    def _strip_optional_required_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Updated field must not be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def _strip_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class ProjectRead(BaseModel):
    """Sanitized public project response schema excluding fake metrics or internal metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    name: str
    business_objective: str
    description: str | None
    domain: str
    status: ProjectStatus
    row_version: int
    created_at: datetime
    updated_at: datetime


class ProjectListResponse(BaseModel):
    """Cursor-paginated project collection contract (`API_SPECIFICATION.md`)."""

    items: list[ProjectRead]
    cursor: str | None = None
    limit: int
    has_more: bool


class ProjectDeleteResponse(BaseModel):
    """Controlled project soft-deletion outcome (`FR-PRJ-009`, `NFR-PRV-002`).

    Distinguishes logical deletion from physical artifact cleanup: `cleanup_status`
    reports `"pending_reconciliation"` whenever prior unshared artifact unlinks remain
    unresolved in durable audit records.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: str
    status: ProjectStatus
    already_deleted: bool = False
    pending_cleanup_count: int = Field(default=0, ge=0)
    cleanup_status: Literal["complete", "pending_reconciliation"] = "complete"
    released_quota_bytes: int = Field(default=0, ge=0)
    retained_audit_events_count: int = Field(default=0, ge=0)
