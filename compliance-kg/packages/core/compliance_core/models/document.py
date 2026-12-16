"""文档与文档版本（正本）。

一个 Document 代表"一份合规资料"，其内容不可变；每次内容变化生成新的 DocumentVersion，
形成版本链（supersedesVersionId）。文件本体存对象存储，PostgreSQL 只保存元数据与指纹。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id

if TYPE_CHECKING:  # pragma: no cover
    from compliance_core.models.clause import Clause


class Document(Base, TimestampMixin):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_tenant_project", "tenant_id", "project_id"),
        Index("ix_documents_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    # LAW / REGULATION / POLICY / CONTRACT / SPEC / OTHER
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False, default="LAW")
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="upload")
    # 指向最新版本的 id；不建外键以避免 documents <-> document_versions 循环依赖
    current_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)

    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentVersion.version_no",
    )


class DocumentVersion(Base, TimestampMixin):
    __tablename__ = "document_versions"
    __table_args__ = (
        # 同一租户内相同指纹视为同一份文件：重复上传不再生成新版本
        UniqueConstraint("tenant_id", "sha256", name="uq_document_versions_tenant_sha256"),
        UniqueConstraint("document_id", "version_no", name="uq_document_versions_doc_no"),
        Index("ix_document_versions_tenant_status", "tenant_id", "parse_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False, default="application/octet-stream")
    original_filename: Mapped[str] = mapped_column(String(300), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    # QUEUED / RUNNING / SUCCEEDED / FAILED（与统一任务状态同词汇）
    parse_status: Mapped[str] = mapped_column(String(16), nullable=False, default="QUEUED")
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # DOCX 段落总数（1 起编号）；引用校验时用于判断段落序号是否越界
    paragraph_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clause_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parser: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 解析耗时（毫秒）：写入后由 /metrics 聚合为解析耗时直方图（跨进程可见）
    parse_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    supersedes_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)

    document: Mapped["Document"] = relationship(back_populates="versions")
    clauses: Mapped[list["Clause"]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )
