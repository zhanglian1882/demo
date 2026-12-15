"""本体契约、质量闸门与融合裁决（设计文档 Task 3）。

分两类：

1. 本体是**契约正本**（全局，不按租户隔离，与 domain-packs 的定位一致）：
   ontology_versions / ontology_entity_types / ontology_property_definitions /
   ontology_relation_types / ontology_constraint_definitions。
   每次发布冻结一份完整定义，校验报告与批次都引用具体版本，保证结论可复现。

2. 批次、质量报告与融合结果是**租户业务数据**（继承 tenant_id 过滤）：
   build_batches / validation_reports / validation_issues /
   fusion_candidates / fusion_decisions / entity_aliases / entity_merge_records。

批次状态机：RECEIVED → (BLOCKED | PASSED) → PROJECTED，异常为 FAILED；
BLOCKED 批次不写图，修复后重新校验（report.attempt +1），通过后可投影。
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

from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id

BATCH_STATUSES = ("RECEIVED", "BLOCKED", "PASSED", "PROJECTED", "FAILED")
REPORT_STATUSES = ("PASSED", "BLOCKED")
ISSUE_CATEGORIES = ("CONSISTENCY", "COMPLETENESS", "FORMAT")
FUSION_CANDIDATE_TYPES = ("ENTITY_MERGE", "TRIPLE_CONFLICT")
FUSION_STATUSES = ("AUTO_MERGED", "PENDING", "APPROVED", "REJECTED")


def _in_values(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{item}'" for item in values)


class OntologyVersion(Base, TimestampMixin):
    """一份冻结的本体定义（按 domainPack + version 唯一）。"""

    __tablename__ = "ontology_versions"
    __table_args__ = (
        UniqueConstraint("domain_pack", "version", name="uq_ontology_versions_pack_version"),
        Index("ix_ontology_versions_pack_status", "domain_pack", "status"),
        CheckConstraint("status IN ('draft', 'published')", name="ck_ontology_versions_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    domain_pack: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    # 规范化后的完整定义（YAML/JSON 原样保留，便于回放与对比）
    definition: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # 与上一份已发布版本的兼容性检查结果
    compatibility: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class OntologyEntityType(Base, TimestampMixin):
    __tablename__ = "ontology_entity_types"
    __table_args__ = (
        UniqueConstraint("ontology_version_id", "name", name="uq_ontology_entity_types_version_name"),
        Index("ix_ontology_entity_types_version", "ontology_version_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    ontology_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # project=项目对象（审计业务实体）；document=文档抽取的提及实体
    profile: Mapped[str] = mapped_column(String(16), nullable=False, default="project")
    business_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    business_key_pattern: Mapped[str | None] = mapped_column(String(255), nullable=True)
    required_properties: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class OntologyPropertyDefinition(Base, TimestampMixin):
    """实体属性定义：数据类型、必填、枚举、正则、数值范围。"""

    __tablename__ = "ontology_property_definitions"
    __table_args__ = (
        UniqueConstraint(
            "ontology_version_id",
            "entity_type",
            "name",
            name="uq_ontology_properties_version_type_name",
        ),
        Index("ix_ontology_properties_version", "ontology_version_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    ontology_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # STRING / INTEGER / DECIMAL / AMOUNT / DATE / DATETIME / ENUM / CODE / BOOLEAN
    data_type: Mapped[str] = mapped_column(String(16), nullable=False, default="STRING")
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enum_values: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    pattern: Mapped[str | None] = mapped_column(String(255), nullable=True)
    min_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class OntologyRelationType(Base, TimestampMixin):
    __tablename__ = "ontology_relation_types"
    __table_args__ = (
        UniqueConstraint("ontology_version_id", "name", name="uq_ontology_relations_version_name"),
        Index("ix_ontology_relations_version", "ontology_version_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    ontology_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # ONE_TO_ONE / ONE_TO_MANY / MANY_TO_ONE / MANY_TO_MANY
    cardinality: Mapped[str] = mapped_column(String(16), nullable=False, default="MANY_TO_MANY")
    required_properties: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class OntologyConstraintDefinition(Base, TimestampMixin):
    """约束登记：RANGE / PATTERN / ENUM 由属性校验执行，EXPRESSION 仅登记。"""

    __tablename__ = "ontology_constraint_definitions"
    __table_args__ = (
        UniqueConstraint("ontology_version_id", "code", name="uq_ontology_constraints_version_code"),
        Index("ix_ontology_constraints_version", "ontology_version_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    ontology_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("ontology_versions.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # REQUIRED / DATATYPE / ENUM / PATTERN / RANGE / EXPRESSION
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="EXPRESSION")
    field: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expression: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="ERROR")
    message: Mapped[str | None] = mapped_column(Text, nullable=True)


class BuildBatch(Base, TimestampMixin):
    """一次图谱构建批次：聚合候选集、质量报告与融合结果。"""

    __tablename__ = "build_batches"
    __table_args__ = (
        CheckConstraint(f"status IN ({_in_values(BATCH_STATUSES)})", name="ck_build_batches_status"),
        Index("ix_build_batches_tenant_project", "tenant_id", "project_id"),
        Index("ix_build_batches_tenant_status", "tenant_id", "status"),
        Index("ix_build_batches_tenant_document", "tenant_id", "document_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="api")
    source_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="RECEIVED")
    ontology_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    validation_report_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    entity_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fused_entity_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    triple_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fused_triple_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # 候选集原样保存，便于重跑与审计（仅 API 批次保存全量）
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ValidationReport(Base, TimestampMixin):
    __tablename__ = "validation_reports"
    __table_args__ = (
        CheckConstraint(f"status IN ({_in_values(REPORT_STATUSES)})", name="ck_validation_reports_status"),
        Index("ix_validation_reports_tenant_batch", "tenant_id", "batch_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(36), nullable=False)
    batch_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("build_batches.id", ondelete="CASCADE"), nullable=True
    )
    ontology_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    issue_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class ValidationIssue(Base, TimestampMixin):
    __tablename__ = "validation_issues"
    __table_args__ = (
        CheckConstraint(
            f"category IN ({_in_values(ISSUE_CATEGORIES)})", name="ck_validation_issues_category"
        ),
        Index("ix_validation_issues_report_category", "report_id", "category"),
        Index("ix_validation_issues_tenant_code", "tenant_id", "error_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("validation_reports.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="ERROR")
    error_code: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    candidate_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    predicate: Mapped[str | None] = mapped_column(String(64), nullable=True)
    field: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 定位：documentId / versionId / clauseId / clauseNo / page / bbox / candidateIndex
    locator: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion: Mapped[str] = mapped_column(Text, nullable=False, default="")


class FusionCandidate(Base, TimestampMixin):
    """融合候选：待人工裁决的相似实体合并，以及同主体同谓词不同客体的冲突。"""

    __tablename__ = "fusion_candidates"
    __table_args__ = (
        CheckConstraint(
            f"candidate_type IN ({_in_values(FUSION_CANDIDATE_TYPES)})",
            name="ck_fusion_candidates_type",
        ),
        CheckConstraint(f"status IN ({_in_values(FUSION_STATUSES)})", name="ck_fusion_candidates_status"),
        Index("ix_fusion_candidates_tenant_project", "tenant_id", "project_id"),
        Index("ix_fusion_candidates_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(36), nullable=False)
    batch_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("build_batches.id", ondelete="CASCADE"), nullable=True
    )
    candidate_type: Mapped[str] = mapped_column(String(24), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    left_key: Mapped[str] = mapped_column(String(255), nullable=False)
    left_label: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    left_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    right_key: Mapped[str] = mapped_column(String(255), nullable=False)
    right_label: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    right_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    predicate: Mapped[str | None] = mapped_column(String(64), nullable=True)
    similarity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # STRONG_ID / NORMALIZED_NAME / STRING_SIMILARITY / MANUAL / CONFLICT
    match_reason: Mapped[str] = mapped_column(String(32), nullable=False, default="STRING_SIMILARITY")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FusionDecision(Base, TimestampMixin):
    __tablename__ = "fusion_decisions"
    __table_args__ = (
        Index("ix_fusion_decisions_tenant_candidate", "tenant_id", "candidate_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(36), nullable=False)
    candidate_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("fusion_candidates.id", ondelete="CASCADE"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class EntityAlias(Base, TimestampMixin):
    """实体别名：记录被归并到规范实体的名称/键。"""

    __tablename__ = "entity_aliases"
    __table_args__ = (
        Index("ix_entity_aliases_tenant_project", "tenant_id", "project_id"),
        Index("ix_entity_aliases_tenant_type", "tenant_id", "entity_type"),
        UniqueConstraint(
            "tenant_id",
            "project_id",
            "entity_type",
            "canonical_key",
            "alias_value",
            name="uq_entity_aliases_alias",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(36), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_key: Mapped[str] = mapped_column(String(255), nullable=False)
    alias_value: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_alias: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="AUTO")
    batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class EntityMergeRecord(Base, TimestampMixin):
    """实体合并记录：一次归并的规范化键、被合并数量与依据。"""

    __tablename__ = "entity_merge_records"
    __table_args__ = (
        Index("ix_entity_merge_records_tenant_project", "tenant_id", "project_id"),
        Index("ix_entity_merge_records_tenant_type", "tenant_id", "entity_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(String(36), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_key: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_label: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    merged_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    merged_values: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    match_reason: Mapped[str] = mapped_column(String(32), nullable=False, default="STRONG_ID")
    batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="AUTO")
