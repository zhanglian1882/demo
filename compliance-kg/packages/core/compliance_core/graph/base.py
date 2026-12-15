"""图存储抽象：健康检查、节点/关系读写、邻居查询与文档子图清理。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

# Neo4j 标签与关系类型无法参数化，只能拼接；因此用白名单正则硬约束，杜绝 Cypher 注入。
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")

# 由平台写入/管理的保留属性，调用方传入时忽略，避免覆盖租户隔离字段。
RESERVED_PROPERTIES = frozenset({"tenant_id", "node_key", "updated_at"})


def validate_label(label: str) -> str:
    if not isinstance(label, str) or not _NAME_RE.match(label):
        raise ValueError(
            "非法图标签：仅允许字母开头、字母数字下划线，长度 1-64，例如 AuditClause"
        )
    return label


def validate_rel_type(rel_type: str) -> str:
    if not isinstance(rel_type, str) or not _NAME_RE.match(rel_type):
        raise ValueError(
            "非法关系类型：仅允许字母开头、字母数字下划线，长度 1-64，例如 CONTAINS"
        )
    return rel_type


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


@dataclass(frozen=True)
class GraphEdge:
    rel_type: str
    src_label: str
    src_key: str
    dst_label: str
    dst_key: str
    properties: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.rel_type,
            "sourceLabel": self.src_label,
            "sourceKey": self.src_key,
            "targetLabel": self.dst_label,
            "targetKey": self.dst_key,
            "properties": self.properties,
        }


@runtime_checkable
class GraphStore(Protocol):
    name: str

    def ping(self) -> GraphHealth: ...

    def upsert_node(
        self, *, tenant_id: str, label: str, key: str, properties: dict[str, Any] | None = None
    ) -> GraphNode: ...

    def node_exists(self, *, tenant_id: str, label: str, key: str) -> bool: ...

    def upsert_edge(
        self,
        *,
        tenant_id: str,
        rel_type: str,
        src_label: str,
        src_key: str,
        dst_label: str,
        dst_key: str,
        properties: dict[str, Any] | None = None,
    ) -> GraphEdge | None: ...

    def neighbors(
        self, *, tenant_id: str, label: str, key: str
    ) -> list[GraphEdge]: ...

    def list_nodes(
        self, *, tenant_id: str, label: str | None = None, limit: int = 50
    ) -> list[GraphNode]: ...

    def delete_node(self, *, tenant_id: str, label: str, key: str) -> bool: ...

    def delete_version_projection(
        self, *, tenant_id: str, document_id: str, version_no: int
    ) -> int: ...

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
