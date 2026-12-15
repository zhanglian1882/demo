"""租户仓储（非租户隔离域，平台级）。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from compliance_core.enums import TenantStatus
from compliance_core.models import Tenant


class TenantRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, *, name: str, slug: str, settings: dict | None = None) -> Tenant:
        tenant = Tenant(
            name=name,
            slug=slug,
            status=TenantStatus.ACTIVE.value,
            settings=settings or {},
        )
        self.session.add(tenant)
        self.session.flush()
        return tenant

    def get(self, tenant_id: str) -> Tenant | None:
        return self.session.get(Tenant, tenant_id)

    def get_by_slug(self, slug: str) -> Tenant | None:
        return self.session.scalar(select(Tenant).where(Tenant.slug == slug))

    def list(self, *, limit: int = 100, offset: int = 0) -> list[Tenant]:
        stmt = select(Tenant).order_by(Tenant.created_at).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def is_active(self, tenant_id: str) -> bool:
        tenant = self.get(tenant_id)
        return tenant is not None and tenant.status == TenantStatus.ACTIVE.value
