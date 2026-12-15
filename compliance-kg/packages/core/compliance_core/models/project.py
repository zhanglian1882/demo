"""项目：租户下的业务聚合根，任务、文档、筛查均挂在项目上。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from compliance_core.enums import ProjectStatus
from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id

if TYPE_CHECKING:  # pragma: no cover
    from compliance_core.models.tenant import Tenant


class Project(Base, TimestampMixin):
    __tablename__ = "projects"
    __table_args__ = (
        Index("ix_projects_tenant_created", "tenant_id", "created_at"),
        Index("ix_projects_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # 租户内业务编号，可空；非空时租户内唯一
    code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 绑定的领域包 packId（第一阶段固定 audit，后续可多领域包）
    domain_pack_id: Mapped[str] = mapped_column(String(64), nullable=False, default="audit")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ProjectStatus.ACTIVE.value
    )
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)

    tenant: Mapped["Tenant"] = relationship(back_populates="projects")
