"""动态更新正本模型：条款比对、影响清单、变更集、图谱快照、条款效力与索引占位。

设计约束（与设计文档 Task 4 Step 5、动态更新流程第 2–9 步对齐）：
- `ClauseDiff` 只描述差异，不改变条款正本；无法自动锚定的差异 `needs_review=true`，
  进入人工确认队列（`review_status`）。
- `ChangeSet` 是应用/回退的唯一入口，状态机 draft → applied → rolled_back；
  应用前必须生成 `GraphSnapshot`（受影响子图 + 条款效力状态）。
- `ChangeSetItem` 落影响清单（对象、类型、数量、是否受保护）；历史 Finding 一律 protected。
- `ClauseValidity`、`IndexOutbox` 是应用变更时写入的投影占位，回退时按快照恢复。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from compliance_core.enums import (
    ChangeSetStatus,
    ClauseValidityStatus,
    DiffChangeType,
    IndexStatus,
    ReviewStatus,
)
from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id

_CHANGE_TYPE_VALUES = ", ".join(f"'{item.value}'" for item in DiffChangeType)
_REVIEW_VALUES = ", ".join(f"'{item.value}'" for item in ReviewStatus)
_CHANGE_SET_VALUES = ", ".join(f"'{item.value}'" for item in ChangeSetStatus)
_VALIDITY_VALUES = ", ".join(f"'{item.value}'" for item in ClauseValidityStatus)
_INDEX_VALUES = ", ".join(f"'{item.value}'" for item in IndexStatus)


class ClauseDiff(Base, TimestampMixin):
    """一条条款差异：新增/修改/废止/拆分/合并。"""

    __tablename__ = "clause_diffs"
    __table_args__ = (
        CheckConstraint(f"change_type IN ({_CHANGE_TYPE_VALUES})", name="ck_clause_diffs_type"),
        CheckConstraint(f"review_status IN ({_REVIEW_VALUES})", name="ck_clause_diffs_review"),
        Index("ix_clause_diffs_tenant_document", "tenant_id", "document_id"),
        Index("ix_clause_diffs_tenant_set", "tenant_id", "change_set_id"),
        Index("ix_clause_diffs_tenant_versions", "tenant_id", "from_version_id", "to_version_id"),
        Index("ix_clause_diffs_tenant_type", "tenant_id", "change_type"),
        Index("ix_clause_diffs_tenant_review", "tenant_id", "needs_review", "review_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    from_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    to_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    # 归属变更集（对比预览阶段可为空；创建变更集时写入）
    change_set_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("change_sets.id", ondelete="CASCADE"), nullable=True
    )
    # 锚定编号：新增/拆分取新条款号，废止取旧条款号，修改/合并取旧条款号
    clause_no: Mapped[str] = mapped_column(String(64), nullable=False)
    change_type: Mapped[str] = mapped_column(String(16), nullable=False)
    from_clause_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    to_clause_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    similarity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    review_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ReviewStatus.PENDING.value
    )
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 对齐方法、原文预览、锚定说明等
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class ChangeSet(Base, TimestampMixin):
    """变更集：一个文档从 fromVersion 到 toVersion 的完整变更单元。"""

    __tablename__ = "change_sets"
    __table_args__ = (
        CheckConstraint(f"status IN ({_CHANGE_SET_VALUES})", name="ck_change_sets_status"),
        Index("ix_change_sets_tenant_document", "tenant_id", "document_id"),
        Index("ix_change_sets_tenant_project", "tenant_id", "project_id"),
        Index("ix_change_sets_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    from_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    to_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ChangeSetStatus.DRAFT.value
    )
    # 差异数量、影响数量、待人工确认数量
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    applied_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rolled_back_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class ChangeSetItem(Base, TimestampMixin):
    """影响清单条目：对象类型、对象、数量、是否受保护。"""

    __tablename__ = "change_set_items"
    __table_args__ = (
        Index("ix_change_set_items_tenant_set", "tenant_id", "change_set_id"),
        Index("ix_change_set_items_tenant_type", "tenant_id", "object_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    change_set_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("change_sets.id", ondelete="CASCADE"), nullable=False
    )
    # CLAUSE / ENTITY / TRIPLE / RULE / FINDING / INDEX
    item_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    label: Mapped[str] = mapped_column(String(300), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    protected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    action: Mapped[str | None] = mapped_column(String(16), nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class GraphSnapshot(Base, TimestampMixin):
    """图谱快照：应用前保存受影响子图与条款效力状态，用于整体回退。"""

    __tablename__ = "graph_snapshots"
    __table_args__ = (
        Index("ix_graph_snapshots_tenant_set", "tenant_id", "change_set_id"),
        Index("ix_graph_snapshots_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    change_set_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("change_sets.id", ondelete="CASCADE"), nullable=False
    )
    # captured / restored
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="captured")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    node_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    edge_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    clause_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ClauseValidity(Base, TimestampMixin):
    """条款效力状态（应用变更集时写入，不是条款正本）。"""

    __tablename__ = "clause_validities"
    __table_args__ = (
        CheckConstraint(f"status IN ({_VALIDITY_VALUES})", name="ck_clause_validities_status"),
        UniqueConstraint("tenant_id", "clause_id", name="uq_clause_validities_clause"),
        Index("ix_clause_validities_tenant_document", "tenant_id", "document_id"),
        Index("ix_clause_validities_tenant_set", "tenant_id", "change_set_id"),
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
    clause_no: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ClauseValidityStatus.ACTIVE.value
    )
    change_set_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("change_sets.id", ondelete="SET NULL"), nullable=True
    )


class IndexOutbox(Base, TimestampMixin):
    """索引占位：真实 OpenSearch 未接入，这里只登记待重建条目，供后续消费者处理。"""

    __tablename__ = "index_outbox"
    __table_args__ = (
        CheckConstraint(f"status IN ({_INDEX_VALUES})", name="ck_index_outbox_status"),
        Index("ix_index_outbox_tenant_document", "tenant_id", "document_id"),
        Index("ix_index_outbox_tenant_set", "tenant_id", "change_set_id"),
        Index("ix_index_outbox_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    change_set_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("change_sets.id", ondelete="SET NULL"), nullable=True
    )
    document_id: Mapped[str] = mapped_column(String(36), nullable=False)
    version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    clause_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # UPSERT / DELETE
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    target: Mapped[str] = mapped_column(String(32), nullable=False, default="opensearch")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=IndexStatus.PENDING.value
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
