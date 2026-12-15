"""运营统计：规则命中、误报率、分布、高发主体、双引擎一致性与误报回流。

口径（同时通过 API 的 definitions 字段对外声明）：
- 默认统计项目最近一次筛查运行；可用 runId 指定；
- 规则命中 = 该次筛查任务写入的 Finding 数（规则引擎 SELECTED 结论）；
- 误报率 = 误报数 / 已复核数（已复核 = 确认 + 误报）；
- 模型与规则一致性 = ALIGNED / 融合结论总数；
- 误报回流：用融合结论的 ruleFindingIds 反查规则，按规则统计误报数。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from compliance_core.enums import ReviewDecision
from compliance_core.repositories import (
    FindingRepository,
    FusedFindingRepository,
    ScreeningRunRepository,
)
from compliance_operations.evidence import RISK_LABELS

STAT_DEFINITIONS = {
    "scope": "默认取项目最近一次筛查运行（按创建时间倒序）；可用 runId 指定单次运行",
    "ruleHit": "参与融合结论的规则 Finding 数（按 ruleFindingIds 去重）",
    "falsePositiveRate": "误报数 / 已复核数；已复核 = 确认疑点 + 误报",
    "consistencyRate": "ALIGNED / 融合结论总数；反映模型与规则结论的一致程度",
    "citationAcceptanceRate": "引用校验 ACCEPTED / 融合结论总数",
    "highFrequencyEntity": "按 objectType + objectKey 聚合的疑点数量，取前 N",
    "ruleFeedback": "误报按 ruleFindingIds 回流到规则维度；分母为该规则命中数",
}


def _inc(bucket: dict[str, int], key: str | None, amount: int = 1) -> None:
    text = key or "未标注"
    bucket[text] = bucket.get(text, 0) + amount


def project_stats(
    session: Session,
    *,
    tenant_id: str,
    project_id: str,
    run_id: str | None = None,
    top_n: int = 10,
) -> dict[str, Any]:
    run_repo = ScreeningRunRepository(session, tenant_id)
    runs = run_repo.list_for_project(project_id, limit=100, offset=0)
    selected_run = None
    if run_id:
        selected_run = run_repo.get(run_id)
        if selected_run is None or selected_run.project_id != project_id:
            selected_run = None
            runs = []
        else:
            runs = [selected_run]
    elif runs:
        selected_run = runs[0]
        runs = runs[:1]
    else:
        runs = []

    fused = FusedFindingRepository(session, tenant_id).list_for_project(
        project_id,
        run_id=selected_run.id if selected_run else None,
        limit=2000,
        offset=0,
    )
    # 规则命中以“参与融合结论的 ruleFindingIds”为准：
    # 筛查运行与规则任务可能不是同一个 job，直接按 jobId 过滤会漏计。
    findings = FindingRepository(session, tenant_id).list(
        project_id=project_id,
        limit=2000,
        offset=0,
    )
    finding_map = {row.id: row for row in findings}
    scope_rule_ids = {
        str(finding_id)
        for item in fused
        for finding_id in (item.rule_finding_ids or [])
    }
    findings = [
        finding_map[finding_id]
        for finding_id in scope_rule_ids
        if finding_id in finding_map
    ]

    by_stage: dict[str, int] = {}
    by_type: dict[str, int] = {}
    by_risk: dict[str, int] = {}
    by_fused_status: dict[str, int] = {}
    citation_counts: dict[str, int] = {}
    citation_codes: dict[str, int] = {}
    review = {"confirmed": 0, "falsePositive": 0, "pending": 0, "notRequired": 0}
    high_frequency: dict[tuple[str, str], dict[str, Any]] = {}
    rule_fp: dict[tuple[str, str], int] = {}
    rule_confirmed: dict[tuple[str, str], int] = {}

    for item in fused:
        _inc(by_stage, item.stage)
        _inc(by_type, item.finding_type)
        _inc(by_risk, item.risk_level)
        _inc(by_fused_status, item.status)
        _inc(citation_counts, item.citation_status)
        for code, count in (item.citation_summary or {}).get("byCode", {}).items():
            citation_codes[str(code)] = citation_codes.get(str(code), 0) + int(count)

        decision = item.review_decision or "PENDING"
        if decision == ReviewDecision.CONFIRMED.value:
            review["confirmed"] += 1
        elif decision == ReviewDecision.FALSE_POSITIVE.value:
            review["falsePositive"] += 1
        elif decision == ReviewDecision.NOT_REQUIRED.value:
            review["notRequired"] += 1
        else:
            review["pending"] += 1

        key = (item.object_type, item.object_key)
        entity = high_frequency.setdefault(
            key,
            {
                "objectType": item.object_type,
                "objectKey": item.object_key,
                "count": 0,
                "riskLevels": {},
                "findingTypes": set(),
                "confirmed": 0,
                "falsePositive": 0,
                "lastSeenAt": None,
            },
        )
        entity["count"] += 1
        entity["riskLevels"][item.risk_level] = (
            entity["riskLevels"].get(item.risk_level, 0) + 1
        )
        entity["findingTypes"].add(item.finding_type)
        if decision == ReviewDecision.CONFIRMED.value:
            entity["confirmed"] += 1
        elif decision == ReviewDecision.FALSE_POSITIVE.value:
            entity["falsePositive"] += 1
        if entity["lastSeenAt"] is None or item.created_at > entity["lastSeenAt"]:
            entity["lastSeenAt"] = item.created_at

        if decision in {
            ReviewDecision.CONFIRMED.value,
            ReviewDecision.FALSE_POSITIVE.value,
        }:
            for finding_id in item.rule_finding_ids or []:
                finding = finding_map.get(str(finding_id))
                if finding is None:
                    continue
                rule_key = (finding.rule_id, finding.rule_version)
                if decision == ReviewDecision.FALSE_POSITIVE.value:
                    rule_fp[rule_key] = rule_fp.get(rule_key, 0) + 1
                else:
                    rule_confirmed[rule_key] = rule_confirmed.get(rule_key, 0) + 1

    rule_hits: dict[tuple[str, str], dict[str, Any]] = {}
    for finding in findings:
        key = (finding.rule_id, finding.rule_version)
        row = rule_hits.setdefault(
            key,
            {
                "ruleId": finding.rule_id,
                "ruleVersion": finding.rule_version,
                "ruleName": (finding.rule_snapshot or {}).get("name"),
                "hits": 0,
                "confirmed": 0,
                "falsePositives": 0,
                "falsePositiveRate": 0.0,
            },
        )
        row["hits"] += 1

    for key, row in rule_hits.items():
        row["confirmed"] = rule_confirmed.get(key, 0)
        row["falsePositives"] = rule_fp.get(key, 0)
        reviewed = row["confirmed"] + row["falsePositives"]
        row["falsePositiveRate"] = (
            round(row["falsePositives"] / reviewed, 4) if reviewed else 0.0
        )

    total = len(fused)
    reviewed = review["confirmed"] + review["falsePositive"]
    aligned = by_fused_status.get("ALIGNED", 0)
    citation_accepted = citation_counts.get("ACCEPTED", 0)

    high_frequency_rows = []
    for entity in sorted(
        high_frequency.values(),
        key=lambda item: (-item["count"], item["objectKey"]),
    )[: max(1, top_n)]:
        high_frequency_rows.append(
            {
                **entity,
                "findingTypes": sorted(entity["findingTypes"]),
                "lastSeenAt": entity["lastSeenAt"].isoformat()
                if entity.get("lastSeenAt")
                else None,
            }
        )

    run_rows = [
        {
            "runId": run.id,
            "status": run.status,
            "provider": run.provider,
            "providerName": run.provider_name,
            "isModel": run.is_model,
            "engines": run.engines,
            "fusionSummary": run.fusion_summary,
            "stats": run.stats,
            "finishedAt": run.finished_at.isoformat() if run.finished_at else None,
        }
        for run in runs
    ]

    return {
        "projectId": project_id,
        "runId": selected_run.id if selected_run else None,
        "runStatus": selected_run.status if selected_run else None,
        "screeningDate": (
            (selected_run.finished_at or selected_run.created_at).isoformat()
            if selected_run
            else None
        ),
        "definitions": STAT_DEFINITIONS,
        "totals": {
            "findings": total,
            "reviewed": reviewed,
            "confirmed": review["confirmed"],
            "falsePositives": review["falsePositive"],
            "pendingReview": review["pending"],
            "notRequired": review["notRequired"],
            "falsePositiveRate": round(review["falsePositive"] / reviewed, 4)
            if reviewed
            else 0.0,
            "reviewRate": round(reviewed / total, 4) if total else 0.0,
            "incomplete": sum(1 for item in fused if item.incomplete),
            "requiresReview": sum(1 for item in fused if item.requires_review),
            "ruleHits": len(findings),
        },
        "ruleHits": {
            "total": len(findings),
            "byRule": sorted(
                rule_hits.values(),
                key=lambda item: (-item["hits"], item["ruleId"]),
            ),
        },
        "ruleFeedback": sorted(
            rule_hits.values(),
            key=lambda item: (-item["falsePositives"], -item["hits"], item["ruleId"]),
        ),
        "distribution": {
            "byStage": dict(sorted(by_stage.items())),
            "byType": dict(sorted(by_type.items())),
            "byRisk": dict(sorted(by_risk.items())),
            "byRiskLabel": {
                RISK_LABELS.get(key, key): value
                for key, value in dict(sorted(by_risk.items())).items()
            },
            "byFusedStatus": dict(sorted(by_fused_status.items())),
        },
        "highFrequencyEntities": high_frequency_rows,
        "engineConsistency": {
            "aligned": aligned,
            "conflict": by_fused_status.get("CONFLICT", 0),
            "ruleOnly": by_fused_status.get("RULE_ONLY", 0),
            "modelOnly": by_fused_status.get("MODEL_ONLY", 0),
            "total": total,
            "consistencyRate": round(aligned / total, 4) if total else 0.0,
            "runs": run_rows,
        },
        "citation": {
            "total": total,
            "byStatus": dict(sorted(citation_counts.items())),
            "byCode": dict(sorted(citation_codes.items())),
            "acceptanceRate": round(citation_accepted / total, 4) if total else 0.0,
        },
        "reviewRecords": {
            "reviewed": reviewed,
            "confirmed": review["confirmed"],
            "falsePositives": review["falsePositive"],
            "pending": review["pending"],
            "notRequired": review["notRequired"],
        },
    }


__all__ = ["STAT_DEFINITIONS", "project_stats"]
