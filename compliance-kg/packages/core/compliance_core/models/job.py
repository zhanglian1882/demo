"""任务：所有长任务的统一作业记录。

设计约束：
- 任务状态统一走 JobStatus + job_state 状态机；
- job_type 采用 `<domain>.<action>` 命名（如 graph.smoke、ingestion.parse），由 Worker 注册表分派；
- payload/result 为 JSON 正本，便于重试与断点续跑。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from compliance_core.enums import JobStatus
from compliance_core.models.base import Base, TimestampMixin, utcnow
from compliance_core.models.tenant import new_id

_JOB_STATUS_VALUES = ", ".join(f"'{s.value}'" for s in JobStatus)


class Job(Base, TimestampMixin):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_JOB_STATUS_VALUES})", name="ck_jobs_status_valid"
        ),
        Index("ix_jobs_tenant_status", "tenant_id", "status"),
        Index("ix_jobs_queue", "status", "created_at"),
        Index("ix_jobs_tenant_project", "tenant_id", "project_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=JobStatus.QUEUED.value
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def status_enum(self) -> JobStatus:
        return JobStatus(self.status)

    def mark_running(self) -> None:
        self.status = JobStatus.RUNNING.value
        self.attempts += 1
        self.started_at = utcnow()

    def mark_finished(self, status: JobStatus, result: dict | None = None) -> None:
        self.status = status.value
        self.result = result
        self.finished_at = utcnow()
