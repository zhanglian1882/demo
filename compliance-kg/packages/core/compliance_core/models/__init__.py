"""正本模型聚合导出。

导入本模块即完成全部 mapper 注册，供 alembic 与 Base.metadata.create_all 使用。
"""

from compliance_core.models.audit import AuditLog
from compliance_core.models.base import Base, utcnow
from compliance_core.models.change import (
    ChangeSet,
    ChangeSetItem,
    ClauseDiff,
    ClauseValidity,
    GraphSnapshot,
    IndexOutbox,
)
from compliance_core.models.clause import Clause, Entity, ExtractedTriple
from compliance_core.models.document import Document, DocumentVersion
from compliance_core.models.job import Job
from compliance_core.models.project import Project
from compliance_core.models.quality import (
    BuildBatch,
    EntityAlias,
    EntityMergeRecord,
    FusionCandidate,
    FusionDecision,
    OntologyConstraintDefinition,
    OntologyEntityType,
    OntologyPropertyDefinition,
    OntologyRelationType,
    OntologyVersion,
    ValidationIssue,
    ValidationReport,
)
from compliance_core.models.rule import (
    Finding,
    InferenceTrace,
    ProjectFact,
    RuleDefinition,
    RuleVersion,
)
from compliance_core.models.report import (
    Report,
    ReportApproval,
    ReportExport,
    ReportVersion,
    ReviewBatch,
    ReviewRecord,
)
from compliance_core.models.retrieval import (
    CitationCheck,
    FusedFinding,
    ModelFinding,
    RetrievalHit,
    RetrievalRun,
    ScreeningRun,
)
from compliance_core.models.tenant import Tenant
from compliance_core.models.user import User

__all__ = [
    "AuditLog",
    "Base",
    "BuildBatch",
    "ChangeSet",
    "ChangeSetItem",
    "CitationCheck",
    "Clause",
    "ClauseDiff",
    "ClauseValidity",
    "Document",
    "DocumentVersion",
    "Entity",
    "EntityAlias",
    "EntityMergeRecord",
    "ExtractedTriple",
    "Finding",
    "FusedFinding",
    "FusionCandidate",
    "FusionDecision",
    "GraphSnapshot",
    "IndexOutbox",
    "InferenceTrace",
    "Job",
    "ModelFinding",
    "OntologyConstraintDefinition",
    "OntologyEntityType",
    "OntologyPropertyDefinition",
    "OntologyRelationType",
    "OntologyVersion",
    "Project",
    "ProjectFact",
    "Report",
    "ReportApproval",
    "ReportExport",
    "ReportVersion",
    "RetrievalHit",
    "RetrievalRun",
    "ReviewBatch",
    "ReviewRecord",
    "RuleDefinition",
    "RuleVersion",
    "ScreeningRun",
    "Tenant",
    "User",
    "ValidationIssue",
    "ValidationReport",
    "utcnow",
]
