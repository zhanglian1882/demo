"""五个白名单算子与字段取值。

算子语义统一为「合规判定」：返回 hit=True 表示命中疑点（即不合规）。
每个算子都会输出可回放的判断步骤（steps）与参与判断的事实值（values），
供 InferenceTrace 持久化与页面展示。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from compliance_core.graph import GraphStore
from compliance_rules.dsl import RuleDSL, ensure_utc
from compliance_rules.fields import is_field_path

RELATION_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")

COMPARISON_LABELS = {
    "lt": "<",
    "lte": "<=",
    "gt": ">",
    "gte": ">=",
    "eq": "=",
    "ne": "!=",
}


@dataclass(frozen=True)
class FactView:
    object_type: str
    object_key: str
    stage: str | None
    project_type: str | None
    attributes: dict[str, Any]
    evidence: list[dict[str, Any]] = field(default_factory=list)
    source: str | None = None

    @classmethod
    def from_row(cls, row: Any) -> "FactView":
        return cls(
            object_type=row.object_type,
            object_key=row.object_key,
            stage=row.stage,
            project_type=row.project_type,
            attributes=row.attributes or {},
            evidence=row.evidence or [],
            source=row.source,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FactView":
        return cls(
            object_type=str(data["objectType"]),
            object_key=str(data["objectKey"]),
            stage=data.get("stage"),
            project_type=data.get("projectType"),
            attributes=data.get("attributes") or {},
            evidence=data.get("evidence") or [],
            source=data.get("source"),
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "objectType": self.object_type,
            "objectKey": self.object_key,
            "stage": self.stage,
            "projectType": self.project_type,
            "attributes": self.attributes,
            "evidence": self.evidence,
            "source": self.source,
        }


@dataclass(frozen=True)
class Step:
    action: str
    detail: dict[str, Any]
    result: str

    def to_dict(self, index: int) -> dict[str, Any]:
        return {
            "index": index,
            "action": self.action,
            "detail": self.detail,
            "result": self.result,
        }


@dataclass
class OperatorResult:
    hit: bool
    reason: str
    values: dict[str, Any] = field(default_factory=dict)
    steps: list[Step] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def step_dicts(self) -> list[dict[str, Any]]:
        return [step.to_dict(index) for index, step in enumerate(self.steps, start=1)]


def get_param(params: dict[str, Any], name: str, default: Any = None) -> Any:
    """同时兼容 snake_case 与 camelCase 参数名。"""
    if name in params:
        return params[name]
    camel = "".join(part.capitalize() if index else part for index, part in enumerate(name.split("_")))
    if camel in params:
        return params[camel]
    return default


def resolve_field(attributes: dict[str, Any], path: str) -> tuple[bool, Any]:
    current: Any = attributes
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False, None
        current = current[part]
    if current is None:
        return False, None
    if isinstance(current, str) and not current.strip():
        return False, None
    if isinstance(current, (list, dict)) and not current:
        return False, None
    return True, current


def parse_number(value: Any) -> float:
    """解析数值：支持千分位、百分号、万元/亿元。"""
    if isinstance(value, bool):
        raise ValueError("布尔值不能作为数值")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("，", "").replace("¥", "").replace("￥", "")
    text = text.replace("元", "")
    if text.endswith("%"):
        return float(text[:-1]) / 100.0
    multiplier = 1.0
    for unit, factor in (("亿元", 1e8), ("万元", 1e4), ("亿", 1e8), ("万", 1e4)):
        if text.endswith(unit):
            text = text[: -len(unit)]
            multiplier = factor
            break
    return float(text) * multiplier


def parse_datetime(value: Any) -> datetime:
    """解析日期/时间，统一返回 UTC 时区。"""
    if isinstance(value, datetime):
        return ensure_utc(value) or value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    text = str(value).strip()
    text = text.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"无法解析日期: {value}") from exc
    return ensure_utc(parsed) or parsed


def _looks_like_date_path(raw: Any) -> bool:
    return isinstance(raw, str) and is_field_path(raw)


def _resolve_operand(
    raw: Any,
    attributes: dict[str, Any],
    *,
    key: str,
    steps: list[Step],
) -> tuple[bool, Any, str | None]:
    """字段路径走事实取值；否则视为字面量。返回 (ok, value, field_path)。"""
    if _looks_like_date_path(raw):
        ok, value = resolve_field(attributes, str(raw))
        steps.append(
            Step(
                action="resolve_field",
                detail={"field": raw, "value": value, "present": ok},
                result="OK" if ok else "MISSING",
            )
        )
        return ok, value, str(raw)
    steps.append(
        Step(action="resolve_literal", detail={"argument": key, "value": raw}, result="OK")
    )
    return True, raw, None


def _missing_result(
    params: dict[str, Any],
    *,
    missing: list[str],
    steps: list[Step],
    values: dict[str, Any],
    detail: str,
) -> OperatorResult:
    on_missing = str(get_param(params, "on_missing", "finding")).lower()
    steps.append(
        Step(
            action="missing_fact",
            detail={"missing": missing, "onMissing": on_missing, "note": detail},
            result="MISSING",
        )
    )
    if on_missing == "skip":
        return OperatorResult(False, "SKIP_MISSING_FACT", values, steps, missing)
    return OperatorResult(True, "MISSING_FACT", values, steps, missing)


def _invalid_result(
    params: dict[str, Any],
    *,
    steps: list[Step],
    values: dict[str, Any],
    detail: str,
) -> OperatorResult:
    on_missing = str(get_param(params, "on_missing", "finding")).lower()
    steps.append(Step(action="invalid_value", detail={"note": detail}, result="INVALID"))
    if on_missing == "skip":
        return OperatorResult(False, "SKIP_INVALID_VALUE", values, steps)
    return OperatorResult(True, "INVALID_VALUE", values, steps)


def _compare(left: float, right: float, comparison: str, tolerance: float) -> bool:
    """返回是否满足比较关系（满足=合规，不满足=命中）。"""
    if comparison == "lte":
        return left <= right + tolerance
    if comparison == "gte":
        return left >= right - tolerance
    if comparison == "lt":
        return left < right
    if comparison == "gt":
        return left > right
    if comparison == "eq":
        return abs(left - right) <= tolerance
    if comparison == "ne":
        return abs(left - right) > tolerance
    raise ValueError(f"不支持的比较符: {comparison}")


def numeric_compare(
    rule: RuleDSL, fact: FactView, params: dict[str, Any]
) -> OperatorResult:
    steps: list[Step] = []
    values: dict[str, Any] = {}
    params = dict(params)
    left_raw = params.get("left")
    right_raw = params.get("right")
    if left_raw is None or right_raw is None:
        return _invalid_result(params, steps=steps, values=values, detail="缺少 left/right 参数")

    left_ok, left_value, left_path = _resolve_operand(
        left_raw, fact.attributes, key="left", steps=steps
    )
    right_ok, right_value, right_path = _resolve_operand(
        right_raw, fact.attributes, key="right", steps=steps
    )
    if left_path:
        values[left_path] = left_value
    if right_path:
        values[right_path] = right_value

    missing = [path for path, ok in ((left_path, left_ok), (right_path, right_ok)) if path and not ok]
    if not left_ok or not right_ok:
        return _missing_result(
            params, missing=missing, steps=steps, values=values, detail="数值比较所需事实字段缺失"
        )

    try:
        left_num = parse_number(left_value)
        multiplier = float(get_param(params, "multiplier", 1) or 1)
        right_num = parse_number(right_value) * multiplier
    except (TypeError, ValueError) as exc:
        return _invalid_result(params, steps=steps, values=values, detail=str(exc))

    comparison = str(get_param(params, "comparison", "lte"))
    tolerance = float(get_param(params, "tolerance", 0) or 0)
    compliant = _compare(left_num, right_num, comparison, tolerance)
    steps.append(
        Step(
            action="numeric_compare",
            detail={
                "left": left_num,
                "right": right_num,
                "multiplier": multiplier,
                "comparison": comparison,
                "tolerance": tolerance,
                "label": f"{left_num} {COMPARISON_LABELS.get(comparison, comparison)} {right_num}",
            },
            result="PASS" if compliant else "VIOLATION",
        )
    )
    values["computed.right"] = right_num
    return OperatorResult(
        hit=not compliant,
        reason="NUMERIC_VIOLATION" if not compliant else "NUMERIC_OK",
        values=values,
        steps=steps,
    )


def time_compare(rule: RuleDSL, fact: FactView, params: dict[str, Any]) -> OperatorResult:
    steps: list[Step] = []
    values: dict[str, Any] = {}
    params = dict(params)
    left_raw = params.get("left")
    right_raw = params.get("right")
    if left_raw is None or right_raw is None:
        return _invalid_result(params, steps=steps, values=values, detail="缺少 left/right 参数")

    left_ok, left_value, left_path = _resolve_operand(
        left_raw, fact.attributes, key="left", steps=steps
    )
    right_ok, right_value, right_path = _resolve_operand(
        right_raw, fact.attributes, key="right", steps=steps
    )
    if left_path:
        values[left_path] = left_value
    if right_path:
        values[right_path] = right_value

    missing = [path for path, ok in ((left_path, left_ok), (right_path, right_ok)) if path and not ok]
    if not left_ok or not right_ok:
        return _missing_result(
            params, missing=missing, steps=steps, values=values, detail="时间比较所需事实字段缺失"
        )

    try:
        left_dt = parse_datetime(left_value)
        right_dt = parse_datetime(right_value)
    except ValueError as exc:
        return _invalid_result(params, steps=steps, values=values, detail=str(exc))

    comparison = str(get_param(params, "comparison", "lte"))
    tolerance_days = int(get_param(params, "tolerance_days", 0) or 0)
    right_adjusted = right_dt
    if comparison == "lte" and tolerance_days:
        right_adjusted = right_dt.fromtimestamp(right_dt.timestamp() + tolerance_days * 86400, tz=timezone.utc)
    elif comparison == "gte" and tolerance_days:
        right_adjusted = right_dt.fromtimestamp(right_dt.timestamp() - tolerance_days * 86400, tz=timezone.utc)

    compliant = _compare(
        left_dt.timestamp(), right_adjusted.timestamp(), comparison, tolerance=0
    )
    diff_days = (left_dt - right_dt).total_seconds() / 86400
    steps.append(
        Step(
            action="time_compare",
            detail={
                "left": left_dt.isoformat(),
                "right": right_dt.isoformat(),
                "comparison": comparison,
                "toleranceDays": tolerance_days,
                "diffDays": round(diff_days, 4),
                "label": f"{left_dt.date()} {COMPARISON_LABELS.get(comparison, comparison)} {right_dt.date()}",
            },
            result="PASS" if compliant else "VIOLATION",
        )
    )
    values["computed.diffDays"] = round(diff_days, 4)
    return OperatorResult(
        hit=not compliant,
        reason="TIME_VIOLATION" if not compliant else "TIME_OK",
        values=values,
        steps=steps,
    )


def consistency(rule: RuleDSL, fact: FactView, params: dict[str, Any]) -> OperatorResult:
    steps: list[Step] = []
    values: dict[str, Any] = {}
    params = dict(params)
    left_raw = params.get("left")
    right_raw = params.get("right")
    if left_raw is None or right_raw is None:
        return _invalid_result(params, steps=steps, values=values, detail="缺少 left/right 参数")

    left_ok, left_value, left_path = _resolve_operand(
        left_raw, fact.attributes, key="left", steps=steps
    )
    right_ok, right_value, right_path = _resolve_operand(
        right_raw, fact.attributes, key="right", steps=steps
    )
    if left_path:
        values[left_path] = left_value
    if right_path:
        values[right_path] = right_value

    missing = [path for path, ok in ((left_path, left_ok), (right_path, right_ok)) if path and not ok]
    if not left_ok or not right_ok:
        return _missing_result(
            params, missing=missing, steps=steps, values=values, detail="一致性比较所需事实字段缺失"
        )

    try:
        left_num = parse_number(left_value)
        right_num = parse_number(right_value)
    except (TypeError, ValueError) as exc:
        return _invalid_result(params, steps=steps, values=values, detail=str(exc))

    tolerance = float(get_param(params, "tolerance", 0) or 0)
    tolerance_rate = float(get_param(params, "tolerance_rate", 0) or 0)
    allowed = max(abs(tolerance), abs(right_num) * abs(tolerance_rate))
    diff = abs(left_num - right_num)
    compliant = diff <= allowed
    steps.append(
        Step(
            action="consistency",
            detail={
                "left": left_num,
                "right": right_num,
                "diff": diff,
                "allowed": allowed,
                "tolerance": tolerance,
                "toleranceRate": tolerance_rate,
            },
            result="PASS" if compliant else "VIOLATION",
        )
    )
    values["computed.diff"] = diff
    values["computed.allowed"] = allowed
    return OperatorResult(
        hit=not compliant,
        reason="CONSISTENCY_VIOLATION" if not compliant else "CONSISTENCY_OK",
        values=values,
        steps=steps,
    )


def existence(rule: RuleDSL, fact: FactView, params: dict[str, Any]) -> OperatorResult:
    steps: list[Step] = []
    values: dict[str, Any] = {}
    params = dict(params)
    field_path = params.get("field")
    if not isinstance(field_path, str) or not is_field_path(field_path):
        return _invalid_result(
            params, steps=steps, values=values, detail="field 必须是字段路径（如 bidder.qualificationNo）"
        )

    required = bool(get_param(params, "required", True))
    expected = get_param(params, "expected", None)
    present, value = resolve_field(fact.attributes, field_path)
    values[field_path] = value if present else None
    steps.append(
        Step(
            action="existence_check",
            detail={
                "field": field_path,
                "present": present,
                "value": value,
                "required": required,
                "expected": expected,
            },
            result="PRESENT" if present else "MISSING",
        )
    )
    hit = False
    reason = "EXISTS_OK"
    if required and not present:
        hit = True
        reason = "MISSING_FIELD"
    elif expected is not None and present and value != expected:
        hit = True
        reason = "VALUE_MISMATCH"
    steps.append(
        Step(
            action="existence_conclusion",
            detail={"required": required, "expected": expected, "present": present},
            result="VIOLATION" if hit else "PASS",
        )
    )
    return OperatorResult(hit=hit, reason=reason, values=values, steps=steps)


def path(
    rule: RuleDSL,
    fact: FactView,
    params: dict[str, Any],
    *,
    graph: GraphStore | None,
    tenant_id: str,
) -> OperatorResult:
    steps: list[Step] = []
    values: dict[str, Any] = {}
    params = dict(params)
    relation = params.get("relation")
    if not isinstance(relation, str) or not RELATION_RE.match(relation):
        return _invalid_result(params, steps=steps, values=values, detail="relation 必须是合法关系类型")

    max_hops = int(get_param(params, "max_hops", 1) or 1)
    if max_hops < 1 or max_hops > 3:
        return _invalid_result(params, steps=steps, values=values, detail="max_hops 只允许 1-3")
    to_type = params.get("to_type")
    to_key_raw = params.get("to_key")
    to_key_path: str | None = None
    to_key: str | None = None
    if to_key_raw is not None:
        ok, to_key_value, to_key_path = _resolve_operand(
            to_key_raw, fact.attributes, key="to_key", steps=steps
        )
        if not ok:
            return _missing_result(
                params,
                missing=[to_key_path or "to_key"],
                steps=steps,
                values=values,
                detail="路径终点字段缺失",
            )
        to_key = str(to_key_value)
        values[to_key_path or "to_key"] = to_key

    if graph is None:
        return _missing_result(
            params, missing=["graph"], steps=steps, values=values, detail="未配置图存储，无法执行路径算子"
        )

    try:
        start_exists = graph.node_exists(
            tenant_id=tenant_id, label=fact.object_type, key=fact.object_key
        )
        steps.append(
            Step(
                action="path_start",
                detail={"label": fact.object_type, "key": fact.object_key, "exists": start_exists},
                result="OK" if start_exists else "MISSING",
            )
        )
        if not start_exists:
            return _missing_result(
                params,
                missing=["graph.startNode"],
                steps=steps,
                values=values,
                detail="图中不存在起始节点",
            )

        queue: list[tuple[str, str, int, list[dict[str, Any]]]] = [
            (fact.object_type, fact.object_key, 0, [])
        ]
        visited: set[tuple[str, str]] = {(fact.object_type, fact.object_key)}
        found_path: list[dict[str, Any]] | None = None
        while queue and found_path is None:
            label, key, depth, trail = queue.pop(0)
            if depth >= max_hops:
                continue
            for edge in graph.neighbors(tenant_id=tenant_id, label=label, key=key):
                if edge.rel_type != relation:
                    continue
                hop = {
                    "relation": edge.rel_type,
                    "sourceLabel": edge.src_label,
                    "sourceKey": edge.src_key,
                    "targetLabel": edge.dst_label,
                    "targetKey": edge.dst_key,
                }
                target_matches = True
                if to_key is not None and edge.dst_key != to_key:
                    target_matches = False
                if to_type and edge.dst_label != to_type:
                    target_matches = False
                if target_matches:
                    found_path = [*trail, hop]
                    break
                node = (edge.dst_label, edge.dst_key)
                if node not in visited:
                    visited.add(node)
                    queue.append((edge.dst_label, edge.dst_key, depth + 1, [*trail, hop]))
        steps.append(
            Step(
                action="path_search",
                detail={
                    "relation": relation,
                    "toType": to_type,
                    "toKey": to_key,
                    "maxHops": max_hops,
                    "path": found_path,
                },
                result="FOUND" if found_path else "NOT_FOUND",
            )
        )
    except Exception as exc:  # 图库不可用时按缺失证据处理，并在步骤里写明原因
        steps.append(
            Step(
                action="path_search",
                detail={"error": f"{type(exc).__name__}: {exc}"},
                result="ERROR",
            )
        )
        return _missing_result(
            params, missing=["graph"], steps=steps, values=values, detail="图库查询失败"
        )

    if found_path:
        return OperatorResult(False, "PATH_FOUND", values, steps)
    return _missing_result(
        params,
        missing=["graph.path"],
        steps=steps,
        values=values,
        detail="未找到满足条件的图谱路径",
    )


OPERATORS = {
    "numeric_compare": numeric_compare,
    "time_compare": time_compare,
    "consistency": consistency,
    "existence": existence,
    "path": path,
}


def evaluate_operator(
    rule: RuleDSL,
    fact: FactView,
    *,
    graph: GraphStore | None = None,
    tenant_id: str = "",
) -> OperatorResult:
    operator = rule.judgement_logic.operator
    params = dict(rule.judgement_logic.parameters)
    if operator == "path":
        return path(rule, fact, params, graph=graph, tenant_id=tenant_id)
    return OPERATORS[operator](rule, fact, params)


def predicate_holds(predicate: Any, attributes: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    field_path = predicate.field
    present, value = resolve_field(attributes, field_path)
    expected = predicate.value
    if predicate.ref:
        ref_ok, expected = resolve_field(attributes, predicate.ref)
        present = present and ref_ok
    op = predicate.op
    if op == "exists":
        return present, {"field": field_path, "present": present, "op": op}
    if op == "not_exists":
        return (not present), {"field": field_path, "present": present, "op": op}
    if not present:
        return False, {"field": field_path, "present": False, "op": op}
    if op == "eq":
        return value == expected, {"field": field_path, "value": value, "expected": expected, "op": op}
    if op == "ne":
        return value != expected, {"field": field_path, "value": value, "expected": expected, "op": op}
    if op == "in":
        candidates = expected if isinstance(expected, (list, tuple, set)) else [expected]
        return value in candidates, {"field": field_path, "value": value, "expected": candidates, "op": op}
    try:
        left = parse_number(value)
        right = parse_number(expected)
    except (TypeError, ValueError):
        try:
            left = parse_datetime(value).timestamp()
            right = parse_datetime(expected).timestamp()
        except ValueError:
            return False, {"field": field_path, "value": value, "expected": expected, "op": op, "error": "无法比较"}
    result = _compare(left, right, op, tolerance=0)
    return result, {"field": field_path, "value": value, "expected": expected, "op": op}


def evaluate_predicates(rule: RuleDSL, fact: FactView) -> tuple[bool, list[dict[str, Any]]]:
    details: list[dict[str, Any]] = []
    for predicate in rule.applicable_condition.predicates:
        ok, detail = predicate_holds(predicate, fact.attributes)
        detail["matched"] = ok
        details.append(detail)
        if not ok:
            return False, details
    return True, details


__all__ = [
    "FactView",
    "OPERATORS",
    "OperatorResult",
    "Step",
    "evaluate_operator",
    "evaluate_predicates",
    "get_param",
    "parse_datetime",
    "parse_number",
    "predicate_holds",
    "resolve_field",
]
