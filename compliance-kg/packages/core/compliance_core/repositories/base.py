"""租户域仓储基类。"""

from __future__ import annotations

from typing import TypeVar

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from compliance_core.models import Base

ModelT = TypeVar("ModelT", bound=Base)


class TenantScopedRepository:
    """绑定单一租户的仓储基类。

    `_scoped()` 只能产出已带 `tenant_id = :tenant_id` 的 select，
    业务方法在此基础上叠加条件，从入口上消除"漏加租户过滤"的可能。
    """

    def __init__(self, session: Session, tenant_id: str) -> None:
        if not tenant_id:
            raise ValueError("tenant_id 不能为空：所有业务查询必须绑定租户上下文")
        self.session = session
        self.tenant_id = tenant_id

    def _scoped(self, model: type[ModelT]) -> Select:
        return select(model).where(model.tenant_id == self.tenant_id)  # type: ignore[attr-defined]
