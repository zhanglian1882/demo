"""compliance_changes：条款比对、影响分析、变更集、图谱快照与回退。"""

from compliance_changes.changeset import (
    ChangeSetError,
    apply_change_set,
    capture_snapshot,
    restore_snapshot,
    rollback_change_set,
)
from compliance_changes.diff import (
    ClauseSnapshot,
    DiffResult,
    compute_diffs,
    similarity,
    summarize,
)
from compliance_changes.impact import ImpactItem, analyze_impact
from compliance_changes.service import (
    CreatedChangeSet,
    compare_versions,
    create_change_set,
    load_clause_snapshots,
    serialize_diff,
)

__all__ = [
    "ChangeSetError",
    "ClauseSnapshot",
    "CreatedChangeSet",
    "DiffResult",
    "ImpactItem",
    "analyze_impact",
    "apply_change_set",
    "capture_snapshot",
    "compare_versions",
    "compute_diffs",
    "create_change_set",
    "load_clause_snapshots",
    "restore_snapshot",
    "rollback_change_set",
    "serialize_diff",
    "similarity",
    "summarize",
]
