"""SQLAlchemy ORM models for `workspaces` and `projects`."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from analystflow.infrastructure.database.base import Base, UTCDateTime


def _utc_now() -> datetime:
    return datetime.now(UTC)


class WorkspaceModel(Base):
    """Persistent single-owner personal workspace (`workspaces`)."""

    __tablename__ = "workspaces"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'suspended')", name="valid_status"),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    projects: Mapped[list[ProjectModel]] = relationship(
        back_populates="workspace",
        cascade="save-update, merge",
    )


class ProjectModel(Base):
    """Persistent Core MVP analytical project owned by a workspace (`projects`)."""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'active', 'deleted')", name="valid_status"),
        CheckConstraint(
            "domain IN ('general', 'sales', 'profitability', 'finance', "
            "'survey', 'churn', 'segmentation', 'forecasting', 'inventory')",
            name="valid_domain",
        ),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        Index(
            "ix_projects_workspace_created_id",
            "workspace_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    business_objective: Mapped[str] = mapped_column(String(2000), nullable=False)
    description: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    domain: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    workspace: Mapped[WorkspaceModel] = relationship(back_populates="projects")
