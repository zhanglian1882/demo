"""仓储层：所有查询必须显式带租户条件。

隔离策略（第一阶段）：
- 所有面向业务的仓储继承 TenantScopedRepository，构造时绑定 tenant_id；
- 每个读写语句都强制附加 `tenant_id = :tenant_id`，不存在"忘记加过滤"的路径；
- 跨租户访问统一表现为"找不到"（None / 空列表），由 API 层转 404，
  不返回 403，避免泄露对象存在性。

PostgreSQL 行级安全（RLS）作为 Task 7 的加固项，本阶段不启用，
因此隔离正确性依赖本层 + 测试用例（tests/integration/test_api_tenant_isolation.py）。
"""

from compliance_core.repositories.audit import AuditLogRepository
from compliance_core.repositories.base import TenantScopedRepository
from compliance_core.repositories.changes import (
    ChangeSetItemRepository,
    ChangeSetRepository,
    ClauseDiffRepository,
    ClauseValidityRepository,
    GraphSnapshotRepository,
    IndexOutboxRepository,
)
from compliance_core.repositories.documents import (
    ClauseRepository,
    DocumentRepository,
    DocumentVersionRepository,
    EntityRepository,
    TripleRepository,
)
from compliance_core.repositories.jobs import JobRepository, JobQueue
from compliance_core.repositories.projects import ProjectRepository
from compliance_core.repositories.quality import (
    BuildBatchRepository,
    EntityAliasRepository,
    EntityMergeRecordRepository,
    FusionCandidateRepository,
    FusionDecisionRepository,
    OntologyRepository,
    ValidationReportRepository,
)
from compliance_core.repositories.rules import (
    FindingRepository,
    InferenceTraceRepository,
    ProjectFactRepository,
    RuleDefinitionRepository,
    RuleVersionRepository,
)
from compliance_core.repositories.operations import (
    ReportApprovalRepository,
    ReportExportRepository,
    ReportRepository,
    ReportVersionRepository,
    ReviewBatchRepository,
    ReviewRecordRepository,
)
from compliance_core.repositories.retrieval import (
    CitationCheckRepository,
    FusedFindingRepository,
    ModelFindingRepository,
    RetrievalCorpusRepository,
    RetrievalRunRepository,
    ScreeningRunRepository,
)
from compliance_core.repositories.tenants import TenantRepository
from compliance_core.repositories.users import UserRepository

__all__ = [
    "AuditLogRepository",
    "BuildBatchRepository",
    "ChangeSetItemRepository",
    "ChangeSetRepository",
    "CitationCheckRepository",
    "ClauseDiffRepository",
    "ClauseRepository",
    "ClauseValidityRepository",
    "DocumentRepository",
    "DocumentVersionRepository",
    "EntityAliasRepository",
    "EntityMergeRecordRepository",
    "EntityRepository",
    "FindingRepository",
    "FusedFindingRepository",
    "FusionCandidateRepository",
    "FusionDecisionRepository",
    "GraphSnapshotRepository",
    "IndexOutboxRepository",
    "InferenceTraceRepository",
    "JobQueue",
    "JobRepository",
    "ModelFindingRepository",
    "OntologyRepository",
    "ProjectFactRepository",
    "ProjectRepository",
    "ReportApprovalRepository",
    "ReportExportRepository",
    "ReportRepository",
    "ReportVersionRepository",
    "RetrievalCorpusRepository",
    "RetrievalRunRepository",
    "ReviewBatchRepository",
    "ReviewRecordRepository",
    "RuleDefinitionRepository",
    "RuleVersionRepository",
    "ScreeningRunRepository",
    "TenantRepository",
    "TenantScopedRepository",
    "TripleRepository",
    "UserRepository",
    "ValidationReportRepository",
]
