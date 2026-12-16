"""PostgreSQL 行级安全（RLS）的请求上下文注入。

约定：
- 迁移 0008 对含 tenant_id 的表启用 `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`，
  策略条件是 `tenant_id = current_setting('app.tenant_id', true)`；
- 每个请求解析出租户后执行 `SET LOCAL app.tenant_id = '<tenant>'`，事务结束自动失效；
- SQLite 没有 RLS，本函数直接返回 False（此时隔离仍由仓储层保证，测试只验证仓储层）。

`SET LOCAL` 不支持绑定参数，因此 tenant_id 必须经过白名单字符校验后再拼接。
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

_TENANT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NEVER_TENANT = "__rls_unset__"


def ensure_safe_tenant_id(tenant_id: str) -> str:
    if not _TENANT_ID_PATTERN.match(tenant_id or ""):
        raise ValueError(f"非法 tenant_id: {tenant_id!r}")
    return tenant_id


def tenant_policy_statements(table: str, *, column: str = "tenant_id") -> list[str]:
    """生成单表的 RLS 语句（迁移与离线校验共用同一份文本）。"""
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"DROP POLICY IF EXISTS tenant_isolation ON {table}",
        (
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING ({column} = current_setting('app.tenant_id', true)) "
            f"WITH CHECK ({column} = current_setting('app.tenant_id', true))"
        ),
    ]


def is_postgres(session: Session) -> bool:
    bind = session.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


def apply_tenant_setting(session: Session, tenant_id: str | None) -> bool:
    """在 PostgreSQL 事务内注入 app.tenant_id；SQLite 返回 False（不适用）。"""
    if not is_postgres(session):
        return False
    if tenant_id is None:
        # 显式清空，避免连接池复用上残留的租户上下文（current_setting(..., true) 返回空串）
        session.exec_driver_sql(f"SET LOCAL app.tenant_id = '{_NEVER_TENANT}'")
        return True
    safe = ensure_safe_tenant_id(tenant_id)
    session.exec_driver_sql(f"SET LOCAL app.tenant_id = '{safe}'")
    return True
