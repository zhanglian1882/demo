"""任务仓储与队列。

JobRepository 面向 API（租户隔离）；JobQueue 面向 Worker（跨租户领取，
但领取后仍以 job.tenant_id 为准写审计与结果，不做跨租户数据拼接）。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from compliance_core.enums import JobStatus
from compliance_core.job_state import InvalidJobTransition, ensure_transition, is_terminal
from compliance_core.models import Job
from compliance_core.repositories.base import TenantScopedRepository


class JobRepository(TenantScopedRepository):
    def create(
        self,
        *,
        job_type: str,
        project_id: str | None = None,
        payload: dict | None = None,
        created_by: str | None = None,
    ) -> Job:
        job = Job(
            tenant_id=self.tenant_id,
            project_id=project_id,
            job_type=job_type,
            status=JobStatus.QUEUED.value,
            payload=payload or {},
            created_by=created_by,
        )
        self.session.add(job)
        self.session.flush()
        return job

    def get(self, job_id: str) -> Job | None:
        return self.session.scalars(self._scoped(Job).where(Job.id == job_id)).one_or_none()

    def list(
        self,
        *,
        project_id: str | None = None,
        status: JobStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Job]:
        stmt = self._scoped(Job)
        if project_id is not None:
            stmt = stmt.where(Job.project_id == project_id)
        if status is not None:
            stmt = stmt.where(Job.status == status.value)
        stmt = stmt.order_by(Job.created_at.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def cancel(self, job: Job) -> Job:
        """取消任务。

        已处于终态（SUCCEEDED/FAILED/CANCELLED）的任务不可再取消，抛 InvalidJobTransition；
        状态机本身把"同状态"视为幂等，但取消操作对终态必须显式失败，避免掩盖误操作。
        """
        current = JobStatus(job.status)
        if is_terminal(current):
            raise InvalidJobTransition(current, JobStatus.CANCELLED)
        ensure_transition(current, JobStatus.CANCELLED)
        job.status = JobStatus.CANCELLED.value
        return job


class JobQueue:
    """Worker 侧队列操作，跨租户可见，但不是业务查询入口。"""

    def __init__(self, session: Session) -> None:
        self.session = session

    def claim_next(self) -> Job | None:
        """领取最早的 QUEUED 任务并置为 RUNNING。

        单实例 Worker 使用「先查后改」；多 Worker 并发场景需改用
        PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED`（Task 7 运维加固项）。
        """
        stmt = (
            select(Job)
            .where(Job.status == JobStatus.QUEUED.value)
            .order_by(Job.created_at)
            .limit(1)
        )
        job = self.session.scalars(stmt).first()
        if job is None:
            return None
        job.mark_running()
        self.session.flush()
        return job

    def get(self, job_id: str) -> Job | None:
        return self.session.get(Job, job_id)
