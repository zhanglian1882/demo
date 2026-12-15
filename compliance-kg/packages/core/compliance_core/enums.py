"""平台级枚举定义。

本阶段只落地统一任务状态枚举，其余枚举（项目状态等）用受限字符串常量表达，
待领域包与规则引擎落地后再收敛为枚举。
"""

from __future__ import annotations

from enum import Enum


class JobStatus(str, Enum):
    """统一任务状态：所有长任务（接入/解析/构建/筛查/报告）共用一套状态。"""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TenantStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class ProjectStatus(str, Enum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class RuleStatus(str, Enum):
    """规则版本状态：draft 不参与筛查，active 生效，disabled 由人工禁用。"""

    DRAFT = "draft"
    ACTIVE = "active"
    DISABLED = "disabled"


class FindingStatus(str, Enum):
    """疑点状态：第三阶段只落 OPEN，复核流程在后续阶段实现。"""

    OPEN = "OPEN"
    CONFIRMED = "CONFIRMED"
    DISMISSED = "DISMISSED"


class TraceDecision(str, Enum):
    """同一对象同一疑点类型的多规则裁决结果。"""

    SELECTED = "SELECTED"
    SUPPRESSED = "SUPPRESSED"


class DiffChangeType(str, Enum):
    """条款比对差异类型（设计文档动态更新流程第 2 步）。"""

    ADDED = "ADDED"
    MODIFIED = "MODIFIED"
    REPEALED = "REPEALED"
    SPLIT = "SPLIT"
    MERGED = "MERGED"


class ReviewStatus(str, Enum):
    """无法自动锚定条款的人工确认状态。"""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class ChangeSetStatus(str, Enum):
    """变更集状态机：draft → applied → rolled_back。"""

    DRAFT = "draft"
    APPLIED = "applied"
    ROLLED_BACK = "rolled_back"


class ClauseValidityStatus(str, Enum):
    """条款效力状态：变更集应用后写入，回退时按快照恢复。"""

    ACTIVE = "ACTIVE"
    REPEALED = "REPEALED"


class IndexStatus(str, Enum):
    """索引占位状态：应用时写 PENDING，回退时置 REVERTED。"""

    PENDING = "PENDING"
    APPLIED = "APPLIED"
    REVERTED = "REVERTED"


class RetrievalMode(str, Enum):
    """检索模式：三路单通道 + 混合（RRF 融合）。"""

    BM25 = "bm25"
    VECTOR = "vector"
    RELATION = "relation"
    HYBRID = "hybrid"


class RetrievalChannel(str, Enum):
    """混合检索中的单路通道。"""

    BM25 = "BM25"
    VECTOR = "VECTOR"
    RELATION = "RELATION"


class ScreeningRunStatus(str, Enum):
    """双引擎筛查运行状态。

    DEGRADED=单引擎失败但另一引擎有结果；FAILED=双引擎均失败。
    """

    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"


class EngineStatus(str, Enum):
    """单个引擎的执行状态。"""

    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class FusedFindingStatus(str, Enum):
    """融合结论状态：双引擎一致、单引擎、冲突待复核。"""

    ALIGNED = "ALIGNED"
    RULE_ONLY = "RULE_ONLY"
    MODEL_ONLY = "MODEL_ONLY"
    CONFLICT = "CONFLICT"


class FusedReviewStatus(str, Enum):
    """融合结论的人工复核状态。"""

    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class CitationStatus(str, Enum):
    """引用校验总状态：任一引用失败即 REJECTED，缺少引用为 UNCHECKED。"""

    ACCEPTED = "ACCEPTED"
    PARTIAL = "PARTIAL"
    REJECTED = "REJECTED"
    UNCHECKED = "UNCHECKED"


class ReviewDecision(str, Enum):
    """人工复核结论：待复核 → 确认疑点 / 误报，补充说明不改变结论。"""

    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    FALSE_POSITIVE = "FALSE_POSITIVE"


class ReviewAction(str, Enum):
    """复核动作：确认、误报、补充说明、重新打开。"""

    CONFIRM = "CONFIRM"
    FALSE_POSITIVE = "FALSE_POSITIVE"
    SUPPLEMENT = "SUPPLEMENT"
    REOPEN = "REOPEN"


class ReportStatus(str, Enum):
    """报告状态机：草稿 → 待复核 → 已复核 → 已审批；任一环节可驳回。"""

    DRAFT = "DRAFT"
    PENDING_REVIEW = "PENDING_REVIEW"
    REVIEWED = "REVIEWED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ReportApprovalAction(str, Enum):
    """报告流转动作（复核与审批分别留痕）。"""

    SUBMIT = "SUBMIT"
    REVIEW_APPROVE = "REVIEW_APPROVE"
    REVIEW_REJECT = "REVIEW_REJECT"
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class ReportExportFormat(str, Enum):
    """报告导出格式。"""

    DOCX = "docx"
    XLSX = "xlsx"
    PDF = "pdf"


class ReportExportStatus(str, Enum):
    """导出结果：成功 / 失败 / 环境不具备（例如中文字体不可用）。"""

    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNAVAILABLE = "UNAVAILABLE"
