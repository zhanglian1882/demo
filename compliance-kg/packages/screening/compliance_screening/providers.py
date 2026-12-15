"""模型筛查 provider 接口与本地实现。

明确标注：
- `HeuristicModelProvider` 是**本地启发式**实现（provider=heuristic，is_model=false），
  只做关键词定位 + 阈值比较，不是大模型，也不联网；
- `NullModelProvider` 模拟"模型服务不可用"，用于验证双引擎故障隔离；
- 接入真实模型时实现 `ModelScreeningProvider` 协议，并在注册表登记即可。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol, runtime_checkable


class ModelProviderUnavailable(RuntimeError):
    """模型服务不可用（网络/额度/未配置），由双引擎编排层隔离。"""


class ModelProviderError(RuntimeError):
    """provider 执行失败（输入或内部错误）。"""


@dataclass(frozen=True)
class ModelScreeningRequest:
    project_id: str
    project_code: str
    project_name: str
    project_type: str | None
    facts: list[dict[str, Any]] = field(default_factory=list)
    clauses: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class ModelFindingDraft:
    object_type: str
    object_key: str
    stage: str | None
    finding_type: str
    risk_level: str
    description: str
    confidence: float = 0.6
    evidence: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "objectType": self.object_type,
            "objectKey": self.object_key,
            "stage": self.stage,
            "findingType": self.finding_type,
            "riskLevel": self.risk_level,
            "description": self.description,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "raw": self.raw,
        }


@runtime_checkable
class ModelScreeningProvider(Protocol):
    name: str
    provider_name: str
    is_model: bool
    available: bool
    note: str

    def screen(self, request: ModelScreeningRequest) -> list[ModelFindingDraft]: ...


def _first_clause(
    clauses: list[dict[str, Any]], keywords: tuple[str, ...], fallback_nos: tuple[str, ...] = ()
) -> dict[str, Any] | None:
    """先按更具体的关键词找条款，同一关键词下优先命中指定条款号。

    避免"保证金"先命中招标公告里的泛化表述，而错过真正的保证金条款。
    """
    for keyword in keywords:
        matched = [
            clause for clause in clauses if keyword and keyword in (clause.get("content") or "")
        ]
        if not matched:
            continue
        for clause_no in fallback_nos:
            for clause in matched:
                if clause.get("clauseNo") == clause_no:
                    return clause
        return matched[0]
    for clause_no in fallback_nos:
        for clause in clauses:
            if clause.get("clauseNo") == clause_no:
                return clause
    return None


def _clause_evidence(clause: dict[str, Any] | None) -> list[dict[str, Any]]:
    if clause is None:
        return []
    content = clause.get("content") or ""
    quote = content[:80].strip()
    return [
        {
            "type": "clause",
            "clauseId": clause.get("clauseId"),
            "clauseNo": clause.get("clauseNo"),
            "documentId": clause.get("documentId"),
            "documentTitle": clause.get("documentTitle"),
            "versionNo": clause.get("versionNo"),
            "page": clause.get("page"),
            "bbox": clause.get("bbox"),
            "paragraphIndex": clause.get("paragraphIndex"),
            "quote": quote,
            "source": "heuristic-provider",
        }
    ]


def _fact_evidence(fact: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "fact",
        "objectType": fact.get("objectType"),
        "objectKey": fact.get("objectKey"),
        "stage": fact.get("stage"),
        "attributes": fact.get("attributes") or {},
        "source": fact.get("source") or "project_facts",
    }


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class HeuristicModelProvider:
    """本地启发式 provider：用关键词 + 阈值模拟模型筛查，供演示与回归测试。"""

    name = "heuristic"
    provider_name = "本地启发式（关键词+阈值）"
    is_model = False
    available = True
    note = "本地启发式 provider，不调用公网大模型；结论仅用于演示与回归"

    def screen(self, request: ModelScreeningRequest) -> list[ModelFindingDraft]:
        drafts: list[ModelFindingDraft] = []
        for fact in request.facts:
            object_type = str(fact.get("objectType") or "")
            object_key = str(fact.get("objectKey") or "")
            stage = fact.get("stage")
            attributes = fact.get("attributes") or {}
            if object_type == "Bid":
                drafts.extend(
                    self._screen_bid(request, fact, object_type, object_key, stage, attributes)
                )
            elif object_type == "Contract":
                drafts.extend(
                    self._screen_contract(request, fact, object_type, object_key, stage, attributes)
                )
            elif object_type == "Invoice":
                drafts.extend(
                    self._screen_invoice(request, fact, object_type, object_key, stage, attributes)
                )
            elif object_type == "Award":
                drafts.extend(
                    self._screen_award(request, fact, object_type, object_key, stage, attributes)
                )
        return drafts

    def _screen_bid(
        self,
        request: ModelScreeningRequest,
        fact: dict[str, Any],
        object_type: str,
        object_key: str,
        stage: Any,
        attributes: dict[str, Any],
    ) -> list[ModelFindingDraft]:
        drafts: list[ModelFindingDraft] = []
        bid = attributes.get("bid") or {}
        bidder = attributes.get("bidder") or {}
        bond = _number(bid.get("bondAmount"))
        control = _number(bid.get("controlPrice"))
        if bond is not None and control:
            ratio = bond / control
            if ratio > 0.02:
                drafts.append(
                    ModelFindingDraft(
                        object_type=object_type,
                        object_key=object_key,
                        stage=str(stage) if stage else None,
                        finding_type="投标保证金超限",
                        risk_level="medium",
                        description=(
                            f"保证金 {bond:.0f} 元占控制价 {ratio:.2%}，超过 2% 参考上限"
                        ),
                        confidence=0.78,
                        evidence=[
                            _fact_evidence(fact),
                            *_clause_evidence(
                                _first_clause(
                                    request.clauses, ("投标保证金", "保证金"), ("第五条",)
                                )
                            ),
                        ],
                        raw={"ratio": round(ratio, 6)},
                    )
                )
            elif 0.019 <= ratio <= 0.02:
                drafts.append(
                    ModelFindingDraft(
                        object_type=object_type,
                        object_key=object_key,
                        stage=str(stage) if stage else None,
                        finding_type="投标保证金比例接近上限",
                        risk_level="low",
                        description=f"保证金占比 {ratio:.2%} 接近 2% 上限，建议复核",
                        confidence=0.62,
                        evidence=[
                            _fact_evidence(fact),
                            *_clause_evidence(
                                _first_clause(
                                    request.clauses, ("投标保证金", "保证金"), ("第五条",)
                                )
                            ),
                        ],
                        raw={"ratio": round(ratio, 6)},
                    )
                )
        validity = _number(bid.get("validityDays"))
        if validity is not None and validity < 30:
            drafts.append(
                ModelFindingDraft(
                    object_type=object_type,
                    object_key=object_key,
                    stage=str(stage) if stage else None,
                    finding_type="投标有效期不足",
                    risk_level="medium",
                    description=f"投标有效期 {validity:.0f} 天，低于 30 天参考值",
                    confidence=0.74,
                    evidence=[
                        _fact_evidence(fact),
                        *_clause_evidence(
                            _first_clause(
                                request.clauses, ("投标有效期", "有效期"), ("第三条",)
                            )
                        ),
                    ],
                    raw={"validityDays": validity},
                )
            )
        expiry = _parse_date(bidder.get("qualificationExpiry"))
        open_date = _parse_date(bid.get("openDate"))
        if expiry is not None and open_date is not None and expiry < open_date:
            drafts.append(
                ModelFindingDraft(
                    object_type=object_type,
                    object_key=object_key,
                    stage=str(stage) if stage else None,
                    finding_type="资质有效期异常",
                    risk_level="high",
                    description=f"资质有效期 {expiry} 早于开标日期 {open_date}",
                    confidence=0.82,
                    evidence=[
                        _fact_evidence(fact),
                        *_clause_evidence(
                            _first_clause(request.clauses, ("资质",), ("第六条",))
                        ),
                    ],
                    raw={
                        "qualificationExpiry": expiry.isoformat(),
                        "openDate": open_date.isoformat(),
                    },
                )
            )
        return drafts

    def _screen_contract(
        self,
        request: ModelScreeningRequest,
        fact: dict[str, Any],
        object_type: str,
        object_key: str,
        stage: Any,
        attributes: dict[str, Any],
    ) -> list[ModelFindingDraft]:
        contract = attributes.get("contract") or {}
        award = attributes.get("award") or {}
        sign_date = _parse_date(contract.get("signDate"))
        notice_date = _parse_date(award.get("noticeDate"))
        if sign_date is not None and notice_date is not None:
            days = (sign_date - notice_date).days
            if days > 30:
                return [
                    ModelFindingDraft(
                        object_type=object_type,
                        object_key=object_key,
                        stage=str(stage) if stage else None,
                        finding_type="合同签订超期",
                        risk_level="medium",
                        description=f"合同签订距中标通知书 {days} 天，超过 30 天",
                        confidence=0.77,
                        evidence=[
                            _fact_evidence(fact),
                            *_clause_evidence(
                                _first_clause(
                                    request.clauses, ("合同", "签订"), ("第十条",)
                                )
                            ),
                        ],
                        raw={"days": days},
                    )
                ]
        return []

    def _screen_invoice(
        self,
        request: ModelScreeningRequest,
        fact: dict[str, Any],
        object_type: str,
        object_key: str,
        stage: Any,
        attributes: dict[str, Any],
    ) -> list[ModelFindingDraft]:
        invoice = attributes.get("invoice") or {}
        contract = attributes.get("contract") or {}
        amount = _number(invoice.get("amount"))
        contract_amount = _number(contract.get("amount"))
        if (
            amount is not None
            and contract_amount is not None
            and abs(amount - contract_amount) > 0.01
        ):
            return [
                ModelFindingDraft(
                    object_type=object_type,
                    object_key=object_key,
                    stage=str(stage) if stage else None,
                    finding_type="发票金额与合同不一致",
                    risk_level="high",
                    description=(
                        f"发票金额 {amount:.2f} 元与合同金额 {contract_amount:.2f} 元不一致"
                    ),
                    confidence=0.8,
                    evidence=[
                        _fact_evidence(fact),
                        *_clause_evidence(
                            _first_clause(
                                request.clauses, ("发票", "付款", "金额"), ("第十二条",)
                            )
                        ),
                    ],
                    raw={"invoiceAmount": amount, "contractAmount": contract_amount},
                )
            ]
        return []

    def _screen_award(
        self,
        request: ModelScreeningRequest,
        fact: dict[str, Any],
        object_type: str,
        object_key: str,
        stage: Any,
        attributes: dict[str, Any],
    ) -> list[ModelFindingDraft]:
        winner = attributes.get("winner") or {}
        if not str(winner.get("qualificationNo") or "").strip():
            award = attributes.get("award") or {}
            return [
                ModelFindingDraft(
                    object_type=object_type,
                    object_key=object_key,
                    stage=str(stage) if stage else None,
                    finding_type="中标人资质证书缺失",
                    risk_level="high",
                    description=f"中标人 {award.get('winnerName') or winner.get('name') or object_key} 未登记资质证书编号",
                    confidence=0.81,
                    evidence=[
                        _fact_evidence(fact),
                        *_clause_evidence(
                            _first_clause(request.clauses, ("资质",), ("第六条",))
                        ),
                    ],
                    raw={"winner": winner},
                )
            ]
        return []


class NullModelProvider:
    """模拟模型服务不可用：screen 直接抛异常，由双引擎层隔离。"""

    name = "null"
    provider_name = "NullModel（模拟不可用）"
    is_model = False
    available = False
    note = "测试/演示用桩：模拟模型服务不可用，不产生任何结论"

    def screen(self, request: ModelScreeningRequest) -> list[ModelFindingDraft]:
        raise ModelProviderUnavailable("模型服务不可用（NullModelProvider）")


PROVIDER_FACTORIES = {
    "heuristic": HeuristicModelProvider,
    "null": NullModelProvider,
}


def resolve_provider(name: str | None = None) -> ModelScreeningProvider:
    key = (name or "heuristic").strip().lower()
    factory = PROVIDER_FACTORIES.get(key)
    if factory is None:
        raise ModelProviderError(f"未知的模型 provider: {name}")
    return factory()


__all__ = [
    "HeuristicModelProvider",
    "ModelFindingDraft",
    "ModelProviderError",
    "ModelProviderUnavailable",
    "ModelScreeningProvider",
    "ModelScreeningRequest",
    "NullModelProvider",
    "PROVIDER_FACTORIES",
    "resolve_provider",
]
