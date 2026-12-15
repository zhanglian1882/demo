"""统一任务状态枚举与状态机单元测试。"""

from __future__ import annotations

import pytest

from compliance_core.enums import JobStatus
from compliance_core.job_state import (
    ALLOWED_TRANSITIONS,
    TERMINAL_STATUSES,
    InvalidJobTransition,
    can_transition,
    ensure_transition,
    is_terminal,
)


def test_job_status_has_exactly_five_values():
    assert [s.value for s in JobStatus] == [
        "QUEUED",
        "RUNNING",
        "SUCCEEDED",
        "FAILED",
        "CANCELLED",
    ]


def test_job_status_is_str_enum_for_json_serialization():
    assert isinstance(JobStatus.QUEUED, str)
    assert JobStatus.QUEUED == "QUEUED"


def test_terminal_statuses_are_exactly_three():
    assert TERMINAL_STATUSES == {
        JobStatus.SUCCEEDED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    }
    for status in TERMINAL_STATUSES:
        assert is_terminal(status)
    assert not is_terminal(JobStatus.QUEUED)
    assert not is_terminal(JobStatus.RUNNING)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (JobStatus.QUEUED, JobStatus.RUNNING),
        (JobStatus.QUEUED, JobStatus.CANCELLED),
        (JobStatus.RUNNING, JobStatus.SUCCEEDED),
        (JobStatus.RUNNING, JobStatus.FAILED),
        (JobStatus.RUNNING, JobStatus.CANCELLED),
    ],
)
def test_allowed_transitions(current: JobStatus, target: JobStatus):
    assert can_transition(current, target)
    ensure_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (JobStatus.QUEUED, JobStatus.SUCCEEDED),
        (JobStatus.QUEUED, JobStatus.FAILED),
        (JobStatus.SUCCEEDED, JobStatus.RUNNING),
        (JobStatus.FAILED, JobStatus.RUNNING),
        (JobStatus.CANCELLED, JobStatus.RUNNING),
        (JobStatus.SUCCEEDED, JobStatus.CANCELLED),
    ],
)
def test_forbidden_transitions(current: JobStatus, target: JobStatus):
    assert not can_transition(current, target)
    with pytest.raises(InvalidJobTransition):
        ensure_transition(current, target)


def test_same_status_is_idempotent():
    for status in JobStatus:
        assert can_transition(status, status)
        ensure_transition(status, status)


def test_every_status_has_transition_entry():
    assert set(ALLOWED_TRANSITIONS) == set(JobStatus)
