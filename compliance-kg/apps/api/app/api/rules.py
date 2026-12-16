"""规则 DSL 管理接口：创建版本、校验、列表/详情、启用/禁用。

设计约束：
- 规则内容一旦落库不可修改，修改必须新建版本（`POST /v1/rules/versions`）；
- 启用/禁用只切换 status，不改内容，也不影响已生成 Finding 引用的历史版本；
- 校验接口同时输出 Schema/白名单/静态检查、样例试跑与冲突预检结果。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.deps import (
    TenantContext,
    get_graph,
    get_session,
    get_settings_dep,
    require_permission,
    require_tenant,
)
from app.errors import ApiError
from app.schemas import (
    RuleDefinitionOut,
    RuleDefinitionSummaryOut,
    RuleStatusUpdate,
    RuleValidateOut,
    RuleValidateRequest,
    RuleVersionOut,
)
from compliance_core.config import REPO_ROOT, Settings
from compliance_core.graph import GraphStore
from compliance_core.models import RuleDefinition, RuleVersion
from compliance_core.repositories import (
    AuditLogRepository,
    RuleDefinitionRepository,
    RuleVersionRepository,
)
from compliance_rules.dsl import RuleDSL, ensure_utc
from compliance_rules.fields import load_field_registry
from compliance_rules.validation import validate_rule_data

router = APIRouter(prefix="/v1/rules", tags=["rules"])


def _version_out(version: RuleVersion) -> RuleVersionOut:
    return RuleVersionOut.model_validate(version)


def _definition_out(
    definition: RuleDefinition, versions: list[RuleVersion] | None = None
) -> RuleDefinitionOut:
    data = RuleDefinitionOut.model_validate(definition)
    if versions is not None:
        data.versions = [_version_out(item) for item in versions]
    return data


def _semver_tuple(version: str) -> tuple[int, int, int]:
    parts = version.split(".")
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        return tuple(int(part) for part in parts)  # type: ignore[return-value]
    return (0, 0, 0)


def _refresh_definition(
    definition: RuleDefinition, versions_repo: RuleVersionRepository
) -> list[RuleVersion]:
    versions = versions_repo.list_for_definition(definition.id)
    if versions:
        latest = max(versions, key=lambda item: (_semver_tuple(item.version), item.created_at))
        definition.latest_version = latest.version
        definition.status = latest.status
    return versions


def _load_bundled_sample_facts() -> list[dict[str, Any]]:
    path = REPO_ROOT / "samples" / "project-facts.sample.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    facts = data.get("facts") if isinstance(data, dict) else None
    return facts if isinstance(facts, list) else []


def _validate(
    data: dict[str, Any],
    *,
    tenant_id: str,
    session: Session,
    graph: GraphStore,
    settings: Settings,
    sample_facts: list[dict[str, Any]] | None,
) -> Any:
    versions_repo = RuleVersionRepository(session, tenant_id)
    registry = load_field_registry(str(settings.domain_pack_root))
    facts = sample_facts if sample_facts else _load_bundled_sample_facts()
    result = validate_rule_data(
        data,
        registry=registry,
        sample_facts=facts,
        existing_rules=versions_repo.list(limit=1000),
        graph=graph,
        tenant_id=tenant_id,
    )
    if sample_facts:
        result.dry_run.setdefault("source", "请求提供的 sampleFacts")
    else:
        result.dry_run.setdefault("source", "samples/project-facts.sample.json（内置样例）")
    return result


@router.post(
    "/versions",
    status_code=status.HTTP_201_CREATED,
    response_model=RuleDefinitionOut,
    summary="创建规则版本（内容不可变；同 ruleId+version 重复返回 409）",
)
def create_rule_version(
    payload: dict[str, Any],
    ctx: TenantContext = Depends(require_permission("rule.manage")),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
    settings: Settings = Depends(get_settings_dep),
) -> RuleDefinitionOut:
    result = _validate(
        payload,
        tenant_id=ctx.tenant_id,
        session=session,
        graph=graph,
        settings=settings,
        sample_facts=None,
    )
    if not result.valid or result.normalized is None:
        raise ApiError(
            422,
            "RULE_INVALID",
            "规则校验未通过，未写入数据库",
            details={
                "errors": [item.to_dict() for item in result.errors],
                "warnings": [item.to_dict() for item in result.warnings],
                "conflicts": result.conflicts,
            },
        )

    try:
        rule = RuleDSL.model_validate(result.normalized)
    except Exception as exc:  # pragma: no cover - Schema 已校验，此处仅为兜底
        raise ApiError(422, "RULE_INVALID", f"规则 DSL 解析失败: {exc}") from exc

    versions_repo = RuleVersionRepository(session, ctx.tenant_id)
    if versions_repo.get_by_rule_version(rule.rule_id, rule.version) is not None:
        raise ApiError(
            409,
            "RULE_VERSION_EXISTS",
            f"规则版本已存在：{rule.rule_id}@{rule.version}；修改规则请创建新版本",
        )

    definitions_repo = RuleDefinitionRepository(session, ctx.tenant_id)
    definition = definitions_repo.get_by_rule_id(rule.rule_id)
    if definition is None:
        definition = definitions_repo.create(
            rule_id=rule.rule_id,
            name=rule.name,
            domain_pack=rule.domain_pack,
            status=rule.status,
            latest_version=rule.version,
            created_by=ctx.actor_id,
        )

    version_row = versions_repo.create(
        definition_id=definition.id,
        rule_id=rule.rule_id,
        version=rule.version,
        name=rule.name,
        domain_pack=rule.domain_pack,
        applicable_condition=rule.applicable_condition.model_dump(
            by_alias=True, mode="json", exclude_none=True
        ),
        judgement_logic=rule.judgement_logic.model_dump(by_alias=True, mode="json"),
        conclusion=rule.conclusion.model_dump(by_alias=True, mode="json"),
        legal_basis=rule.legal_basis.model_dump(by_alias=True, mode="json"),
        priority=rule.priority,
        effective_from=ensure_utc(rule.effective_from),
        effective_to=ensure_utc(rule.effective_to),
        status=rule.status,
        checksum=rule.checksum(),
        validation=result.to_dict(),
        created_by=ctx.actor_id,
    )
    versions = _refresh_definition(definition, versions_repo)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="rule.version.created",
        object_type="RuleVersion",
        object_id=version_row.id,
        actor_id=ctx.actor_id,
        detail={
            "ruleId": rule.rule_id,
            "version": rule.version,
            "priority": rule.priority,
            "status": rule.status,
            "checksum": version_row.checksum,
            "conflicts": len(result.conflicts),
        },
    )
    return _definition_out(definition, versions)


@router.post(
    "/{rule_id}/validate",
    response_model=RuleValidateOut,
    summary="校验规则并做样例试跑与冲突预检（不落库）",
)
def validate_rule(
    rule_id: str,
    payload: RuleValidateRequest,
    ctx: TenantContext = Depends(require_permission("rule.manage")),
    session: Session = Depends(get_session),
    graph: GraphStore = Depends(get_graph),
    settings: Settings = Depends(get_settings_dep),
) -> RuleValidateOut:
    existing_repo = RuleVersionRepository(session, ctx.tenant_id)
    data: dict[str, Any] | None = payload.rule
    if data is None:
        if payload.version_id:
            row = existing_repo.get(payload.version_id)
            if row is None or row.rule_id != rule_id:
                raise ApiError(404, "RULE_VERSION_NOT_FOUND", "规则版本不存在")
        else:
            row = existing_repo.latest_active_for_rule(rule_id)
            if row is None:
                rows = existing_repo.list(limit=1000)
                candidates = [item for item in rows if item.rule_id == rule_id]
                row = candidates[-1] if candidates else None
            if row is None:
                raise ApiError(404, "RULE_NOT_FOUND", "规则不存在")
        data = row.dsl_dict()
    else:
        body_rule_id = data.get("ruleId")
        if body_rule_id and body_rule_id != rule_id:
            raise ApiError(422, "RULE_ID_MISMATCH", f"请求体 ruleId={body_rule_id} 与路径 {rule_id} 不一致")

    result = _validate(
        data,
        tenant_id=ctx.tenant_id,
        session=session,
        graph=graph,
        settings=settings,
        sample_facts=payload.sample_facts,
    )
    return RuleValidateOut(
        valid=result.valid,
        rule_id=data.get("ruleId"),
        version=data.get("version"),
        errors=[item.to_dict() for item in result.errors],
        warnings=[item.to_dict() for item in result.warnings],
        conflicts=result.conflicts,
        dry_run=result.dry_run,
        normalized=result.normalized,
    )


@router.get("", response_model=list[RuleDefinitionSummaryOut], summary="规则列表（租户隔离）")
def list_rules(
    domain_pack: str | None = Query(default=None, alias="domainPack"),
    rule_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> list[RuleDefinitionSummaryOut]:
    definitions = RuleDefinitionRepository(session, ctx.tenant_id).list(
        domain_pack=domain_pack, status=rule_status, limit=limit, offset=offset
    )
    versions_repo = RuleVersionRepository(session, ctx.tenant_id)
    result: list[RuleDefinitionSummaryOut] = []
    for definition in definitions:
        versions = versions_repo.list_for_definition(definition.id)
        latest = (
            max(versions, key=lambda item: (_semver_tuple(item.version), item.created_at))
            if versions
            else None
        )
        item = RuleDefinitionSummaryOut.model_validate(definition)
        item.version_count = len(versions)
        if latest is not None:
            item.finding_type = latest.conclusion.get("findingType")
            # 展示最新版本的优先级与状态
            item.priority = latest.priority
        result.append(item)
    return result


@router.get(
    "/{rule_id}",
    response_model=RuleDefinitionOut,
    summary="规则详情与全部版本（跨租户返回 404）",
)
def get_rule(
    rule_id: str,
    ctx: TenantContext = Depends(require_tenant),
    session: Session = Depends(get_session),
) -> RuleDefinitionOut:
    definition = RuleDefinitionRepository(session, ctx.tenant_id).get_by_rule_id(rule_id)
    if definition is None:
        raise ApiError(404, "RULE_NOT_FOUND", "规则不存在")
    versions = RuleVersionRepository(session, ctx.tenant_id).list_for_definition(definition.id)
    return _definition_out(definition, versions)


@router.post(
    "/{rule_id}/versions/{version}/status",
    response_model=RuleDefinitionOut,
    summary="启用/禁用规则版本（只切换状态，不修改规则内容）",
)
def update_rule_status(
    rule_id: str,
    version: str,
    payload: RuleStatusUpdate,
    ctx: TenantContext = Depends(require_permission("rule.manage")),
    session: Session = Depends(get_session),
) -> RuleDefinitionOut:
    versions_repo = RuleVersionRepository(session, ctx.tenant_id)
    row = versions_repo.get_by_rule_version(rule_id, version)
    if row is None:
        raise ApiError(404, "RULE_VERSION_NOT_FOUND", "规则版本不存在")
    previous = row.status
    versions_repo.set_status(row, payload.status)
    definition = RuleDefinitionRepository(session, ctx.tenant_id).get(row.definition_id)
    if definition is None:  # pragma: no cover - 外键保证存在
        raise ApiError(404, "RULE_NOT_FOUND", "规则不存在")
    versions = _refresh_definition(definition, versions_repo)
    AuditLogRepository(session, ctx.tenant_id).record(
        action="rule.status.changed",
        object_type="RuleVersion",
        object_id=row.id,
        actor_id=ctx.actor_id,
        detail={"ruleId": rule_id, "version": version, "from": previous, "to": payload.status},
    )
    return _definition_out(definition, versions)
