"""规则 DSL 模型与解析。

DSL 字段与设计文档 Task 4 一致：
ruleId、version、name、domainPack、applicableCondition、judgementLogic、conclusion、
legalBasis、priority、effectiveFrom、effectiveTo、status。

关键约束：
- 只允许白名单算子（numeric_compare / time_compare / consistency / existence / path）；
- 判断参数只允许"字段路径 + 字面量 + 数值系数"，不执行任何表达式或脚本；
- 规则内容不可变：checksum 覆盖除 status 外的全部字段，启用/禁用不会改变校验和。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

ALLOWED_OPERATORS = (
    "numeric_compare",
    "time_compare",
    "consistency",
    "existence",
    "path",
)

ALLOWED_STATUS = ("draft", "active", "disabled")
ALLOWED_RISK_LEVELS = ("low", "medium", "high", "critical")
ALLOWED_PREDICATE_OPS = ("exists", "not_exists", "eq", "ne", "in", "gte", "lte", "gt", "lt")
ALLOWED_COMPARISONS = ("lt", "lte", "gt", "gte", "eq", "ne")
ALLOWED_ON_MISSING = ("finding", "skip")


def to_camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.capitalize() for part in rest)


class DSLModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        alias_generator=to_camel,
        frozen=True,
    )


class Predicate(DSLModel):
    """适用范围谓词：只用于判断对象是否进入规则，不产生判断步骤。"""

    field: str = Field(min_length=3, max_length=128)
    op: Literal["exists", "not_exists", "eq", "ne", "in", "gte", "lte", "gt", "lt"]
    value: Any = None
    ref: str | None = Field(default=None, max_length=128)

    @field_validator("ref")
    @classmethod
    def _ref_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("ref 不能为空字符串")
        return value


class ApplicableCondition(DSLModel):
    object_type: str = Field(min_length=1, max_length=64)
    project_types: list[str] = Field(default_factory=list)
    stages: list[str] = Field(default_factory=list)
    predicates: list[Predicate] = Field(default_factory=list)


class JudgementLogic(DSLModel):
    operator: Literal[
        "numeric_compare", "time_compare", "consistency", "existence", "path"
    ]
    parameters: dict[str, Any] = Field(default_factory=dict)


class Conclusion(DSLModel):
    finding_type: str = Field(min_length=1, max_length=128)
    risk_level: Literal["low", "medium", "high", "critical"]
    description_template: str = Field(min_length=1, max_length=2000)


class LegalBasis(DSLModel):
    clause_refs: list[str] = Field(default_factory=list)


class RuleDSL(DSLModel):
    rule_id: str = Field(min_length=3, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)
    domain_pack: str = Field(min_length=1, max_length=64)
    applicable_condition: ApplicableCondition
    judgement_logic: JudgementLogic
    conclusion: Conclusion
    legal_basis: LegalBasis = Field(default_factory=LegalBasis)
    priority: int = Field(ge=0, le=1000)
    effective_from: datetime
    effective_to: datetime | None = None
    status: Literal["draft", "active", "disabled"] = "draft"

    def content_dict(self) -> dict[str, Any]:
        """除 status 外的规范结构（用于校验和/版本冻结比对）。"""
        data = self.model_dump(by_alias=True, mode="json")
        data.pop("status", None)
        return data

    def checksum(self) -> str:
        canonical = json.dumps(
            self.content_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, mode="json")


def ensure_utc(value: datetime | None) -> datetime | None:
    """统一成 UTC 时区；SQLite 读出的 datetime 常常是 naive。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def parse_rule_text(text: str) -> dict[str, Any]:
    """按内容自动识别 JSON / YAML。"""
    stripped = text.lstrip()
    if not stripped:
        raise ValueError("规则内容为空")
    if stripped[0] in "{[":
        data = json.loads(text)
    else:
        data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError("规则顶层必须是映射（key: value）")
    return data


def rule_from_version_row(row: Any) -> RuleDSL:
    """把 ORM 行还原为 DSL，并统一时区。"""
    data = row.dsl_dict()
    data["effectiveFrom"] = ensure_utc(row.effective_from)
    data["effectiveTo"] = ensure_utc(row.effective_to)
    return RuleDSL.model_validate(data)


_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.]*)\}")


def render_template(template: str, values: dict[str, Any]) -> str:
    """把 `{field.path}` 替换为实际值；缺值显示"缺失"（不把占位符带进结论）。"""

    def _fmt(value: Any) -> str:
        if value is None:
            return "缺失"
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, datetime):
            return value.date().isoformat()
        return str(value)

    return _PLACEHOLDER.sub(lambda match: _fmt(values.get(match.group(1))), template)



__all__ = [
    "ALLOWED_COMPARISONS",
    "ALLOWED_ON_MISSING",
    "ALLOWED_OPERATORS",
    "ALLOWED_PREDICATE_OPS",
    "ALLOWED_RISK_LEVELS",
    "ALLOWED_STATUS",
    "ApplicableCondition",
    "Conclusion",
    "JudgementLogic",
    "LegalBasis",
    "Predicate",
    "RuleDSL",
    "ensure_utc",
    "parse_rule_text",
    "render_template",
    "rule_from_version_row",
]
