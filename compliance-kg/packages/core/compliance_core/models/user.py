"""用户与租户成员关系。

第一阶段不实现 OIDC/RBAC 全量能力，只保留用户归属租户与角色字段，
供审计日志记录操作人；角色取值由平台侧常量约束，后续接入权限模块。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id

if TYPE_CHECKING:  # pragma: no cover
    from compliance_core.models.tenant import Tenant


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "email", name="uq_users_tenant_email"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # OWNER / ADMIN / AUDITOR / REVIEWER / VIEWER
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="AUDITOR")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    tenant: Mapped["Tenant"] = relationship(back_populates="users")
