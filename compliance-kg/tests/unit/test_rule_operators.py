"""五个白名单算子的单元测试（含路径算子与图库租户隔离）。"""

from __future__ import annotations

from typing import Any

import pytest

from compliance_core.graph import MemoryGraphStore
from compliance_rules.dsl import RuleDSL
from compliance_rules.operators import FactView, evaluate_operator, parse_number


def _fact(attributes: dict[str, Any], object_type: str = "Bid", key: str = "BID-1") -> FactView:
    return FactView(
        object_type=object_type,
        object_key=key,
        stage="投标",
        project_type="工程",
        attributes=attributes,
    )


def _rule(operator: str, parameters: dict[str, Any], *, object_type: str = "Bid") -> RuleDSL:
    return RuleDSL.model_validate(
        {
            "ruleId": "TEST-RULE-001",
            "version": "1.0.0",
            "name": "测试规则",
            "domainPack": "audit",
            "applicableCondition": {
                "objectType": object_type,
                "projectTypes": [],
                "stages": [],
                "predicates": [],
            },
            "judgementLogic": {"operator": operator, "parameters": parameters},
            "conclusion": {
                "findingType": "测试疑点",
                "riskLevel": "medium",
                "descriptionTemplate": "测试 {bid.bondAmount}",
            },
            "legalBasis": {"clauseRefs": []},
            "priority": 100,
            "effectiveFrom": "2026-01-01T00:00:00+08:00",
            "effectiveTo": None,
            "status": "active",
        }
    )


def test_numeric_compare_reports_violation_and_pass():
    rule = _rule(
        "numeric_compare",
        {
            "left": "bid.bondAmount",
            "right": "bid.controlPrice",
            "multiplier": 0.02,
            "comparison": "lte",
        },
    )
    bad = evaluate_operator(rule, _fact({"bid": {"bondAmount": 500000, "controlPrice": 20000000}}))
    assert bad.hit is True and bad.reason == "NUMERIC_VIOLATION"
    assert bad.values["bid.bondAmount"] == 500000
    assert bad.values["computed.right"] == 400000

    good = evaluate_operator(rule, _fact({"bid": {"bondAmount": 300000, "controlPrice": 20000000}}))
    assert good.hit is False


def test_numeric_compare_missing_fact_respects_on_missing():
    rule = _rule(
        "numeric_compare",
        {"left": "bid.bondAmount", "right": 30, "comparison": "gte", "onMissing": "skip"},
    )
    result = evaluate_operator(rule, _fact({"bid": {}}))
    assert result.hit is False
    assert result.reason == "SKIP_MISSING_FACT"

    rule_finding = _rule(
        "numeric_compare",
        {"left": "bid.bondAmount", "right": 30, "comparison": "gte", "onMissing": "finding"},
    )
    result2 = evaluate_operator(rule_finding, _fact({"bid": {}}))
    assert result2.hit is True and result2.reason == "MISSING_FACT"


def test_time_compare_expiry_before_open_date():
    rule = _rule(
        "time_compare",
        {
            "left": "bidder.qualificationExpiry",
            "right": "bid.openDate",
            "comparison": "gte",
        },
    )
    expired = evaluate_operator(
        rule,
        _fact(
            {
                "bid": {"openDate": "2026-01-20"},
                "bidder": {"qualificationExpiry": "2025-12-31"},
            }
        ),
    )
    assert expired.hit is True
    assert expired.values["computed.diffDays"] < 0

    valid = evaluate_operator(
        rule,
        _fact(
            {
                "bid": {"openDate": "2026-01-20"},
                "bidder": {"qualificationExpiry": "2026-06-30"},
            }
        ),
    )
    assert valid.hit is False


def test_time_compare_tolerance_days():
    rule = _rule(
        "time_compare",
        {
            "left": "contract.signDate",
            "right": "award.noticeDate",
            "comparison": "lte",
            "toleranceDays": 30,
        },
        object_type="Contract",
    )
    late = evaluate_operator(
        rule,
        _fact(
            {"contract": {"signDate": "2026-03-20"}, "award": {"noticeDate": "2026-02-01"}},
            object_type="Contract",
            key="CON-1",
        ),
    )
    assert late.hit is True

    on_time = evaluate_operator(
        rule,
        _fact(
            {"contract": {"signDate": "2026-02-20"}, "award": {"noticeDate": "2026-02-01"}},
            object_type="Contract",
            key="CON-2",
        ),
    )
    assert on_time.hit is False


def test_consistency_tolerance_and_rate():
    rule = _rule(
        "consistency",
        {"left": "invoice.amount", "right": "contract.amount", "tolerance": 0.01},
        object_type="Invoice",
    )
    mismatch = evaluate_operator(
        rule,
        _fact(
            {"invoice": {"amount": 1200000}, "contract": {"amount": 1000000}},
            object_type="Invoice",
            key="INV-1",
        ),
    )
    assert mismatch.hit is True and mismatch.reason == "CONSISTENCY_VIOLATION"

    same = evaluate_operator(
        rule,
        _fact(
            {"invoice": {"amount": 500000}, "contract": {"amount": 500000}},
            object_type="Invoice",
            key="INV-2",
        ),
    )
    assert same.hit is False

    rate_rule = _rule(
        "consistency",
        {
            "left": "invoice.amount",
            "right": "contract.amount",
            "toleranceRate": 0.05,
        },
        object_type="Invoice",
    )
    within_rate = evaluate_operator(
        rate_rule,
        _fact(
            {"invoice": {"amount": 1040000}, "contract": {"amount": 1000000}},
            object_type="Invoice",
            key="INV-3",
        ),
    )
    assert within_rate.hit is False


def test_existence_missing_and_expected_value():
    rule = _rule(
        "existence",
        {"field": "winner.qualificationNo", "required": True},
        object_type="Award",
    )
    missing = evaluate_operator(
        rule,
        _fact({"winner": {"name": "云帆建设"}}, object_type="Award", key="AWD-1"),
    )
    assert missing.hit is True and missing.reason == "MISSING_FIELD"

    present = evaluate_operator(
        rule,
        _fact(
            {"winner": {"qualificationNo": "D123"}}, object_type="Award", key="AWD-2"
        ),
    )
    assert present.hit is False

    expected_rule = _rule(
        "existence",
        {"field": "winner.qualificationNo", "required": True, "expected": "D999"},
        object_type="Award",
    )
    mismatch = evaluate_operator(
        expected_rule,
        _fact(
            {"winner": {"qualificationNo": "D123"}}, object_type="Award", key="AWD-3"
        ),
    )
    assert mismatch.hit is True and mismatch.reason == "VALUE_MISMATCH"


def test_path_operator_found_missing_and_tenant_isolation():
    graph = MemoryGraphStore(path=None)
    graph.upsert_node(tenant_id="t1", label="Payment", key="PAY-1")
    graph.upsert_node(tenant_id="t1", label="Contract", key="CON-1")
    graph.upsert_edge(
        tenant_id="t1",
        rel_type="PAYS",
        src_label="Payment",
        src_key="PAY-1",
        dst_label="Contract",
        dst_key="CON-1",
    )
    rule = _rule(
        "path",
        {"relation": "PAYS", "toType": "Contract", "maxHops": 1, "onMissing": "finding"},
        object_type="Payment",
    )
    found = evaluate_operator(
        rule,
        _fact({}, object_type="Payment", key="PAY-1"),
        graph=graph,
        tenant_id="t1",
    )
    assert found.hit is False and found.reason == "PATH_FOUND"

    missing = evaluate_operator(
        rule,
        _fact({}, object_type="Payment", key="PAY-404"),
        graph=graph,
        tenant_id="t1",
    )
    assert missing.hit is True and missing.reason == "MISSING_FACT"

    other_tenant = evaluate_operator(
        rule,
        _fact({}, object_type="Payment", key="PAY-1"),
        graph=graph,
        tenant_id="t2",
    )
    assert other_tenant.hit is True
    graph.close()


def test_parse_number_supports_common_formats():
    assert parse_number("1,200,000") == 1200000
    assert parse_number("2%") == pytest.approx(0.02)
    assert parse_number("1.2万元") == pytest.approx(12000)
    assert parse_number("3亿元") == pytest.approx(300000000)
