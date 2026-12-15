"""规则校验：Schema、算子/字段白名单、静态检查、样例试跑与冲突预检。

校验只使用本地领域包配置与样例事实，不访问网络、不执行任意代码。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from compliance_rules.dsl import (
    ALLOWED_COMPARISONS,
    ALLOWED_ON_MISSING,
    ALLOWED_OPERATORS,
    ALLOWED_PREDICATE_OPS,
    ALLOWED_RISK_LEVELS,
    ALLOWED_STATUS,
    RuleDSL,
    ensure_utc,
)
from compliance_rules.fields import is_field_path, load_field_registry
from compliance_rules.operators import FactView, evaluate_operator, evaluate_predicates

SCHEMA_PATH = Path(__file__).with_name("rule.schema.json")
TEMPLATE_FIELD_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.]*)\}")
COMPUTED_FIELDS = {
    "computed.right",
    "computed.diffDays",
    "computed.diff",
    "computed.allowed",
}

OPERATOR_PARAM_KEYS: dict[str, set[str]] = {
    "numeric_compare": {
        "left",
        "right",
        "multiplier",
        "tolerance",
        "comparison",
        "on_missing",
        "onMissing",
    },
    "time_compare": {
        "left",
        "right",
        "comparison",
        "tolerance_days",
        "toleranceDays",
        "on_missing",
        "onMissing",
    },
    "consistency": {
        "left",
        "right",
        "tolerance",
        "tolerance_rate",
        "toleranceRate",
        "on_missing",
        "onMissing",
    },
    "existence": {"field", "required", "expected", "on_missing", "onMissing"},
    "path": {
        "relation",
        "to_type",
        "toType",
        "to_key",
        "toKey",
        "max_hops",
        "maxHops",
        "on_missing",
        "onMissing",
    },
}


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return ensure_utc(value).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


@dataclass
class Issue:
    code: str
    message: str
    path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "path": self.path}


@dataclass
class ValidationResult:
    valid: bool
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    dry_run: dict[str, Any] = field(default_factory=dict)
    normalized: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": [item.to_dict() for item in self.errors],
            "warnings": [item.to_dict() for item in self.warnings],
            "conflicts": self.conflicts,
            "dryRun": self.dry_run,
            "normalized": self.normalized,
        }


def _validate_schema(data: dict[str, Any]) -> list[Issue]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    issues: list[Issue] = []
    for error in sorted(validator.iter_errors(data), key=lambda item: list(item.absolute_path)):
        path = "/".join(str(part) for part in error.absolute_path)
        issues.append(Issue("SCHEMA_ERROR", error.message, path))
    return issues


def _check_field(
    field_path: Any,
    *,
    object_type: str,
    registry: dict[str, frozenset[str]],
    issues: list[Issue],
    location: str,
    required: bool = True,
) -> None:
    if not isinstance(field_path, str):
        issues.append(Issue("INVALID_FIELD", "字段必须是字符串", location))
        return
    if not is_field_path(field_path):
        issues.append(
            Issue("INVALID_FIELD_PATH", f"字段路径格式非法：{field_path}（应为 object.field）", location)
        )
        return
    allowed = registry.get(object_type)
    if allowed is None:
        issues.append(Issue("UNKNOWN_OBJECT_TYPE", f"未知对象类型：{object_type}", location))
        return
    if field_path not in allowed:
        severity = "INVALID_FIELD" if required else "FIELD_NOT_ALLOWED"
        issues.append(
            Issue(severity, f"字段不在白名单：{field_path}（对象 {object_type}）", location)
        )


def _check_parameters(
    rule: RuleDSL,
    registry: dict[str, frozenset[str]],
    errors: list[Issue],
    warnings: list[Issue],
) -> None:
    operator = rule.judgement_logic.operator
    params = rule.judgement_logic.parameters
    object_type = rule.applicable_condition.object_type

    if operator not in ALLOWED_OPERATORS:
        errors.append(Issue("OPERATOR_NOT_ALLOWED", f"算子不在白名单：{operator}", "judgementLogic/operator"))
        return
    allowed_keys = OPERATOR_PARAM_KEYS[operator]
    for key in params:
        if key not in allowed_keys:
            errors.append(
                Issue(
                    "PARAM_NOT_ALLOWED",
                    f"算子 {operator} 不允许参数 {key}；允许：{sorted(allowed_keys)}",
                    f"judgementLogic/parameters/{key}",
                )
            )

    def check_pair() -> None:
        left = params.get("left")
        right = params.get("right")
        if left is None:
            errors.append(Issue("MISSING_PARAM", "缺少参数 left", "judgementLogic/parameters/left"))
        else:
            _check_field(
                left,
                object_type=object_type,
                registry=registry,
                issues=errors,
                location="judgementLogic/parameters/left",
            )
        if right is None:
            errors.append(Issue("MISSING_PARAM", "缺少参数 right", "judgementLogic/parameters/right"))
        elif is_field_path(right):
            _check_field(
                right,
                object_type=object_type,
                registry=registry,
                issues=errors,
                location="judgementLogic/parameters/right",
            )
        # 非字段路径按字面量处理（数字/日期），无需字段白名单

    if operator in {"numeric_compare", "time_compare", "consistency"}:
        check_pair()
        comparison = params.get("comparison", "lte")
        if comparison not in ALLOWED_COMPARISONS:
            errors.append(
                Issue("INVALID_COMPARISON", f"比较符不在白名单：{comparison}", "judgementLogic/parameters/comparison")
            )
        on_missing = params.get("on_missing", params.get("onMissing", "finding"))
        if on_missing not in ALLOWED_ON_MISSING:
            errors.append(
                Issue("INVALID_ON_MISSING", f"onMissing 只能是 {ALLOWED_ON_MISSING}", "judgementLogic/parameters/on_missing")
            )
    elif operator == "existence":
        field_path = params.get("field")
        if field_path is None:
            errors.append(Issue("MISSING_PARAM", "缺少参数 field", "judgementLogic/parameters/field"))
        else:
            _check_field(
                field_path,
                object_type=object_type,
                registry=registry,
                issues=errors,
                location="judgementLogic/parameters/field",
            )
        on_missing = params.get("on_missing", params.get("onMissing", "finding"))
        if on_missing not in ALLOWED_ON_MISSING:
            errors.append(
                Issue("INVALID_ON_MISSING", f"onMissing 只能是 {ALLOWED_ON_MISSING}", "judgementLogic/parameters/on_missing")
            )
    elif operator == "path":
        relation = params.get("relation")
        if not isinstance(relation, str) or not re.match(r"^[A-Za-z][A-Za-z0-9_]{0,63}$", relation):
            errors.append(
                Issue("INVALID_RELATION", "relation 必须是合法关系类型（字母开头）", "judgementLogic/parameters/relation")
            )
        max_hops = params.get("max_hops", params.get("maxHops", 1))
        if not isinstance(max_hops, int) or max_hops < 1 or max_hops > 3:
            errors.append(Issue("INVALID_MAX_HOPS", "max_hops 只允许 1-3", "judgementLogic/parameters/max_hops"))
        to_key = params.get("to_key", params.get("toKey"))
        if to_key is not None:
            _check_field(
                to_key,
                object_type=object_type,
                registry=registry,
                issues=errors,
                location="judgementLogic/parameters/to_key",
            )
        on_missing = params.get("on_missing", params.get("onMissing", "finding"))
        if on_missing not in ALLOWED_ON_MISSING:
            errors.append(
                Issue("INVALID_ON_MISSING", f"onMissing 只能是 {ALLOWED_ON_MISSING}", "judgementLogic/parameters/on_missing")
            )

    # 适用范围谓词字段白名单
    for index, predicate in enumerate(rule.applicable_condition.predicates):
        if predicate.op not in ALLOWED_PREDICATE_OPS:
            errors.append(
                Issue("PREDICATE_NOT_ALLOWED", f"谓词算子不在白名单：{predicate.op}", f"applicableCondition/predicates/{index}/op")
            )
        _check_field(
            predicate.field,
            object_type=object_type,
            registry=registry,
            issues=errors,
            location=f"applicableCondition/predicates/{index}/field",
        )
        if predicate.ref:
            _check_field(
                predicate.ref,
                object_type=object_type,
                registry=registry,
                issues=errors,
                location=f"applicableCondition/predicates/{index}/ref",
            )
        if predicate.op in {"eq", "ne", "in", "gte", "lte", "gt", "lt"}:
            if predicate.value is None and not predicate.ref:
                errors.append(
                    Issue("MISSING_PREDICATE_VALUE", "谓词缺少 value 或 ref", f"applicableCondition/predicates/{index}")
                )

    # 描述模板占位符
    allowed_templates = set(registry.get(object_type, frozenset())) | COMPUTED_FIELDS
    for token in TEMPLATE_FIELD_RE.findall(rule.conclusion.description_template):
        if token not in allowed_templates:
            warnings.append(
                Issue(
                    "UNKNOWN_TEMPLATE_FIELD",
                    f"描述模板字段 {token} 不在白名单，渲染时会显示为缺失",
                    "conclusion/descriptionTemplate",
                )
            )


def _normalize_existing(entry: Any) -> dict[str, Any] | None:
    if isinstance(entry, dict):
        condition = entry.get("applicableCondition") or entry.get("applicable_condition") or {}
        conclusion = entry.get("conclusion") or {}
        rule_id = entry.get("ruleId") or entry.get("rule_id")
        if not rule_id:
            return None
        return {
            "ruleId": rule_id,
            "version": entry.get("version"),
            "priority": entry.get("priority", 0),
            "status": entry.get("status"),
            "objectType": condition.get("objectType") or condition.get("object_type"),
            "stages": condition.get("stages") or [],
            "projectTypes": condition.get("projectTypes") or condition.get("project_types") or [],
            "findingType": conclusion.get("findingType") or conclusion.get("finding_type"),
        }
    condition = getattr(entry, "applicable_condition", None) or {}
    conclusion = getattr(entry, "conclusion", None) or {}
    rule_id = getattr(entry, "rule_id", None)
    if not rule_id:
        return None
    return {
        "ruleId": rule_id,
        "version": getattr(entry, "version", None),
        "priority": getattr(entry, "priority", 0),
        "status": getattr(entry, "status", None),
        "objectType": condition.get("objectType") or condition.get("object_type"),
        "stages": condition.get("stages") or [],
        "projectTypes": condition.get("projectTypes") or condition.get("project_types") or [],
        "findingType": conclusion.get("findingType") or conclusion.get("finding_type"),
    }


def _overlaps(left: list[str], right: list[str]) -> bool:
    if not left or not right:
        return True  # 空列表视为不限范围
    return bool(set(left) & set(right))


def detect_conflicts(
    rule: RuleDSL, existing_rules: Iterable[Any] | None
) -> list[dict[str, Any]]:
    if not existing_rules:
        return []
    conflicts: list[dict[str, Any]] = []
    candidate = rule.applicable_condition
    for entry in existing_rules:
        other = _normalize_existing(entry)
        if other is None or other["ruleId"] == rule.rule_id:
            continue
        if other.get("status") not in (None, "active"):
            continue
        if other.get("objectType") != candidate.object_type:
            continue
        if other.get("findingType") != rule.conclusion.finding_type:
            continue
        if not _overlaps(candidate.stages, list(other.get("stages") or [])):
            continue
        if not _overlaps(candidate.project_types, list(other.get("projectTypes") or [])):
            continue
        conflicts.append(
            {
                "existingRuleId": other["ruleId"],
                "existingVersion": other["version"],
                "existingPriority": other.get("priority"),
                "candidatePriority": rule.priority,
                "message": (
                    "对象类型、疑点类型相同且适用条件重叠："
                    "同时命中时将按 priority 裁决（数值大者优先），请确认优先级与阈值差异"
                ),
                "overlap": {
                    "objectType": candidate.object_type,
                    "findingType": rule.conclusion.finding_type,
                    "stages": sorted(set(candidate.stages) & set(other.get("stages") or []))
                    or "不限",
                    "projectTypes": sorted(
                        set(candidate.project_types) & set(other.get("projectTypes") or [])
                    )
                    or "不限",
                },
            }
        )
    return conflicts


def dry_run_rule(
    rule: RuleDSL,
    facts: Iterable[Any],
    *,
    graph: Any = None,
    tenant_id: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    object_count = 0
    applicable_count = 0
    hit_count = 0
    for item in facts:
        view = item if isinstance(item, FactView) else (
            FactView.from_row(item) if hasattr(item, "object_type") else FactView.from_dict(item)
        )
        object_count += 1
        if view.object_type != rule.applicable_condition.object_type:
            continue
        condition = rule.applicable_condition
        if condition.stages and view.stage not in condition.stages:
            continue
        if condition.project_types and view.project_type not in condition.project_types:
            continue
        matched, predicate_steps = evaluate_predicates(rule, view)
        if not matched:
            if len(results) < limit:
                results.append(
                    {
                        "objectType": view.object_type,
                        "objectKey": view.object_key,
                        "applicable": False,
                        "hit": False,
                        "reason": "PREDICATE_NOT_MATCHED",
                        "predicates": predicate_steps,
                    }
                )
            continue
        applicable_count += 1
        outcome = evaluate_operator(rule, view, graph=graph, tenant_id=tenant_id)
        if outcome.hit:
            hit_count += 1
        if len(results) < limit:
            results.append(
                {
                    "objectType": view.object_type,
                    "objectKey": view.object_key,
                    "applicable": True,
                    "hit": outcome.hit,
                    "reason": outcome.reason,
                    "values": outcome.values,
                    "steps": outcome.step_dicts(),
                }
            )
    return {
        "objectCount": object_count,
        "applicableCount": applicable_count,
        "hitCount": hit_count,
        "truncated": object_count > limit,
        "results": results,
    }


def validate_rule_data(
    data: dict[str, Any],
    *,
    registry: dict[str, frozenset[str]] | None = None,
    sample_facts: Iterable[Any] | None = None,
    existing_rules: Iterable[Any] | None = None,
    graph: Any = None,
    tenant_id: str = "",
) -> ValidationResult:
    errors: list[Issue] = []
    warnings: list[Issue] = []
    normalized = _jsonable(data)
    errors.extend(_validate_schema(normalized))
    if errors:
        return ValidationResult(False, errors=errors, warnings=warnings)

    try:
        rule = RuleDSL.model_validate(normalized)
    except ValidationError as exc:
        for item in exc.errors():
            path = "/".join(str(part) for part in item["loc"])
            errors.append(Issue("DSL_ERROR", item["msg"], path))
        return ValidationResult(False, errors=errors, warnings=warnings)

    effective_from = ensure_utc(rule.effective_from)
    effective_to = ensure_utc(rule.effective_to)
    if effective_to is not None and effective_from is not None and effective_from >= effective_to:
        errors.append(Issue("INVALID_EFFECTIVE_WINDOW", "effectiveFrom 必须早于 effectiveTo", "effectiveFrom"))
    if rule.status not in ALLOWED_STATUS:
        errors.append(Issue("INVALID_STATUS", f"status 只能是 {ALLOWED_STATUS}", "status"))
    if rule.conclusion.risk_level not in ALLOWED_RISK_LEVELS:
        errors.append(Issue("INVALID_RISK_LEVEL", "riskLevel 非法", "conclusion/riskLevel"))

    registry = registry or load_field_registry()
    _check_parameters(rule, registry, errors, warnings)

    for index, ref in enumerate(rule.legal_basis.clause_refs):
        if "#" not in ref:
            warnings.append(
                Issue(
                    "CLAUSE_REF_FORMAT",
                    f"条款引用建议使用「文档标题#条款编号」格式：{ref}",
                    f"legalBasis/clauseRefs/{index}",
                )
            )

    conflicts = detect_conflicts(rule, existing_rules)

    dry_run: dict[str, Any] = {"skipped": True, "reason": "未提供样例事实"}
    if sample_facts is not None:
        facts = list(sample_facts)
        if facts:
            dry_run = dry_run_rule(rule, facts, graph=graph, tenant_id=tenant_id)
        else:
            dry_run = {"skipped": True, "reason": "样例事实为空"}

    return ValidationResult(
        valid=not errors,
        errors=errors,
        warnings=warnings,
        conflicts=conflicts,
        dry_run=dry_run,
        normalized=rule.to_dict(),
    )


__all__ = [
    "OPERATOR_PARAM_KEYS",
    "Issue",
    "ValidationResult",
    "detect_conflicts",
    "dry_run_rule",
    "validate_rule_data",
]
