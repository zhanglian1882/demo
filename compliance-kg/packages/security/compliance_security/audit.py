"""安全相关审计动作常量。

审计表 `audit_logs` 只增不改；这里集中定义动作名，避免字符串散落导致查询口径不一致。
既有业务动作（rule.version.created 等）保持不变，本模块只补认证、授权与运维动作。
"""

from __future__ import annotations


class AuditAction:
    LOGIN_SUCCEEDED = "auth.login.succeeded"
    LOGIN_FAILED = "auth.login.failed"
    TOKEN_ISSUED = "auth.token.issued"
    TOKEN_REJECTED = "auth.token.rejected"
    USER_CREATED = "auth.user.created"
    USER_UPDATED = "auth.user.updated"
    ROLE_CHANGED = "auth.role.changed"
    # 规则变更沿用既有动作名，这里显式列出便于审计查询
    RULE_VERSION_CREATED = "rule.version.created"
    RULE_STATUS_CHANGED = "rule.status.changed"
    REPORT_EXPORTED = "report.exported"
    REPORT_DOWNLOADED = "report.export.downloaded"


SECURITY_AUDIT_ACTIONS = frozenset(
    {
        AuditAction.LOGIN_SUCCEEDED,
        AuditAction.LOGIN_FAILED,
        AuditAction.TOKEN_ISSUED,
        AuditAction.TOKEN_REJECTED,
        AuditAction.USER_CREATED,
        AuditAction.USER_UPDATED,
        AuditAction.ROLE_CHANGED,
        AuditAction.RULE_VERSION_CREATED,
        AuditAction.RULE_STATUS_CHANGED,
        AuditAction.REPORT_EXPORTED,
        AuditAction.REPORT_DOWNLOADED,
    }
)
