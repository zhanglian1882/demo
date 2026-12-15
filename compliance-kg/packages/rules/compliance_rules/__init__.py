"""规则 DSL 与规则引擎（第三阶段）。"""

from compliance_rules.dsl import RuleDSL, parse_rule_text, rule_from_version_row
from compliance_rules.engine import ENGINE_NAME, RuleEngine, run_screening
from compliance_rules.operators import FactView, evaluate_operator, evaluate_predicates
from compliance_rules.validation import ValidationResult, detect_conflicts, validate_rule_data

__all__ = [
    "ENGINE_NAME",
    "FactView",
    "RuleDSL",
    "RuleEngine",
    "ValidationResult",
    "detect_conflicts",
    "evaluate_operator",
    "evaluate_predicates",
    "parse_rule_text",
    "rule_from_version_row",
    "run_screening",
    "validate_rule_data",
]
