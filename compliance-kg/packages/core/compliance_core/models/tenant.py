"""租户：多租户隔离的根对象。"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from compliance_core.enums import TenantStatus
from compliance_core.models.base import Base, TimestampMixin

if TYPE_CHECKING:  # pragma: no cover
    from compliance_core.models.project import Project
    from compliance_core.models.user import User


def new_id() -> str:
    return str(uuid.uuid4())


class Tenant(Base, TimestampMixin):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TenantStatus.ACTIVE.value
    )
    # 预留配额/数据范围等 ABAC 属性；第一阶段只做租户级隔离
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict, nullable=False)

    users: Mapped[list["User"]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )
    projects: Mapped[list["Project"]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )
