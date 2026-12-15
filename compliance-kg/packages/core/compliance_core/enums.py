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
