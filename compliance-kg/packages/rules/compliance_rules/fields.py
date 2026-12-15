"""规则字段白名单。

字段白名单来自领域包本体 `domain-packs/audit/ontology/ontology.yaml` 的 `ruleFields`：
每个对象类型显式列出允许被规则引用的字段路径，规则校验与引擎都以此为准。
这样新增字段只需改领域包配置，而不是改核心代码。
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

from compliance_core.config import REPO_ROOT

FIELD_PATH_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+$")

# 领域包缺失时的兜底白名单（与 domain-packs/audit/ontology/ontology.yaml 保持一致）
DEFAULT_FIELD_REGISTRY: dict[str, tuple[str, ...]] = {
    "Bid": (
        "bid.bondAmount",
        "bid.controlPrice",
        "bid.validityDays",
        "bid.openDate",
        "bidder.name",
        "bidder.qualificationExpiry",
        "bidder.qualificationNo",
    ),
    "Contract": (
        "contract.amount",
        "contract.signDate",
        "award.noticeDate",
        "award.winnerName",
        "invoice.amount",
        "payment.amount",
    ),
    "Award": ("award.noticeDate", "award.winnerName", "winner.qualificationNo"),
    "Invoice": ("invoice.amount", "invoice.number", "contract.amount", "payment.amount"),
    "Payment": ("payment.amount", "payment.contractKey", "contract.amount"),
}


def is_field_path(value: object) -> bool:
    return isinstance(value, str) and bool(FIELD_PATH_RE.match(value))


@lru_cache(maxsize=8)
def load_field_registry(
    pack_root: str | None = None, pack_id: str = "audit"
) -> dict[str, frozenset[str]]:
    root = Path(pack_root) if pack_root else REPO_ROOT / "domain-packs"
    ontology_path = root / pack_id / "ontology" / "ontology.yaml"
    if ontology_path.is_file():
        try:
            data = yaml.safe_load(ontology_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            data = {}
        rule_fields = data.get("ruleFields") if isinstance(data, dict) else None
        if isinstance(rule_fields, dict) and rule_fields:
            registry: dict[str, frozenset[str]] = {}
            for object_type, fields in rule_fields.items():
                if isinstance(fields, list):
                    registry[str(object_type)] = frozenset(str(item) for item in fields)
            if registry:
                return registry
    return {key: frozenset(value) for key, value in DEFAULT_FIELD_REGISTRY.items()}


def allowed_fields(object_type: str, registry: dict[str, frozenset[str]]) -> frozenset[str]:
    return registry.get(object_type, frozenset())
