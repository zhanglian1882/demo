"""图存储抽象：健康检查 + 最小节点读写。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

# Neo4j 标签无法参数化，只能拼接；因此用白名单正则硬约束，杜绝 Cypher 注入。
_LABEL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")

# 由平台写入/管理的保留属性，调用方传入时忽略，避免覆盖租户隔离字段。
RESERVED_PROPERTIES = frozenset({"tenant_id", "node_key", "updated_at"})


def validate_label(label: str) -> str:
    if not isinstance(label, str) or not _LABEL_RE.match(label):
        raise ValueError(
            "非法图标签：仅允许字母开头、字母数字下划线，长度 1-64，例如 AuditClause"
        )
    return label


@dataclass(frozen=True)
class GraphHealth:
    backend: str
    available: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"backend": self.backend, "available": self.available, "detail": self.detail}


@dataclass(frozen=True)
class GraphNode:
    tenant_id: str
    label: str
    key: str
    properties: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenantId": self.tenant_id,
            "label": self.label,
            "key": self.key,
            "properties": self.properties,
        }


@runtime_checkable
class GraphStore(Protocol):
    name: str

    def ping(self) -> GraphHealth: ...

    def upsert_node(
        self, *, tenant_id: str, label: str, key: str, properties: dict[str, Any] | None = None
    ) -> GraphNode: ...

    def list_nodes(
        self, *, tenant_id: str, label: str | None = None, limit: int = 50
    ) -> list[GraphNode]: ...

    def close(self) -> None: ...


def sanitize_properties(properties: dict[str, Any] | None) -> dict[str, Any]:
    """剔除保留属性，只允许标量/标量列表（Neo4j 属性不支持嵌套 map）。"""
    if not properties:
        return {}
    clean: dict[str, Any] = {}
    for key, value in properties.items():
        if key in RESERVED_PROPERTIES:
            continue
        if isinstance(value, dict):
            raise ValueError(f"图属性不支持嵌套对象: {key}")
        clean[str(key)] = value
    return clean
