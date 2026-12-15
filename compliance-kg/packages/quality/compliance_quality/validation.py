"""质量闸门：一致性 / 完整性 / 格式三类校验（设计文档 Task 3 Step 4）。

输入是「候选集」：实体候选 + 三元组候选 + 可定位的条款索引。
输出是带错误码、候选索引、字段、定位与修复建议的 ValidationReport。

设计约束：
- 任何 ERROR 都让整批 BLOCKED：不融合、不写图；
- WARNING（例如关系基数冲突）只记录，不阻断；
- 校验只读候选集与本体，不读写数据库，便于单测与预检。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field as dc_field
from datetime import datetime
from typing import Any

from compliance_quality.ontology import OntologyDefinition

CATEGORY_CONSISTENCY = "CONSISTENCY"
CATEGORY_COMPLETENESS = "COMPLETENESS"
CATEGORY_FORMAT = "FORMAT"
SEVERITY_ERROR = "ERROR"
SEVERITY_WARNING = "WARNING"


@dataclass(frozen=True)
class ValidationIssue:
    category: str
    code: str
    message: str
    suggestion: str
    severity: str = SEVERITY_ERROR
    candidate_index: int | None = None
    candidate_kind: str | None = None
    entity_type: str | None = None
    entity_key: str | None = None
    predicate: str | None = None
    field: str | None = None
    locator: dict[str, Any] = dc_field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "errorCode": self.code,
            "severity": self.severity,
            "message": self.message,
            "suggestion": self.suggestion,
            "candidateIndex": self.candidate_index,
            "candidateKind": self.candidate_kind,
            "entityType": self.entity_type,
            "entityKey": self.entity_key,
            "predicate": self.predicate,
            "field": self.field,
            "locator": self.locator,
        }


@dataclass
class CandidateEntity:
    index: int
    candidate_id: str
    entity_type: str
    entity_key: str
    label: str
    properties: dict[str, Any]
    clause_id: str | None = None
    clause_no: str | None = None
    page: int | None = None
    bbox: list[float] | None = None
    raw: dict[str, Any] = dc_field(default_factory=dict)


@dataclass
class CandidateTriple:
    index: int
    candidate_id: str
    subject_type: str
    subject_key: str
    predicate: str
    object_type: str
    object_key: str
    clause_id: str | None = None
    clause_no: str | None = None
    page: int | None = None
    bbox: list[float] | None = None
    confidence: float = 1.0
    evidence: list[dict[str, Any]] = dc_field(default_factory=list)
    extractor: str = "rule:v1"
    raw: dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class ClauseIndex:
    ids: frozenset[str] = frozenset()
    nos: frozenset[str] = frozenset()
    pages: dict[str, int] = dc_field(default_factory=dict)

    def resolve(self, clause_id: str | None, clause_no: str | None) -> bool:
        if clause_id and clause_id in self.ids:
            return True
        if clause_no and clause_no in self.nos:
            return True
        return False


@dataclass
class ValidationResult:
    status: str
    issues: list[ValidationIssue]
    error_count: int
    warning_count: int
    summary: dict[str, Any]

    @property
    def blocked(self) -> bool:
        return self.status == "BLOCKED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "errorCount": self.error_count,
            "warningCount": self.warning_count,
            "issueCount": len(self.issues),
            "summary": self.summary,
            "issues": [item.to_dict() for item in self.issues],
        }


def build_clause_index(
    payload: dict[str, Any], extra_clauses: list[dict[str, Any]] | None = None
) -> ClauseIndex:
    """合并 payload.clauses 与数据库上下文中的真实条款。"""
    ids: set[str] = set()
    nos: set[str] = set()
    pages: dict[str, int] = {}
    items: list[Any] = list(payload.get("clauses") or [])
    items.extend(extra_clauses or [])
    for item in items:
        if isinstance(item, str):
            nos.add(item)
            continue
        if not isinstance(item, dict):
            continue
        clause_id = item.get("clauseId") or item.get("id")
        clause_no = item.get("clauseNo") or item.get("clause_no")
        if clause_id:
            ids.add(str(clause_id))
        if clause_no:
            nos.add(str(clause_no))
            page = item.get("page")
            if isinstance(page, int):
                pages[str(clause_no)] = page
    return ClauseIndex(ids=frozenset(ids), nos=frozenset(nos), pages=pages)


def _entity_key(raw: dict[str, Any], entity_type: str, ontology: OntologyDefinition) -> str:
    key = raw.get("entityKey") or raw.get("businessKey")
    if key:
        return str(key)
    properties = raw.get("properties") or {}
    type_def = ontology.entity_type(entity_type)
    if type_def and type_def.business_key and properties.get(type_def.business_key) not in (None, ""):
        return str(properties[type_def.business_key])
    return str(raw.get("id") or raw.get("label") or entity_type)


def _label_of(raw: dict[str, Any], entity_type: str, entity_key: str) -> str:
    label = raw.get("label") or raw.get("name")
    if label:
        return str(label)
    properties = raw.get("properties") or {}
    for name in ("name", "subjectName", "projectName", "title"):
        if properties.get(name):
            return str(properties[name])
    return entity_key or entity_type


def parse_candidates(
    payload: dict[str, Any], ontology: OntologyDefinition
) -> tuple[list[CandidateEntity], list[CandidateTriple]]:
    entities: list[CandidateEntity] = []
    for index, raw in enumerate(payload.get("entities") or []):
        if not isinstance(raw, dict):
            continue
        entity_type = str(raw.get("entityType") or raw.get("type") or "")
        entity_key = _entity_key(raw, entity_type, ontology)
        properties = raw.get("properties")
        entities.append(
            CandidateEntity(
                index=index,
                candidate_id=str(raw.get("id") or f"E{index + 1}"),
                entity_type=entity_type,
                entity_key=entity_key,
                label=_label_of(raw, entity_type, entity_key),
                properties=dict(properties) if isinstance(properties, dict) else {},
                clause_id=raw.get("clauseId"),
                clause_no=raw.get("clauseNo"),
                page=raw.get("page"),
                bbox=raw.get("bbox"),
                raw=raw,
            )
        )

    triples: list[CandidateTriple] = []
    for index, raw in enumerate(payload.get("triples") or []):
        if not isinstance(raw, dict):
            continue
        subject = raw.get("subject") if isinstance(raw.get("subject"), dict) else {}
        obj = raw.get("object") if isinstance(raw.get("object"), dict) else {}
        subject_type = str(
            subject.get("type") or subject.get("entityType") or raw.get("subjectType") or ""
        )
        subject_key = str(
            subject.get("key")
            or subject.get("entityKey")
            or subject.get("value")
            or raw.get("subjectKey")
            or raw.get("subjectValue")
            or ""
        )
        object_type = str(
            obj.get("type") or obj.get("entityType") or raw.get("objectType") or ""
        )
        object_key = str(
            obj.get("key")
            or obj.get("entityKey")
            or obj.get("value")
            or raw.get("objectKey")
            or raw.get("objectValue")
            or ""
        )
        triples.append(
            CandidateTriple(
                index=index,
                candidate_id=str(raw.get("id") or f"T{index + 1}"),
                subject_type=subject_type,
                subject_key=subject_key,
                predicate=str(raw.get("predicate") or ""),
                object_type=object_type,
                object_key=object_key,
                clause_id=raw.get("clauseId"),
                clause_no=raw.get("clauseNo"),
                page=raw.get("page"),
                bbox=raw.get("bbox"),
                confidence=float(raw.get("confidence", 1.0)),
                evidence=list(raw.get("evidence") or []),
                extractor=str(raw.get("extractor") or "rule:v1"),
                raw=raw,
            )
        )
    return entities, triples


def _locator(
    *,
    payload: dict[str, Any],
    candidate_index: int | None,
    candidate_kind: str | None,
    entity: CandidateEntity | None = None,
    triple: CandidateTriple | None = None,
) -> dict[str, Any]:
    source = entity or triple
    return {
        "documentId": payload.get("documentId"),
        "versionId": payload.get("versionId"),
        "candidateIndex": candidate_index,
        "candidateKind": candidate_kind,
        "clauseId": source.clause_id if source else None,
        "clauseNo": source.clause_no if source else None,
        "page": source.page if source else None,
        "bbox": source.bbox if source else None,
    }


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value in ([], {})


def _parse_date(value: Any) -> bool:
    if isinstance(value, datetime):
        return True
    text = str(value).strip()
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _parse_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().replace(",", "")
        try:
            number = float(text)
        except ValueError:
            return None
    if not math.isfinite(number):
        return None
    return number


def _check_property_format(
    *,
    entity: CandidateEntity,
    ontology: OntologyDefinition,
    payload: dict[str, Any],
    issues: list[ValidationIssue],
) -> None:
    type_def = ontology.entity_type(entity.entity_type)
    if type_def is None:
        return
    for name, prop in type_def.properties.items():
        value = entity.properties.get(name)
        if _is_missing(value):
            continue
        locator = _locator(
            payload=payload,
            candidate_index=entity.index,
            candidate_kind="ENTITY",
            entity=entity,
        )
        base = dict(
            category=CATEGORY_FORMAT,
            candidate_index=entity.index,
            candidate_kind="ENTITY",
            entity_type=entity.entity_type,
            entity_key=entity.entity_key,
            field=name,
            locator=locator,
        )
        data_type = prop.data_type
        if data_type == "DATE" and not _parse_date(value):
            issues.append(
                ValidationIssue(
                    code="INVALID_DATE",
                    message=f"实体 {entity.entity_key} 的属性 {name} 不是合法日期: {value!r}",
                    suggestion="使用 YYYY-MM-DD 格式，并确认日期真实存在（如 2 月 30 日非法）",
                    **base,
                )
            )
            continue
        if data_type in {"DECIMAL", "NUMBER", "AMOUNT", "INTEGER"}:
            number = _parse_number(value)
            if number is None:
                issues.append(
                    ValidationIssue(
                        code="INVALID_AMOUNT" if data_type == "AMOUNT" else "INVALID_DATATYPE",
                        message=f"实体 {entity.entity_key} 的属性 {name} 不是合法数值: {value!r}",
                        suggestion="填写数字（金额单位为元），不要带货币符号或中文单位",
                        **base,
                    )
                )
                continue
            if data_type == "INTEGER" and not float(number).is_integer():
                issues.append(
                    ValidationIssue(
                        code="INVALID_DATATYPE",
                        message=f"实体 {entity.entity_key} 的属性 {name} 必须是整数: {value!r}",
                        suggestion="改为整数",
                        **base,
                    )
                )
                continue
            if prop.min_value is not None and number < float(prop.min_value):
                issues.append(
                    ValidationIssue(
                        code="INVALID_AMOUNT" if data_type == "AMOUNT" else "INVALID_DATATYPE",
                        message=(
                            f"实体 {entity.entity_key} 的属性 {name}={number} "
                            f"小于下限 {prop.min_value}"
                        ),
                        suggestion=f"按业务规则调整为不小于 {prop.min_value} 的数值",
                        **base,
                    )
                )
            if prop.max_value is not None and number > float(prop.max_value):
                issues.append(
                    ValidationIssue(
                        code="INVALID_AMOUNT" if data_type == "AMOUNT" else "INVALID_DATATYPE",
                        message=(
                            f"实体 {entity.entity_key} 的属性 {name}={number} "
                            f"超过上限 {prop.max_value}"
                        ),
                        suggestion=f"按业务规则调整为不大于 {prop.max_value} 的数值",
                        **base,
                    )
                )
            continue
        if data_type == "ENUM" and str(value) not in prop.enum_values:
            issues.append(
                ValidationIssue(
                    code="INVALID_ENUM",
                    message=f"实体 {entity.entity_key} 的属性 {name}={value!r} 不在枚举内",
                    suggestion=f"可选值: {', '.join(prop.enum_values)}",
                    **base,
                )
            )
            continue
        if data_type in {"CODE", "STRING"} and prop.pattern:
            import re

            if re.fullmatch(prop.pattern, str(value)) is None:
                issues.append(
                    ValidationIssue(
                        code="INVALID_CODE" if data_type == "CODE" else "INVALID_DATATYPE",
                        message=(
                            f"实体 {entity.entity_key} 的属性 {name}={value!r} "
                            "不满足格式要求"
                        ),
                        suggestion=f"格式应匹配 {prop.pattern}",
                        **base,
                    )
                )


def validate_candidates(
    *,
    payload: dict[str, Any],
    entities: list[CandidateEntity],
    triples: list[CandidateTriple],
    ontology: OntologyDefinition,
    clause_index: ClauseIndex,
) -> ValidationResult:
    issues: list[ValidationIssue] = []
    seen_ids: dict[str, int] = {}
    seen_entity_keys: dict[tuple[str, str], int] = {}

    def add(
        category: str,
        code: str,
        message: str,
        suggestion: str,
        *,
        severity: str = SEVERITY_ERROR,
        candidate_index: int | None = None,
        candidate_kind: str | None = None,
        entity_type: str | None = None,
        entity_key: str | None = None,
        predicate: str | None = None,
        field_name: str | None = None,
        locator: dict[str, Any] | None = None,
    ) -> None:
        issues.append(
            ValidationIssue(
                category=category,
                code=code,
                message=message,
                suggestion=suggestion,
                severity=severity,
                candidate_index=candidate_index,
                candidate_kind=candidate_kind,
                entity_type=entity_type,
                entity_key=entity_key,
                predicate=predicate,
                field=field_name,
                locator=locator or {},
            )
        )

    # ---- 实体：一致性 ----
    for entity in entities:
        locator = _locator(
            payload=payload,
            candidate_index=entity.index,
            candidate_kind="ENTITY",
            entity=entity,
        )
        if entity.candidate_id in seen_ids:
            add(
                CATEGORY_CONSISTENCY,
                "DUPLICATE_ID",
                f"候选 ID 重复: {entity.candidate_id}（首次出现在索引 {seen_ids[entity.candidate_id]}）",
                "为每个候选分配唯一 ID；若为同一实体请交由融合归并",
                candidate_index=entity.index,
                candidate_kind="ENTITY",
                entity_type=entity.entity_type,
                entity_key=entity.entity_key,
                locator=locator,
            )
        seen_ids.setdefault(entity.candidate_id, entity.index)

        entity_key_pair = (entity.entity_type, entity.entity_key)
        if entity_key_pair in seen_entity_keys:
            add(
                CATEGORY_CONSISTENCY,
                "DUPLICATE_ID",
                (
                    f"实体标识重复: {entity.entity_type}/{entity.entity_key}"
                    f"（首次出现在索引 {seen_entity_keys[entity_key_pair]}）"
                ),
                "同一业务对象只保留一个实体候选，或改用不同业务键",
                candidate_index=entity.index,
                candidate_kind="ENTITY",
                entity_type=entity.entity_type,
                entity_key=entity.entity_key,
                locator=locator,
            )
        seen_entity_keys.setdefault(entity_key_pair, entity.index)

        type_def = ontology.entity_type(entity.entity_type)
        if type_def is None:
            add(
                CATEGORY_CONSISTENCY,
                "UNKNOWN_ENTITY_TYPE",
                f"实体类型未在本体中声明: {entity.entity_type!r}",
                "检查抽取类型映射，或在领域包本体中登记该实体类型",
                candidate_index=entity.index,
                candidate_kind="ENTITY",
                entity_type=entity.entity_type,
                entity_key=entity.entity_key,
                locator=locator,
            )
            continue

        if not clause_index.resolve(entity.clause_id, entity.clause_no):
            add(
                CATEGORY_CONSISTENCY,
                "DANGLING_CLAUSE_REF",
                (
                    "实体引用的条款不存在: "
                    f"clauseId={entity.clause_id!r}, clauseNo={entity.clause_no!r}"
                ),
                "改为候选集中真实存在的条款编号，或先完成该文档的条款切分",
                candidate_index=entity.index,
                candidate_kind="ENTITY",
                entity_type=entity.entity_type,
                entity_key=entity.entity_key,
                locator=locator,
            )

        # ---- 实体：完整性 ----
        properties = dict(entity.properties)
        business_key = type_def.business_key
        if business_key and not properties.get(business_key) and entity.entity_key:
            properties[business_key] = entity.entity_key
        for name, prop in type_def.properties.items():
            if prop.required and _is_missing(properties.get(name)):
                add(
                    CATEGORY_COMPLETENESS,
                    "MISSING_REQUIRED_PROPERTY",
                    f"实体 {entity.entity_type}/{entity.entity_key} 缺少必填属性 {name}",
                    f"补充 {name}（{prop.data_type}）后重新提交批次",
                    candidate_index=entity.index,
                    candidate_kind="ENTITY",
                    entity_type=entity.entity_type,
                    entity_key=entity.entity_key,
                    field_name=name,
                    locator=locator,
                )
        if not entity.entity_key:
            add(
                CATEGORY_COMPLETENESS,
                "MISSING_BUSINESS_KEY",
                f"实体 {entity.entity_type} 缺少业务键",
                "补充业务键（如 bidNo / unifiedSocialCreditCode）或用稳定 ID 代替",
                candidate_index=entity.index,
                candidate_kind="ENTITY",
                entity_type=entity.entity_type,
                entity_key=entity.entity_key,
                field_name=type_def.business_key,
                locator=locator,
            )
        if type_def.business_key_pattern:
            business_value = properties.get(type_def.business_key) or entity.entity_key
            import re

            if business_value and re.fullmatch(
                type_def.business_key_pattern, str(business_value)
            ) is None:
                add(
                    CATEGORY_FORMAT,
                    "INVALID_CODE",
                    (
                        f"实体 {entity.entity_type} 的业务键 {business_value!r} "
                        "不满足编号格式"
                    ),
                    f"格式应匹配 {type_def.business_key_pattern}",
                    candidate_index=entity.index,
                    candidate_kind="ENTITY",
                    entity_type=entity.entity_type,
                    entity_key=entity.entity_key,
                    field_name=type_def.business_key,
                    locator=locator,
                )

        # 格式校验使用补齐业务键后的属性副本
        entity.properties = properties
        _check_property_format(entity=entity, ontology=ontology, payload=payload, issues=issues)

    # ---- 三元组：一致性 / 完整性 ----
    entity_index = {(item.entity_type, item.entity_key) for item in entities}
    cardinality_buckets: dict[tuple[str, str, str], set[str]] = {}

    for triple in triples:
        locator = _locator(
            payload=payload,
            candidate_index=triple.index,
            candidate_kind="TRIPLE",
            triple=triple,
        )
        relation = ontology.relation_type(triple.predicate)
        if relation is None:
            add(
                CATEGORY_CONSISTENCY,
                "UNKNOWN_RELATION_TYPE",
                f"关系类型未在本体中声明: {triple.predicate!r}",
                "检查谓词映射，或在领域包本体中登记该关系类型",
                candidate_index=triple.index,
                candidate_kind="TRIPLE",
                predicate=triple.predicate,
                locator=locator,
            )
        if not clause_index.resolve(triple.clause_id, triple.clause_no):
            add(
                CATEGORY_CONSISTENCY,
                "DANGLING_CLAUSE_REF",
                (
                    "三元组引用的条款不存在: "
                    f"clauseId={triple.clause_id!r}, clauseNo={triple.clause_no!r}"
                ),
                "改为候选集中真实存在的条款编号",
                candidate_index=triple.index,
                candidate_kind="TRIPLE",
                predicate=triple.predicate,
                locator=locator,
            )
        if not triple.subject_type or not triple.subject_key:
            add(
                CATEGORY_COMPLETENESS,
                "MISSING_ENDPOINT",
                "三元组缺少主体端点（type/key）",
                "补充 subject.type 与 subject.key",
                candidate_index=triple.index,
                candidate_kind="TRIPLE",
                predicate=triple.predicate,
                locator=locator,
            )
        if not triple.object_type or not triple.object_key:
            add(
                CATEGORY_COMPLETENESS,
                "MISSING_ENDPOINT",
                "三元组缺少客体端点（type/key）",
                "补充 object.type 与 object.key",
                candidate_index=triple.index,
                candidate_kind="TRIPLE",
                predicate=triple.predicate,
                locator=locator,
            )
        if (
            triple.subject_type
            and triple.subject_key
            and triple.subject_type == triple.object_type
            and triple.subject_key == triple.object_key
        ):
            add(
                CATEGORY_CONSISTENCY,
                "SELF_LOOP",
                f"自环关系: {triple.subject_type}/{triple.subject_key} -{triple.predicate}-> 自身",
                "删除自环，或改用表示层级/别名关系的专用谓词",
                candidate_index=triple.index,
                candidate_kind="TRIPLE",
                predicate=triple.predicate,
                locator=locator,
            )
        for endpoint_type in (triple.subject_type, triple.object_type):
            if endpoint_type and ontology.entity_type(endpoint_type) is None:
                add(
                    CATEGORY_CONSISTENCY,
                    "UNKNOWN_ENTITY_TYPE",
                    f"三元组端点类型未在本体中声明: {endpoint_type!r}",
                    "在本体中登记该实体类型，或修正端点类型",
                    candidate_index=triple.index,
                    candidate_kind="TRIPLE",
                    predicate=triple.predicate,
                    entity_type=endpoint_type,
                    locator=locator,
                )
        if relation is not None:
            if triple.subject_type and triple.subject_type != relation.source_type:
                add(
                    CATEGORY_CONSISTENCY,
                    "WRONG_ENDPOINT_TYPE",
                    (
                        f"关系 {relation.name} 的主体应为 {relation.source_type}，"
                        f"实际为 {triple.subject_type!r}"
                    ),
                    f"修正主体类型为 {relation.source_type}",
                    candidate_index=triple.index,
                    candidate_kind="TRIPLE",
                    predicate=triple.predicate,
                    entity_type=triple.subject_type,
                    entity_key=triple.subject_key,
                    locator=locator,
                )
            if triple.object_type and triple.object_type != relation.target_type:
                add(
                    CATEGORY_CONSISTENCY,
                    "WRONG_ENDPOINT_TYPE",
                    (
                        f"关系 {relation.name} 的客体应为 {relation.target_type}，"
                        f"实际为 {triple.object_type!r}"
                    ),
                    f"修正客体类型为 {relation.target_type}",
                    candidate_index=triple.index,
                    candidate_kind="TRIPLE",
                    predicate=triple.predicate,
                    entity_type=triple.object_type,
                    entity_key=triple.object_key,
                    locator=locator,
                )
            for endpoint_type, endpoint_key, role in (
                (triple.subject_type, triple.subject_key, "主体"),
                (triple.object_type, triple.object_key, "客体"),
            ):
                if not endpoint_type or not endpoint_key:
                    continue
                if (endpoint_type, endpoint_key) not in entity_index:
                    add(
                        CATEGORY_CONSISTENCY,
                        "MISSING_RELATION_ENDPOINT",
                        f"三元组{role}端点不存在实体候选: {endpoint_type}/{endpoint_key}",
                        "补充端点实体，或修正端点业务键",
                        candidate_index=triple.index,
                        candidate_kind="TRIPLE",
                        predicate=triple.predicate,
                        entity_type=endpoint_type,
                        entity_key=endpoint_key,
                        locator=locator,
                    )
            bucket = (triple.subject_type, triple.subject_key, triple.predicate)
            cardinality_buckets.setdefault(bucket, set()).add(triple.object_key)

    # 基数：MANY_TO_ONE / ONE_TO_ONE 下同一主体对同一谓词只允许一个客体。
    # 冲突不阻断批次（交由融合标记冲突并进入人工裁决），但必须留痕。
    for (subject_type, subject_key, predicate), objects in cardinality_buckets.items():
        relation = ontology.relation_type(predicate)
        if relation is None or len(objects) <= 1:
            continue
        if relation.cardinality in {"MANY_TO_ONE", "ONE_TO_ONE"}:
            add(
                CATEGORY_CONSISTENCY,
                "CARDINALITY_VIOLATION",
                (
                    f"{subject_type}/{subject_key} 的 {predicate} 出现 {len(objects)} 个不同客体: "
                    f"{sorted(objects)}"
                ),
                "确认哪一个是正确的客体；冲突会在融合阶段标记并进入人工裁决",
                severity=SEVERITY_WARNING,
                predicate=predicate,
                entity_type=subject_type,
                entity_key=subject_key,
                locator={
                    "documentId": payload.get("documentId"),
                    "versionId": payload.get("versionId"),
                    "candidateKind": "TRIPLE",
                },
            )

    error_count = sum(1 for item in issues if item.severity == SEVERITY_ERROR)
    warning_count = len(issues) - error_count
    by_category: dict[str, int] = {}
    by_code: dict[str, int] = {}
    for item in issues:
        by_category[item.category] = by_category.get(item.category, 0) + 1
        by_code[item.code] = by_code.get(item.code, 0) + 1
    status = "BLOCKED" if error_count > 0 else "PASSED"
    summary = {
        "entityCandidates": len(entities),
        "tripleCandidates": len(triples),
        "byCategory": by_category,
        "byCode": by_code,
        "blockedReason": (
            "存在 ERROR 级校验问题，整批拒入，未写入图谱"
            if status == "BLOCKED"
            else None
        ),
    }
    return ValidationResult(
        status=status,
        issues=issues,
        error_count=error_count,
        warning_count=warning_count,
        summary=summary,
    )


__all__ = [
    "CATEGORY_COMPLETENESS",
    "CATEGORY_CONSISTENCY",
    "CATEGORY_FORMAT",
    "CandidateEntity",
    "CandidateTriple",
    "ClauseIndex",
    "SEVERITY_ERROR",
    "SEVERITY_WARNING",
    "ValidationIssue",
    "ValidationResult",
    "build_clause_index",
    "parse_candidates",
    "validate_candidates",
]
