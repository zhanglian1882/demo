"""条款、实体与抽取三元组。

条款是正本：正文、层级、条款编号与原文坐标（页码 + bbox）都必须可回溯。
实体与三元组是派生结果：可由规则（当前）或模型（后续）重新生成，可删除重建。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Float, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id


class Clause(Base, TimestampMixin):
    __tablename__ = "clauses"
    __table_args__ = (
        Index("ix_clauses_tenant_version", "tenant_id", "version_id"),
        Index("ix_clauses_version_ordinal", "version_id", "ordinal"),
        Index("ix_clauses_tenant_document", "tenant_id", "document_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("clauses.id", ondelete="CASCADE"), nullable=True
    )
    # 0=章 1=节 2=条 3=项
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    # CHAPTER / SECTION / ARTICLE / ITEM
    clause_type: Mapped[str] = mapped_column(String(16), nullable=False)
    clause_no: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 物化路径，便于按树序查询与前端展开："0/3/7"
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    # DOCX 无分页信息：保存段落序号（1 起），用于引用坐标校验
    paragraph_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    version: Mapped["DocumentVersion"] = relationship(back_populates="clauses")  # noqa: F821


class Entity(Base, TimestampMixin):
    __tablename__ = "entities"
    __table_args__ = (
        Index("ix_entities_tenant_clause", "tenant_id", "clause_id"),
        Index("ix_entities_tenant_type", "tenant_id", "entity_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(String(36), nullable=False)
    version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    clause_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clauses.id", ondelete="CASCADE"), nullable=False
    )
    # REGULATION / SUBJECT / AMOUNT / DATE / OBLIGATION / PROHIBITION / CLAUSE_REF
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_value: Mapped[str] = mapped_column(String(255), nullable=False)
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    extractor: Mapped[str] = mapped_column(String(32), nullable=False, default="rule:v1")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)


class ExtractedTriple(Base, TimestampMixin):
    __tablename__ = "extracted_triples"
    __table_args__ = (
        Index("ix_triples_tenant_clause", "tenant_id", "clause_id"),
        Index("ix_triples_tenant_status", "tenant_id", "triple_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(String(36), nullable=False)
    version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    clause_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clauses.id", ondelete="CASCADE"), nullable=False
    )
    # CANDIDATE=单条规则命中；FUSED=按 (subject,predicate,object) 归并后的结果
    triple_status: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_value: Mapped[str] = mapped_column(String(255), nullable=False)
    predicate: Mapped[str] = mapped_column(String(32), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_value: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    extractor: Mapped[str] = mapped_column(String(32), nullable=False, default="rule:v1")
