"""混合检索、双引擎筛查、引用校验与融合结论（设计文档 Task 5）。

边界：
- `retrieval_runs` / `retrieval_hits` 是检索审计记录，命中的条款仍需回正本核对；
- `screening_runs` 记录规则引擎与模型引擎各自的执行状态，单引擎失败时为 DEGRADED；
- `model_findings` 保存模型/启发式 provider 的原始结论与证据，明确标注 is_model；
- `citation_checks` 逐条记录引用校验结果（存在性、引文一致性、坐标有效性），
  任一失败即 accepted=false，该证据不能作为放行依据；
- `fused_findings` 是双引擎对齐后的结论，记录引擎状态、引用校验结果与冲突等级。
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
)
from sqlalchemy.orm import Mapped, mapped_column

from compliance_core.enums import (
    CitationStatus,
    EngineStatus,
    FusedFindingStatus,
    FusedReviewStatus,
    RetrievalMode,
    ScreeningRunStatus,
)
from compliance_core.models.base import Base, TimestampMixin
from compliance_core.models.tenant import new_id

_MODE_VALUES = ", ".join(f"'{item.value}'" for item in RetrievalMode)
_RUN_STATUS_VALUES = ", ".join(f"'{item.value}'" for item in ScreeningRunStatus)
_ENGINE_STATUS_VALUES = ", ".join(f"'{item.value}'" for item in EngineStatus)
_FUSED_STATUS_VALUES = ", ".join(f"'{item.value}'" for item in FusedFindingStatus)
_REVIEW_VALUES = ", ".join(f"'{item.value}'" for item in FusedReviewStatus)
_CITATION_VALUES = ", ".join(f"'{item.value}'" for item in CitationStatus)


class RetrievalRun(Base, TimestampMixin):
    """一次检索请求的审计记录（查询词、模式、过滤条件、诊断信息）。"""

    __tablename__ = "retrieval_runs"
    __table_args__ = (
        CheckConstraint(f"mode IN ({_MODE_VALUES})", name="ck_retrieval_runs_mode"),
        Index("ix_retrieval_runs_tenant_project", "tenant_id", "project_id"),
        Index("ix_retrieval_runs_tenant_mode", "tenant_id", "mode"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    query: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    filters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    top_k: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 明确记录向量来源：本地 hash/TF-IDF（is_model=false），不是 BGE 或大模型
    embedding_provider: Mapped[str] = mapped_column(String(64), nullable=False)
    is_model: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    elapsed_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    diagnostics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class RetrievalHit(Base, TimestampMixin):
    """检索命中的条款（含各通道排名、分数与 RRF 融合分）。"""

    __tablename__ = "retrieval_hits"
    __table_args__ = (
        Index("ix_retrieval_hits_tenant_run", "tenant_id", "run_id"),
        Index("ix_retrieval_hits_tenant_clause", "tenant_id", "clause_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("retrieval_runs.id", ondelete="CASCADE"), nullable=False
    )
    clause_id: Mapped[str] = mapped_column(String(36), nullable=False)
    document_id: Mapped[str] = mapped_column(String(36), nullable=False)
    version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    clause_no: Mapped[str] = mapped_column(String(64), nullable=False)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    paragraph_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snippet: Mapped[str] = mapped_column(Text, nullable=False, default="")
    channels: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    channel_ranks: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    scores: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    rrf_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rank: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class ScreeningRun(Base, TimestampMixin):
    """双引擎筛查运行：规则与模型并行执行，记录各自状态与统计。"""

    __tablename__ = "screening_runs"
    __table_args__ = (
        CheckConstraint(f"status IN ({_RUN_STATUS_VALUES})", name="ck_screening_runs_status"),
        Index("ix_screening_runs_tenant_project", "tenant_id", "project_id"),
        Index("ix_screening_runs_tenant_status", "tenant_id", "status"),
        Index("ix_screening_runs_tenant_job", "tenant_id", "job_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ScreeningRunStatus.RUNNING.value
    )
    # heuristic / null / 测试 fixture；provider_name 为展示名
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="heuristic")
    provider_name: Mapped[str] = mapped_column(String(128), nullable=False, default="本地启发式")
    is_model: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    engines: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    fusion_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ModelFinding(Base, TimestampMixin):
    """模型/启发式 provider 输出的疑点，保留原始证据与引用校验结果。"""

    __tablename__ = "model_findings"
    __table_args__ = (
        CheckConstraint(
            f"citation_status IN ({_CITATION_VALUES})", name="ck_model_findings_citation"
        ),
        Index("ix_model_findings_tenant_run", "tenant_id", "screening_run_id"),
        Index("ix_model_findings_tenant_project", "tenant_id", "project_id"),
        Index("ix_model_findings_tenant_object", "tenant_id", "object_type", "object_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    screening_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("screening_runs.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_model: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(128), nullable=False)
    stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finding_type: Mapped[str] = mapped_column(String(128), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    citation_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CitationStatus.UNCHECKED.value
    )
    citation_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    raw: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class CitationCheck(Base, TimestampMixin):
    """单条引用校验记录：存在性 + 引文一致性 + 坐标有效性。"""

    __tablename__ = "citation_checks"
    __table_args__ = (
        Index("ix_citation_checks_tenant_run", "tenant_id", "screening_run_id"),
        Index("ix_citation_checks_tenant_target", "tenant_id", "target_type", "target_id"),
        Index("ix_citation_checks_tenant_fused", "tenant_id", "fused_finding_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    screening_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("screening_runs.id", ondelete="CASCADE"), nullable=True
    )
    fused_finding_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("fused_findings.id", ondelete="SET NULL"), nullable=True
    )
    # RULE_FINDING / MODEL_FINDING
    target_type: Mapped[str] = mapped_column(String(24), nullable=False)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False)
    clause_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    clause_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    document_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    version_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    paragraph_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    existence_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    consistency_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    coordinate_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    issues: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)


class FusedFinding(Base, TimestampMixin):
    """双引擎融合结论：对齐、置信度、冲突等级、引擎状态与引用校验结果。"""

    __tablename__ = "fused_findings"
    __table_args__ = (
        CheckConstraint(f"status IN ({_FUSED_STATUS_VALUES})", name="ck_fused_findings_status"),
        CheckConstraint(
            f"review_status IN ({_REVIEW_VALUES})", name="ck_fused_findings_review"
        ),
        CheckConstraint(
            f"citation_status IN ({_CITATION_VALUES})", name="ck_fused_findings_citation"
        ),
        Index("ix_fused_findings_tenant_project", "tenant_id", "project_id"),
        Index("ix_fused_findings_tenant_run", "tenant_id", "screening_run_id"),
        Index("ix_fused_findings_tenant_status", "tenant_id", "status"),
        Index("ix_fused_findings_tenant_object", "tenant_id", "object_type", "object_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    screening_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("screening_runs.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(128), nullable=False)
    finding_type: Mapped[str] = mapped_column(String(128), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    incomplete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    review_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=FusedReviewStatus.NOT_REQUIRED.value
    )
    # 人工复核结论（第七阶段）：NOT_REQUIRED / PENDING / CONFIRMED / FALSE_POSITIVE
    review_decision: Mapped[str] = mapped_column(
        String(24), nullable=False, default="PENDING"
    )
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    conflict_level: Mapped[str] = mapped_column(String(16), nullable=False, default="NONE")
    engine_status: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    citation_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CitationStatus.UNCHECKED.value
    )
    citation_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    rule_finding_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    model_finding_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    conflict: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
