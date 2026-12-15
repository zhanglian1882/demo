"""规则、项目事实、疑点与推理链（第三阶段正本模型）。

设计约束（与设计文档 Task 4 对齐）：
- 规则内容不可变：`RuleVersion` 一旦落库，只允许切换 `status`，任何内容修改必须新建版本；
- 疑点冻结规则版本：`Finding` 保存命中的 `rule_version_id` + 完整 `rule_snapshot` + 校验和，
  后续规则换版或禁用不会改写历史结论；
- 推理链独立留痕：同一对象命中多条规则时，每条命中都写 `InferenceTrace`，
  通过 `decision=SELECTED|SUPPRESSED` 记录优先级裁决结果。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from compliance_core.enums import FindingStatus, RuleStatus, TraceDecision
from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id

_RULE_STATUS_VALUES = ", ".join(f"'{s.value}'" for s in RuleStatus)
_DECISION_VALUES = ", ".join(f"'{s.value}'" for s in TraceDecision)
_FINDING_STATUS_VALUES = ", ".join(f"'{s.value}'" for s in FindingStatus)


class RuleDefinition(Base, TimestampMixin):
    """规则定义（业务标识 ruleId），版本挂在下面。"""

    __tablename__ = "rule_definitions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_id", name="uq_rule_definitions_tenant_rule"),
        Index("ix_rule_definitions_tenant_pack", "tenant_id", "domain_pack"),
        Index("ix_rule_definitions_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    domain_pack: Mapped[str] = mapped_column(String(64), nullable=False, default="audit")
    # 汇总字段：等于最新版本的状态，便于列表页快速展示
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=RuleStatus.DRAFT.value)
    latest_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)

    versions: Mapped[list["RuleVersion"]] = relationship(
        back_populates="definition",
        cascade="all, delete-orphan",
        order_by="RuleVersion.created_at",
    )


class RuleVersion(Base, TimestampMixin):
    """规则版本：内容不可变，只允许切换 status（启用/禁用）。"""

    __tablename__ = "rule_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_id", "version", name="uq_rule_versions_tenant_rule_ver"),
        CheckConstraint(f"status IN ({_RULE_STATUS_VALUES})", name="ck_rule_versions_status"),
        Index("ix_rule_versions_tenant_definition", "tenant_id", "definition_id"),
        Index("ix_rule_versions_tenant_status", "tenant_id", "status"),
        Index("ix_rule_versions_tenant_pack", "tenant_id", "domain_pack"),
        Index("ix_rule_versions_effective", "tenant_id", "effective_from", "effective_to"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    definition_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("rule_definitions.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    domain_pack: Mapped[str] = mapped_column(String(64), nullable=False, default="audit")
    applicable_condition: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    judgement_logic: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    conclusion: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    legal_basis: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=RuleStatus.DRAFT.value)
    # 规则内容（不含 status）的 sha256，用于证明"结论引用的规则内容未被改写"
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    # 最近一次校验报告（Schema/白名单/静态检查/试跑/冲突）
    validation: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)

    definition: Mapped["RuleDefinition"] = relationship(back_populates="versions")

    def dsl_dict(self) -> dict[str, Any]:
        """还原为 DSL 结构（camelCase）。"""
        return {
            "ruleId": self.rule_id,
            "version": self.version,
            "name": self.name,
            "domainPack": self.domain_pack,
            "applicableCondition": self.applicable_condition,
            "judgementLogic": self.judgement_logic,
            "conclusion": self.conclusion,
            "legalBasis": self.legal_basis,
            "priority": self.priority,
            "effectiveFrom": self.effective_from.isoformat() if self.effective_from else None,
            "effectiveTo": self.effective_to.isoformat() if self.effective_to else None,
            "status": self.status,
        }


class ProjectFact(Base, TimestampMixin):
    """项目事实：规则引擎的输入正本（一个对象一行，attributes 为嵌套字段）。"""

    __tablename__ = "project_facts"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "project_id", "object_type", "object_key",
            name="uq_project_facts_object",
        ),
        Index("ix_project_facts_tenant_project", "tenant_id", "project_id"),
        Index("ix_project_facts_tenant_type", "tenant_id", "object_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(128), nullable=False)
    stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    project_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # 事实来源（文档 / 条款 / 上传文件名 / 人工录入），用于回溯
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="sample")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class Finding(Base, TimestampMixin):
    """统一疑点：规则引擎输出，冻结规则版本与条款依据。"""

    __tablename__ = "findings"
    __table_args__ = (
        Index("ix_findings_tenant_project", "tenant_id", "project_id"),
        Index("ix_findings_tenant_job", "tenant_id", "screening_job_id"),
        Index("ix_findings_tenant_object", "tenant_id", "object_type", "object_key"),
        Index("ix_findings_tenant_type", "tenant_id", "finding_type"),
        CheckConstraint(
            f"status IN ({_FINDING_STATUS_VALUES})", name="ck_findings_status"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    screening_job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(128), nullable=False)
    finding_type: Mapped[str] = mapped_column(String(128), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    rule_definition_id: Mapped[str] = mapped_column(String(36), nullable=False)
    rule_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=FindingStatus.OPEN.value
    )
    # 冻结的规则全文（含 status），保证规则后续换版不影响历史结论
    rule_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # 事实 + 条款出处 + 坐标
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)


class InferenceTrace(Base, TimestampMixin):
    """推理链：规则版本、事实快照、判断步骤、条款出处与坐标、裁决结果。"""

    __tablename__ = "inference_traces"
    __table_args__ = (
        CheckConstraint(f"decision IN ({_DECISION_VALUES})", name="ck_traces_decision"),
        Index("ix_traces_tenant_finding", "tenant_id", "finding_id"),
        Index("ix_traces_tenant_job", "tenant_id", "screening_job_id"),
        Index("ix_traces_tenant_version", "tenant_id", "rule_version_id"),
        Index("ix_traces_tenant_object", "tenant_id", "object_type", "object_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    screening_job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    finding_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("findings.id", ondelete="SET NULL"), nullable=True
    )
    rule_definition_id: Mapped[str] = mapped_column(String(36), nullable=False)
    rule_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(128), nullable=False)
    finding_type: Mapped[str] = mapped_column(String(128), nullable=False)
    # SELECTED=被采纳为 Finding；SUPPRESSED=同对象同疑点类型有更高优先级规则命中
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    suppressed_by_trace_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    fact_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    legal_basis: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    engine: Mapped[str] = mapped_column(String(64), nullable=False, default="rule-engine:v1")
