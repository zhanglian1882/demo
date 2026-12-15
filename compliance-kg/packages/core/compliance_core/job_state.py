"""任务状态机。

规则（第一阶段最小闭环，后续任务只在此处扩展，不在业务代码里散落判断）：

    QUEUED   -> RUNNING | CANCELLED
    RUNNING  -> SUCCEEDED | FAILED | CANCELLED
    SUCCEEDED/FAILED/CANCELLED -> （终态，不可再迁移）

幂等：同一状态重复设置视为合法（返回 False，表示未发生状态变化）。
"""

from __future__ import annotations

from compliance_core.enums import JobStatus

TERMINAL_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
)

ALLOWED_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED}),
    JobStatus.RUNNING: frozenset(
        {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
    ),
    JobStatus.SUCCEEDED: frozenset(),
    JobStatus.FAILED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}


class InvalidJobTransition(ValueError):
    """非法状态迁移。"""

    def __init__(self, current: JobStatus, target: JobStatus) -> None:
        self.current = current
        self.target = target
        super().__init__(f"非法任务状态迁移: {current.value} -> {target.value}")


def can_transition(current: JobStatus, target: JobStatus) -> bool:
    """判断 current 是否允许迁移到 target（同状态视为合法幂等操作）。"""
    if current is target:
        return True
    return target in ALLOWED_TRANSITIONS[current]


def ensure_transition(current: JobStatus, target: JobStatus) -> None:
    """非法迁移直接抛 InvalidJobTransition。"""
    if not can_transition(current, target):
        raise InvalidJobTransition(current, target)


def is_terminal(status: JobStatus) -> bool:
    return status in TERMINAL_STATUSES
