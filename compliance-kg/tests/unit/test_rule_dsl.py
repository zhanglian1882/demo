"""规则 DSL 校验：Schema、算子/字段白名单、静态检查、试跑与冲突预检。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import yaml

from compliance_rules.validation import validate_rule_data

RULE_FILES = [
    "bid-bond.yaml",
    "bid-validity.yaml",
    "bid-qualification.yaml",
    "contract-sign-deadline.yaml",
    "invoice-amount-consistency.yaml",
    "bidder-qualification-existence.yaml",
]


def _rule(pack_dir: Path, name: str = "bid-bond.yaml") -> dict:
    return yaml.safe_load((pack_dir / "rule-templates" / name).read_text(encoding="utf-8"))


def _sample_facts() -> list[dict]:
    path = Path(__file__).resolve().parents[2] / "samples" / "project-facts.sample.json"
    return json.loads(path.read_text(encoding="utf-8"))["facts"]


def test_all_domain_pack_rules_are_valid_and_hit_sample_facts(audit_pack_dir: Path):
    facts = _sample_facts()
    for name in RULE_FILES:
        result = validate_rule_data(_rule(audit_pack_dir, name), sample_facts=facts)
        assert result.valid, (name, [item.to_dict() for item in result.errors])
        assert result.dry_run["hitCount"] == 1, (name, result.dry_run)
        hits = [item for item in result.dry_run["results"] if item["hit"]]
        assert hits and hits[0]["steps"], f"{name} 命中结果缺少判断步骤"


def test_unknown_operator_is_rejected(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    data["judgementLogic"]["operator"] = "eval_js"
    result = validate_rule_data(data)
    assert result.valid is False
    assert any(item.code in {"SCHEMA_ERROR", "OPERATOR_NOT_ALLOWED"} for item in result.errors)


def test_unknown_parameter_is_rejected(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    data["judgementLogic"]["parameters"]["script"] = "return true"
    result = validate_rule_data(data)
    assert result.valid is False
    assert any(item.code == "PARAM_NOT_ALLOWED" for item in result.errors)


def test_field_outside_whitelist_is_rejected(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    data["judgementLogic"]["parameters"]["left"] = "bid.unknownAmount"
    result = validate_rule_data(data)
    assert result.valid is False
    assert any(item.code == "INVALID_FIELD" for item in result.errors)


def test_unknown_object_type_is_rejected(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    data["applicableCondition"]["objectType"] = "Spacecraft"
    result = validate_rule_data(data)
    assert result.valid is False
    assert any(item.code == "UNKNOWN_OBJECT_TYPE" for item in result.errors)


def test_invalid_effective_window_is_rejected(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    data["effectiveFrom"] = "2026-06-01T00:00:00+08:00"
    data["effectiveTo"] = "2026-01-01T00:00:00+08:00"
    result = validate_rule_data(data)
    assert result.valid is False
    assert any(item.code == "INVALID_EFFECTIVE_WINDOW" for item in result.errors)


def test_invalid_version_pattern_is_rejected(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    data["version"] = "v1"
    result = validate_rule_data(data)
    assert result.valid is False
    assert any(item.code == "SCHEMA_ERROR" for item in result.errors)


def test_dry_run_reports_steps_and_values(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    result = validate_rule_data(data, sample_facts=_sample_facts())
    assert result.valid
    hit = next(item for item in result.dry_run["results"] if item["hit"])
    assert hit["objectKey"] == "BID-2026-001"
    assert hit["values"]["bid.bondAmount"] == 500000
    actions = [step["action"] for step in hit["steps"]]
    assert "resolve_field" in actions and "numeric_compare" in actions


def test_conflict_precheck_flags_overlapping_rules(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    existing = copy.deepcopy(data)
    existing["ruleId"] = "AUDIT-BID-BOND-CTRL-999"
    existing["version"] = "1.0.0"
    existing["priority"] = 60
    existing["status"] = "active"
    result = validate_rule_data(data, existing_rules=[existing])
    assert result.valid
    assert len(result.conflicts) == 1
    assert result.conflicts[0]["existingRuleId"] == "AUDIT-BID-BOND-CTRL-999"
    assert result.conflicts[0]["overlap"]["findingType"] == "投标保证金超限"


def test_conflict_precheck_ignores_different_finding_type(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    existing = copy.deepcopy(data)
    existing["ruleId"] = "AUDIT-BID-BOND-OTHER"
    existing["conclusion"]["findingType"] = "另一个疑点类型"
    result = validate_rule_data(data, existing_rules=[existing])
    assert result.conflicts == []


def test_unknown_template_placeholder_warns(audit_pack_dir: Path):
    data = _rule(audit_pack_dir)
    data["conclusion"]["descriptionTemplate"] = "保证金 {bid.unknownField} 异常"
    result = validate_rule_data(data)
    assert any(item.code == "UNKNOWN_TEMPLATE_FIELD" for item in result.warnings)
