"""请求/响应 Schema。

对外统一 camelCase（与设计文档字段一致），内部 Python 侧仍是 snake_case。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def to_camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.capitalize() for part in rest)


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


# ---- 租户 ---------------------------------------------------------
class TenantCreate(CamelModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=2, max_length=64, pattern="^[a-z0-9][a-z0-9-]*$")
    settings: dict[str, Any] = Field(default_factory=dict)


class TenantOut(CamelModel):
    id: str
    slug: str
    name: str
    status: str
    created_at: datetime


# ---- 项目 ---------------------------------------------------------
class ProjectCreate(CamelModel):
    name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=64)
    description: str | None = None
    domain_pack_id: str = Field(default="audit", max_length=64)


class ProjectOut(CamelModel):
    id: str
    tenant_id: str
    name: str
    code: str | None
    description: str | None
    domain_pack_id: str
    status: str
    created_at: datetime


# ---- 任务 ---------------------------------------------------------
class JobCreate(CamelModel):
    job_type: str = Field(
        min_length=3,
        max_length=64,
        pattern="^[a-z][a-z0-9]*(\\.[a-z][a-z0-9-]*)+$",
        description="任务类型，形如 graph.smoke / ingestion.parse",
    )
    payload: dict[str, Any] = Field(default_factory=dict)


class JobOut(CamelModel):
    id: str
    tenant_id: str
    project_id: str | None
    job_type: str
    status: str
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error_message: str | None
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobAccepted(CamelModel):
    job_id: str
    status: str
    job_type: str
    project_id: str | None
    links: dict[str, str]


# ---- 图冒烟 -------------------------------------------------------
class GraphNodeIn(CamelModel):
    label: str = Field(default="AuditClause", max_length=64)
    key: str = Field(min_length=1, max_length=128)
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphNodeOut(CamelModel):
    tenant_id: str
    label: str
    key: str
    properties: dict[str, Any]


# ---- 领域包 -------------------------------------------------------
class DomainPackFileOut(CamelModel):
    ref: str
    sha256: str
    size: int


class DomainPackOut(CamelModel):
    pack_id: str
    version: str
    display_name: str | None = None
    description: str | None = None
    digest: str
    locked: bool
    lock_version: str | None = None
    files: list[DomainPackFileOut]
    manifest: dict[str, Any]


# ---- 文档与版本 ---------------------------------------------------
class DocumentVersionOut(CamelModel):
    id: str
    document_id: str
    version_no: int
    sha256: str
    size_bytes: int
    mime_type: str
    original_filename: str
    parse_status: str
    page_count: int | None
    clause_count: int | None
    parser: str | None
    error_message: str | None
    supersedes_version_id: str | None
    created_at: datetime


class DocumentOut(CamelModel):
    id: str
    tenant_id: str
    project_id: str
    title: str
    doc_type: str
    source_type: str
    current_version_id: str | None
    created_at: datetime
    current_version: DocumentVersionOut | None = None
    version_count: int = 0


class DocumentDetailOut(DocumentOut):
    versions: list[DocumentVersionOut] = Field(default_factory=list)


class UploadAccepted(CamelModel):
    document_id: str
    version_id: str | None
    version_no: int | None
    job_id: str | None
    parse_status: str
    duplicate: bool
    links: dict[str, str] = Field(default_factory=dict)


# ---- 条款 / 实体 / 三元组 -----------------------------------------
class ClauseOut(CamelModel):
    id: str
    document_id: str
    version_id: str
    parent_id: str | None
    level: int
    clause_type: str
    clause_no: str
    title: str | None
    content: str
    path: str
    ordinal: int
    page: int | None
    bbox: list[float] | None


class ClauseTreeNode(ClauseOut):
    children: list["ClauseTreeNode"] = Field(default_factory=list)


class EntityOut(CamelModel):
    entity_type: str
    value: str
    normalized_value: str
    start_offset: int
    end_offset: int
    page: int | None
    bbox: list[float] | None
    extractor: str
    confidence: float


class TripleOut(CamelModel):
    triple_status: str
    subject_type: str
    subject_value: str
    predicate: str
    object_type: str
    object_value: str
    evidence: list[dict[str, Any]]
    confidence: float
    extractor: str


class ClauseDetailOut(ClauseOut):
    entities: list[EntityOut] = Field(default_factory=list)
    candidate_triples: list[TripleOut] = Field(default_factory=list)
    fused_triples: list[TripleOut] = Field(default_factory=list)


# ---- 子图 ---------------------------------------------------------
class GraphNodeItem(CamelModel):
    label: str
    key: str
    properties: dict[str, Any]


class GraphEdgeItem(CamelModel):
    type: str
    source_label: str
    source_key: str
    target_label: str
    target_key: str
    properties: dict[str, Any]


class SubgraphOut(CamelModel):
    nodes: list[GraphNodeItem]
    edges: list[GraphEdgeItem]
    truncated: bool
    backend: str
    root: dict[str, str]

