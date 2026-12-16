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


# ---- 规则 ---------------------------------------------------------
class RuleVersionOut(CamelModel):
    id: str
    rule_id: str
    version: str
    name: str
    domain_pack: str
    applicable_condition: dict[str, Any]
    judgement_logic: dict[str, Any]
    conclusion: dict[str, Any]
    legal_basis: dict[str, Any]
    priority: int
    effective_from: datetime
    effective_to: datetime | None
    status: str
    checksum: str
    validation: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class RuleDefinitionOut(CamelModel):
    id: str
    rule_id: str
    name: str
    domain_pack: str
    status: str
    latest_version: str | None
    created_at: datetime
    updated_at: datetime
    versions: list[RuleVersionOut] = Field(default_factory=list)


class RuleDefinitionSummaryOut(CamelModel):
    id: str
    rule_id: str
    name: str
    domain_pack: str
    status: str
    latest_version: str | None
    priority: int | None = None
    finding_type: str | None = None
    version_count: int = 0
    created_at: datetime
    updated_at: datetime


class RuleValidateRequest(CamelModel):
    rule: dict[str, Any] | None = Field(
        default=None, description="待校验的规则 DSL；不传则校验已落库版本"
    )
    version_id: str | None = Field(
        default=None, description="校验已落库版本；不传则取该规则最新版本"
    )
    sample_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="样例事实，用于试算命中结果"
    )


class RuleValidateOut(CamelModel):
    valid: bool
    rule_id: str | None = None
    version: str | None = None
    errors: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    dry_run: dict[str, Any] = Field(default_factory=dict)
    normalized: dict[str, Any] | None = None


class RuleStatusUpdate(CamelModel):
    status: str = Field(
        pattern="^(draft|active|disabled)$", description="draft / active / disabled"
    )


# ---- 项目事实 -----------------------------------------------------
class ProjectFactIn(CamelModel):
    object_type: str = Field(min_length=1, max_length=64)
    object_key: str = Field(min_length=1, max_length=128)
    stage: str | None = Field(default=None, max_length=64)
    project_type: str | None = Field(default=None, max_length=64)
    attributes: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    source: str | None = Field(default=None, max_length=64)


class ProjectFactsImport(CamelModel):
    facts: list[ProjectFactIn] = Field(min_length=1)
    replace: bool = False


class ProjectFactOut(CamelModel):
    id: str
    project_id: str
    object_type: str
    object_key: str
    stage: str | None
    project_type: str | None
    attributes: dict[str, Any]
    evidence: list[dict[str, Any]]
    source: str
    created_at: datetime
    updated_at: datetime


class ProjectFactsImportOut(CamelModel):
    project_id: str
    imported: int
    total: int
    replaced: bool


# ---- 筛查 / 疑点 / 推理链 ----------------------------------------
class ScreeningCreate(CamelModel):
    rule_ids: list[str] = Field(default_factory=list)
    rule_version_ids: list[str] = Field(default_factory=list)
    as_of: datetime | None = Field(default=None, description="筛查时点，默认当前 UTC 时间")


class FindingOut(CamelModel):
    id: str
    project_id: str
    screening_job_id: str | None
    object_type: str
    object_key: str
    finding_type: str
    risk_level: str
    description: str
    rule_definition_id: str
    rule_version_id: str
    rule_id: str
    rule_version: str
    rule_checksum: str
    priority: int
    status: str
    rule_snapshot: dict[str, Any]
    evidence: list[dict[str, Any]]
    created_at: datetime


class InferenceTraceOut(CamelModel):
    id: str
    project_id: str
    screening_job_id: str | None
    finding_id: str | None
    rule_definition_id: str
    rule_version_id: str
    rule_id: str
    rule_version: str
    rule_checksum: str
    object_type: str
    object_key: str
    finding_type: str
    decision: str
    reason: str | None
    suppressed_by_trace_id: str | None
    step_count: int
    steps: list[dict[str, Any]]
    fact_snapshot: dict[str, Any]
    legal_basis: list[dict[str, Any]]
    engine: str
    created_at: datetime


class FindingDetailOut(FindingOut):
    traces: list[InferenceTraceOut] = Field(default_factory=list)


class FindingTraceOut(CamelModel):
    finding_id: str
    object_type: str
    object_key: str
    finding_type: str
    selected_trace_id: str | None
    traces: list[InferenceTraceOut] = Field(default_factory=list)


# ---- 条款比对 / 影响分析 / 变更集 --------------------------------
class ClauseDiffOut(CamelModel):
    id: str
    project_id: str
    document_id: str
    from_version_id: str
    to_version_id: str
    clause_no: str
    change_type: str
    from_clause_ids: list[str] = Field(default_factory=list)
    to_clause_ids: list[str] = Field(default_factory=list)
    similarity: float
    needs_review: bool
    review_status: str
    review_note: str | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    from_title: list[str] = Field(default_factory=list)
    to_title: list[str] = Field(default_factory=list)
    from_content: list[str] = Field(default_factory=list)
    to_content: list[str] = Field(default_factory=list)


class VersionCompareOut(CamelModel):
    document_id: str
    from_version: DocumentVersionOut
    to_version: DocumentVersionOut
    summary: dict[str, int] = Field(default_factory=dict)
    diffs: list[dict[str, Any]] = Field(default_factory=list)
    needs_review: list[dict[str, Any]] = Field(default_factory=list)


class ImpactItemOut(CamelModel):
    item_type: str
    object_type: str
    object_id: str | None = None
    label: str
    count: int = 1
    protected: bool = False
    action: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class ImpactPreviewOut(CamelModel):
    document_id: str
    from_version_id: str
    to_version_id: str
    summary: dict[str, Any] = Field(default_factory=dict)
    items: list[ImpactItemOut] = Field(default_factory=list)


class ChangeSetCreate(CamelModel):
    from_version_id: str
    to_version_id: str
    title: str | None = Field(default=None, max_length=300)


class ChangeSetOut(CamelModel):
    id: str
    project_id: str
    document_id: str
    from_version_id: str
    to_version_id: str
    title: str | None
    status: str
    summary: dict[str, Any] = Field(default_factory=dict)
    created_by: str | None = None
    applied_by: str | None = None
    applied_at: datetime | None = None
    rolled_back_by: str | None = None
    rolled_back_at: datetime | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class GraphSnapshotOut(CamelModel):
    id: str
    change_set_id: str
    status: str
    digest: str
    node_count: int
    edge_count: int
    clause_count: int
    restored_at: datetime | None = None
    created_at: datetime
    payload: dict[str, Any] = Field(default_factory=dict)


class ChangeSetDetailOut(ChangeSetOut):
    diffs: list[ClauseDiffOut] = Field(default_factory=list)
    items: list[ImpactItemOut] = Field(default_factory=list)
    snapshots: list[GraphSnapshotOut] = Field(default_factory=list)
    index_outbox: list[dict[str, Any]] = Field(default_factory=list)


class ChangeSetApplyRequest(CamelModel):
    force: bool = Field(
        default=False, description="存在待人工确认差异时是否强制应用（默认 false）"
    )


class ChangeSetApplyOut(CamelModel):
    already_applied: bool = False
    change_set_id: str
    status: str
    snapshot_id: str | None = None
    stats: dict[str, Any] = Field(default_factory=dict)


class ChangeSetRollbackOut(CamelModel):
    already_rolled_back: bool = False
    change_set_id: str
    status: str
    snapshot_id: str | None = None
    restored: dict[str, Any] = Field(default_factory=dict)
    validity_rows_removed: int = 0
    validity_states_restored: int = 0
    indexes_reverted: int = 0
    findings_changed: int = 0


class ClauseDiffReviewRequest(CamelModel):
    decision: str = Field(pattern="^(CONFIRMED|REJECTED)$")
    note: str | None = Field(default=None, max_length=1000)
    target_clause_ids: list[str] = Field(
        default_factory=list, description="人工确认后的锚定条款（可选，仅记录）"
    )


class ClauseDiffReviewOut(ClauseDiffOut):
    pass


# ---- 本体 ---------------------------------------------------------
class OntologyPublishIn(CamelModel):
    domain_pack: str = Field(default="audit", max_length=64)
    version: str = Field(min_length=1, max_length=32)
    definition: dict[str, Any] = Field(description="本体定义（与 ontology.yaml 同构）")
    status: str = Field(default="published", pattern="^(draft|published)$")
    note: str | None = Field(default=None, max_length=1000)


class OntologyFromPackIn(CamelModel):
    domain_pack: str = Field(default="audit", max_length=64)
    status: str = Field(default="published", pattern="^(draft|published)$")
    note: str | None = Field(default=None, max_length=1000)


class OntologyVersionOut(CamelModel):
    id: str
    domain_pack: str
    version: str
    status: str
    checksum: str
    compatibility: dict[str, Any] = Field(default_factory=dict)
    note: str | None = None
    published_at: datetime | None = None
    created_at: datetime


class OntologyVersionDetailOut(OntologyVersionOut):
    definition: dict[str, Any] = Field(default_factory=dict)
    entity_types: list[dict[str, Any]] = Field(default_factory=list)
    property_definitions: list[dict[str, Any]] = Field(default_factory=list)
    relation_types: list[dict[str, Any]] = Field(default_factory=list)
    constraints: list[dict[str, Any]] = Field(default_factory=list)


# ---- 质量闸门 / 构建批次 -----------------------------------------
class CandidateSetIn(CamelModel):
    source_name: str | None = Field(default=None, max_length=200)
    document_id: str | None = None
    version_id: str | None = None
    clauses: list[Any] = Field(
        default_factory=list,
        description="条款定位索引：字符串条款号，或 {clauseId, clauseNo, page}",
    )
    entities: list[dict[str, Any]] = Field(default_factory=list)
    triples: list[dict[str, Any]] = Field(default_factory=list)


class ValidationIssueOut(CamelModel):
    category: str
    error_code: str
    severity: str
    message: str
    suggestion: str
    candidate_index: int | None = None
    candidate_kind: str | None = None
    entity_type: str | None = None
    entity_key: str | None = None
    predicate: str | None = None
    field: str | None = None
    locator: dict[str, Any] = Field(default_factory=dict)


class ValidationReportOut(CamelModel):
    id: str
    batch_id: str | None
    ontology_version_id: str | None
    attempt: int
    status: str
    error_count: int
    warning_count: int
    issue_count: int
    summary: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    issues: list[ValidationIssueOut] = Field(default_factory=list)


class FusionStatsOut(CamelModel):
    entity_count_before: int = 0
    entity_count_after: int = 0
    merge_groups: int = 0
    merged_entities: int = 0
    alias_count: int = 0
    triple_count_before: int = 0
    triple_count_after: int = 0
    duplicate_triples_removed: int = 0
    pending_review_candidates: int = 0
    conflict_candidates: int = 0
    conflict_triples: int = 0
    similarity_method: str | None = None


class QualityPrecheckOut(CamelModel):
    status: str
    ontology: dict[str, Any] = Field(default_factory=dict)
    report: dict[str, Any] = Field(default_factory=dict)
    fusion: dict[str, Any] | None = None


class BuildBatchOut(CamelModel):
    id: str
    project_id: str
    document_id: str | None
    version_id: str | None
    source: str
    source_name: str | None
    status: str
    ontology_version_id: str | None
    validation_report_id: str | None
    job_id: str | None
    candidate_count: int
    entity_count: int
    fused_entity_count: int
    triple_count: int
    fused_triple_count: int
    summary: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class BuildBatchDetailOut(BuildBatchOut):
    report: ValidationReportOut | None = None
    reports: list[ValidationReportOut] = Field(default_factory=list)
    graph: dict[str, Any] = Field(default_factory=dict)


class FusionCandidateOut(CamelModel):
    id: str
    project_id: str
    batch_id: str | None
    candidate_type: str
    entity_type: str | None
    left_key: str
    left_label: str
    left_payload: dict[str, Any] = Field(default_factory=dict)
    right_key: str
    right_label: str
    right_payload: dict[str, Any] = Field(default_factory=dict)
    predicate: str | None
    similarity: float
    match_reason: str
    confidence: float
    status: str
    decided_by: str | None
    decided_at: datetime | None
    created_at: datetime


class FusionDecisionIn(CamelModel):
    reason: str | None = Field(default=None, max_length=1000)


class FusionDecisionOut(CamelModel):
    candidate_id: str
    status: str
    decision_id: str
    merge_record_created: int = 0


class EntityAliasOut(CamelModel):
    id: str
    project_id: str
    entity_type: str
    canonical_key: str
    alias_value: str
    normalized_alias: str
    source: str
    batch_id: str | None
    decision_id: str | None
    created_at: datetime


class EntityMergeRecordOut(CamelModel):
    id: str
    project_id: str
    entity_type: str
    canonical_key: str
    canonical_label: str
    merged_count: int
    merged_values: list[str] = Field(default_factory=list)
    match_reason: str
    batch_id: str | None
    decision_id: str | None
    status: str
    created_at: datetime


class EntityMergeDetailOut(CamelModel):
    project_id: str
    entity_type: str | None
    canonical_key: str | None
    merges: list[EntityMergeRecordOut] = Field(default_factory=list)
    aliases: list[EntityAliasOut] = Field(default_factory=list)


# ---- 混合检索 -----------------------------------------------------
class RetrievalFiltersIn(CamelModel):
    document_ids: list[str] = Field(default_factory=list)
    version_ids: list[str] = Field(default_factory=list)
    clause_types: list[str] = Field(default_factory=list)
    validity_status: str = Field(
        default="ACTIVE",
        pattern="^(ACTIVE|REPEALED|ALL)$",
        description="条款效力过滤：ACTIVE=默认排除已废止，ALL=不过滤",
    )


class RetrievalSearchIn(CamelModel):
    query: str = Field(min_length=1, max_length=500)
    mode: str = Field(
        default="hybrid", pattern="^(bm25|vector|relation|hybrid)$"
    )
    top_k: int = Field(default=10, ge=1, le=50)
    filters: RetrievalFiltersIn = Field(default_factory=RetrievalFiltersIn)


class RetrievalHitOut(CamelModel):
    clause_id: str
    document_id: str
    document_title: str
    version_id: str
    version_no: int
    clause_no: str
    clause_type: str
    title: str | None = None
    snippet: str
    content: str
    page: int | None = None
    bbox: list[float] | None = None
    paragraph_index: int | None = None
    validity_status: str
    channels: list[str] = Field(default_factory=list)
    channel_ranks: dict[str, Any] = Field(default_factory=dict)
    scores: dict[str, Any] = Field(default_factory=dict)
    score: float
    rrf_score: float | None = None
    rank: int
    matched_terms: list[str] = Field(default_factory=list)


class RetrievalSearchOut(CamelModel):
    run_id: str
    query: str
    mode: str
    hits: list[RetrievalHitOut] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class RetrievalRunOut(CamelModel):
    id: str
    project_id: str
    query: str
    mode: str
    filters: dict[str, Any] = Field(default_factory=dict)
    top_k: int
    result_count: int
    embedding_provider: str
    is_model: bool
    elapsed_ms: int
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


# ---- 双引擎筛查 / 引用校验 / 融合 ---------------------------------
class DualScreeningCreate(CamelModel):
    provider: str = Field(default="heuristic", max_length=64)
    rule_ids: list[str] = Field(default_factory=list)
    rule_version_ids: list[str] = Field(default_factory=list)
    as_of: datetime | None = None


class ModelFindingOut(CamelModel):
    id: str
    project_id: str
    screening_run_id: str
    job_id: str | None
    provider: str
    provider_name: str
    is_model: bool
    object_type: str
    object_key: str
    stage: str | None
    finding_type: str
    risk_level: str
    description: str
    confidence: float
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    citation_status: str
    citation_summary: dict[str, Any] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ScreeningRunOut(CamelModel):
    id: str
    project_id: str
    job_id: str | None
    as_of: datetime | None
    status: str
    provider: str
    provider_name: str
    is_model: bool
    engines: dict[str, Any] = Field(default_factory=dict)
    stats: dict[str, Any] = Field(default_factory=dict)
    fusion_summary: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class CitationIssueOut(CamelModel):
    code: str
    message: str
    field: str | None = None


class CitationCheckOut(CamelModel):
    id: str
    project_id: str
    screening_run_id: str | None
    fused_finding_id: str | None
    target_type: str
    target_id: str
    clause_id: str | None
    clause_no: str | None
    document_id: str | None
    version_no: int | None
    page: int | None
    bbox: list[float] | None
    paragraph_index: int | None
    quote: str | None
    existence_ok: bool
    consistency_ok: bool
    coordinate_ok: bool
    accepted: bool
    issues: list[CitationIssueOut] = Field(default_factory=list)
    created_at: datetime


class CitationReportOut(CamelModel):
    scope: str
    scope_id: str
    status: str
    total: int
    accepted: int
    rejected: int
    by_code: dict[str, int] = Field(default_factory=dict)
    checks: list[CitationCheckOut] = Field(default_factory=list)


class FusedFindingOut(CamelModel):
    id: str
    project_id: str
    screening_run_id: str
    job_id: str | None
    stage: str | None
    object_type: str
    object_key: str
    finding_type: str
    risk_level: str
    description: str
    confidence: float
    status: str
    incomplete: bool
    requires_review: bool
    review_status: str
    conflict_level: str
    engine_status: dict[str, Any] = Field(default_factory=dict)
    citation_status: str
    citation_summary: dict[str, Any] = Field(default_factory=dict)
    rule_finding_ids: list[str] = Field(default_factory=list)
    model_finding_ids: list[str] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    conflict: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class FusedFindingDetailOut(FusedFindingOut):
    model_findings: list[ModelFindingOut] = Field(default_factory=list)
    citation_checks: list[CitationCheckOut] = Field(default_factory=list)


class ScreeningRunDetailOut(ScreeningRunOut):
    model_findings: list[ModelFindingOut] = Field(default_factory=list)
    fused_findings: list[FusedFindingOut] = Field(default_factory=list)


# ---- 人工复核 -----------------------------------------------------
class ReviewItemOut(CamelModel):
    id: str
    project_id: str
    screening_run_id: str
    job_id: str | None = None
    stage: str | None = None
    object_type: str
    object_key: str
    finding_type: str
    risk_level: str
    risk_label: str | None = None
    description: str
    confidence: float
    status: str
    incomplete: bool
    requires_review: bool
    review_status: str
    review_decision: str
    review_decision_label: str | None = None
    review_note: str | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    conflict_level: str
    engine_status: dict[str, Any] = Field(default_factory=dict)
    citation_status: str
    citation_summary: dict[str, Any] = Field(default_factory=dict)
    rule_finding_ids: list[str] = Field(default_factory=list)
    model_finding_ids: list[str] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    conflict: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime | None = None


class ReviewClauseOut(CamelModel):
    clause_id: str | None = None
    clause_no: str | None = None
    title: str | None = None
    content: str | None = None
    page: int | None = None
    bbox: list[float] | None = None
    paragraph_index: int | None = None
    document_id: str | None = None
    document_title: str | None = None
    version_no: int | None = None
    quote: str | None = None
    quotes: list[str] = Field(default_factory=list)
    resolved: bool = False
    reason: str | None = None


class ReviewRecordOut(CamelModel):
    id: str
    batch_id: str | None = None
    action: str
    from_status: str
    to_status: str
    opinion: str | None = None
    actor_id: str | None = None
    snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ReviewTargetDetailOut(CamelModel):
    item: ReviewItemOut
    clauses: list[ReviewClauseOut] = Field(default_factory=list)
    rule_findings: list[FindingOut] = Field(default_factory=list)
    rule_basis: list[dict[str, Any]] = Field(default_factory=list)
    model_findings: list[ModelFindingOut] = Field(default_factory=list)
    traces: list[InferenceTraceOut] = Field(default_factory=list)
    citation_checks: list[CitationCheckOut] = Field(default_factory=list)
    history: list[ReviewRecordOut] = Field(default_factory=list)


class ReviewActionIn(CamelModel):
    action: str = Field(pattern="^(CONFIRM|FALSE_POSITIVE|SUPPLEMENT|REOPEN)$")
    opinion: str | None = Field(default=None, max_length=2000)


class ReviewActionOut(CamelModel):
    item: ReviewItemOut
    record: ReviewRecordOut


class ReviewBatchIn(CamelModel):
    target_ids: list[str] = Field(min_length=1, max_length=200)
    action: str = Field(pattern="^(CONFIRM|FALSE_POSITIVE|SUPPLEMENT|REOPEN)$")
    opinion: str | None = Field(default=None, max_length=2000)


class ReviewBatchOut(CamelModel):
    batch_id: str
    project_id: str
    action: str
    target_count: int
    succeeded_count: int
    skipped_count: int
    opinion: str | None = None
    actor_id: str | None = None
    record_ids: list[str] = Field(default_factory=list)
    skipped: list[dict[str, Any]] = Field(default_factory=list)
    records: list[ReviewRecordOut] = Field(default_factory=list)
    created_at: datetime


# ---- 报告 ---------------------------------------------------------
class ReportTemplateOut(CamelModel):
    template_id: str
    version: str
    name: str
    report_type: str
    format: str
    description: str | None = None
    ref: str | None = None
    digest: str
    variables: list[dict[str, Any]] = Field(default_factory=list)
    sections: list[dict[str, Any]] = Field(default_factory=list)
    export_policy: dict[str, Any] = Field(default_factory=dict)


class ReportCreateIn(CamelModel):
    template_id: str = Field(min_length=1, max_length=64)
    screening_run_id: str | None = None
    title: str | None = Field(default=None, max_length=300)
    finding_ids: list[str] = Field(default_factory=list)


class ReportVersionOut(CamelModel):
    id: str
    report_id: str
    version_no: int
    digest: str
    note: str | None = None
    created_by: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ReportVersionDetailOut(ReportVersionOut):
    content: dict[str, Any] = Field(default_factory=dict)
    findings_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)


class ReportApprovalOut(CamelModel):
    id: str
    report_id: str
    report_version_id: str | None = None
    action: str
    from_status: str
    to_status: str
    opinion: str | None = None
    actor_id: str | None = None
    created_at: datetime


class ReportExportOut(CamelModel):
    id: str
    project_id: str
    report_id: str
    report_version_id: str | None = None
    format: str
    status: str
    file_name: str
    size_bytes: int
    sha256: str | None = None
    watermark: str
    font_mode: str | None = None
    font_embedded: bool
    is_official: bool
    generated_by: str | None = None
    error_message: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    download_url: str | None = None
    created_at: datetime


class ReportOut(CamelModel):
    id: str
    project_id: str
    template_id: str
    template_version: str
    template_digest: str
    report_type: str
    title: str
    screening_run_id: str | None = None
    status: str
    version_no: int
    current_version_id: str | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)
    rule_version_ids: list[str] = Field(default_factory=list)
    created_by: str | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_opinion: str | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None
    approval_opinion: str | None = None
    created_at: datetime
    updated_at: datetime


class ReportDetailOut(ReportOut):
    versions: list[ReportVersionOut] = Field(default_factory=list)
    approvals: list[ReportApprovalOut] = Field(default_factory=list)
    exports: list[ReportExportOut] = Field(default_factory=list)
    current_version: ReportVersionDetailOut | None = None


class ReportCompareOut(CamelModel):
    from_version_id: str
    to_version_id: str
    from_version_no: int
    to_version_no: int
    from_digest: str
    to_digest: str
    content_changed: bool
    summary: dict[str, Any] = Field(default_factory=dict)
    added: list[dict[str, Any]] = Field(default_factory=list)
    removed: list[dict[str, Any]] = Field(default_factory=list)
    conclusion_changes: list[dict[str, Any]] = Field(default_factory=list)


class ReportStatusActionIn(CamelModel):
    decision: str = Field(pattern="^(APPROVE|REJECT)$")
    opinion: str | None = Field(default=None, max_length=2000)


class ReportOpinionIn(CamelModel):
    opinion: str | None = Field(default=None, max_length=2000)


class ReportExportIn(CamelModel):
    format: str = Field(pattern="^(docx|xlsx|pdf)$")
    version_id: str | None = None


# ---- 运营统计 -----------------------------------------------------
class OperationsStatsOut(CamelModel):
    project_id: str
    run_id: str | None = None
    run_status: str | None = None
    screening_date: str | None = None
    definitions: dict[str, Any] = Field(default_factory=dict)
    totals: dict[str, Any] = Field(default_factory=dict)
    rule_hits: dict[str, Any] = Field(default_factory=dict)
    rule_feedback: list[dict[str, Any]] = Field(default_factory=list)
    distribution: dict[str, Any] = Field(default_factory=dict)
    high_frequency_entities: list[dict[str, Any]] = Field(default_factory=list)
    engine_consistency: dict[str, Any] = Field(default_factory=dict)
    citation: dict[str, Any] = Field(default_factory=dict)
    review_records: dict[str, Any] = Field(default_factory=dict)



# ---- 认证与授权 ---------------------------------------------------
class AuthConfigOut(CamelModel):
    auth_mode: str
    issuer: str
    client_id: str
    redirect_uri: str
    audience: str
    scopes: list[str] = Field(default_factory=lambda: ["openid", "profile"])
    mock_idp_enabled: bool = False
    jwks_enabled: bool = False
    token_ttl: int = 3600
    demo_users: list[dict[str, Any]] = Field(default_factory=list)


class MockLoginIn(CamelModel):
    tenant_id: str = Field(alias="tenantId", min_length=1, max_length=64)
    subject: str = Field(min_length=1, max_length=36)
    roles: list[str] = Field(default_factory=lambda: ["AUDITOR"])
    email: str | None = Field(default=None, max_length=255)
    name: str | None = Field(default=None, max_length=120)


class AuthorizeIn(CamelModel):
    tenant_id: str = Field(alias="tenantId", min_length=1, max_length=64)
    subject: str = Field(min_length=1, max_length=64)
    roles: list[str] = Field(default_factory=lambda: ["AUDITOR"])
    code_challenge: str = Field(min_length=20, max_length=128)
    code_challenge_method: str = Field(default="S256", pattern="^(S256|plain)$")
    client_id: str | None = None
    redirect_uri: str | None = None
    state: str | None = None
    email: str | None = None
    name: str | None = None


class AuthorizeOut(CamelModel):
    code: str
    state: str | None = None
    redirect_uri: str
    expires_in: int


class TokenIn(CamelModel):
    code: str = Field(min_length=8)
    code_verifier: str = Field(min_length=8, max_length=128)
    client_id: str | None = None
    redirect_uri: str | None = None
    grant_type: str = Field(default="authorization_code", pattern="^authorization_code$")


class TokenOut(CamelModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    scope: str = "openid profile"
    claims: dict[str, Any] = Field(default_factory=dict)


class MeOut(CamelModel):
    subject: str
    tenant_id: str
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    email: str | None = None
    name: str | None = None
    auth_mode: str = "header"
    token_expires_at: int | None = None


# ---- 系统管理 -----------------------------------------------------
class UserOut(CamelModel):
    id: str
    tenant_id: str
    email: str
    display_name: str
    role: str
    is_active: bool
    created_at: datetime


class UserCreateIn(CamelModel):
    email: str = Field(min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    display_name: str = Field(min_length=1, max_length=120)
    role: str = Field(default="AUDITOR", max_length=32)
    is_active: bool = True


class UserUpdateIn(CamelModel):
    role: str | None = Field(default=None, max_length=32)
    is_active: bool | None = None


class RoleOut(CamelModel):
    name: str
    permissions: list[str] = Field(default_factory=list)
    display_name: str


class AuditLogOut(CamelModel):
    id: str
    tenant_id: str
    actor_id: str | None
    action: str
    object_type: str
    object_id: str | None
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class SystemInfoOut(CamelModel):
    version: str
    auth_mode: str
    database: str
    graph_backend: str
    metrics_enabled: bool
    mock_idp_enabled: bool
    tenant_id: str
