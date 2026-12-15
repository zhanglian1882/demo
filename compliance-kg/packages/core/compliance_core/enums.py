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
