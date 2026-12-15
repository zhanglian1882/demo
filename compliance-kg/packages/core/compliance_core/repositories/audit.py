"""审计日志仓储（租户隔离，只增不改）。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from compliance_core.models import AuditLog
from compliance_core.repositories.base import TenantScopedRepository


class AuditLogRepository(TenantScopedRepository):
    def record(
        self,
        *,
        action: str,
        object_type: str,
        object_id: str | None = None,
        detail: dict | None = None,
        actor_id: str | None = None,
    ) -> AuditLog:
        log = AuditLog(
            tenant_id=self.tenant_id,
            actor_id=actor_id,
            action=action,
            object_type=object_type,
            object_id=object_id,
            detail=detail or {},
        )
        self.session.add(log)
        self.session.flush()
        return log

    def list(self, *, limit: int = 100, offset: int = 0) -> list[AuditLog]:
        stmt = (
            self._scoped(AuditLog)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt))


def record_audit(
    session: Session,
    *,
    tenant_id: str,
    action: str,
    object_type: str,
    object_id: str | None = None,
    detail: dict | None = None,
    actor_id: str | None = None,
) -> AuditLog:
    """便捷函数，供 Worker 等无请求上下文的场景使用。"""
    return AuditLogRepository(session, tenant_id).record(
        action=action,
        object_type=object_type,
        object_id=object_id,
        detail=detail,
        actor_id=actor_id,
    )
