"""项目仓储（租户隔离）。"""

from __future__ import annotations

from sqlalchemy import func, select

from compliance_core.models import Project
from compliance_core.repositories.base import TenantScopedRepository


class ProjectRepository(TenantScopedRepository):
    def create(
        self,
        *,
        name: str,
        code: str | None = None,
        description: str | None = None,
        domain_pack_id: str = "audit",
        created_by: str | None = None,
    ) -> Project:
        project = Project(
            tenant_id=self.tenant_id,
            name=name,
            code=code,
            description=description,
            domain_pack_id=domain_pack_id,
            created_by=created_by,
        )
        self.session.add(project)
        self.session.flush()
        return project

    def get(self, project_id: str) -> Project | None:
        """跨租户 id 一律返回 None，由上层转 404。"""
        stmt = self._scoped(Project).where(Project.id == project_id)
        return self.session.scalars(stmt).one_or_none()

    def get_by_code(self, code: str) -> Project | None:
        stmt = self._scoped(Project).where(Project.code == code)
        return self.session.scalars(stmt).first()

    def list(self, *, limit: int = 50, offset: int = 0) -> list[Project]:
        stmt = (
            self._scoped(Project)
            .order_by(Project.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(stmt))

    def count(self) -> int:
        stmt = (
            select(func.count())
            .select_from(Project)
            .where(Project.tenant_id == self.tenant_id)
        )
        return int(self.session.scalar(stmt) or 0)
