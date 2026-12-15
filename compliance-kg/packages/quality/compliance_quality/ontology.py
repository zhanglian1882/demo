"""本体定义：加载、规范化与版本兼容校验（设计文档 Task 3 Step 1）。

本模块只依赖标准库与 YAML，不碰数据库；持久化在 `compliance_quality.store`。
这样规则/校验逻辑可以脱离 API 单独测试，也便于后续替换为本体服务。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from compliance_core.config import REPO_ROOT

SUPPORTED_DATA_TYPES = {
    "STRING",
    "INTEGER",
    "DECIMAL",
    "NUMBER",
    "AMOUNT",
    "DATE",
    "DATETIME",
    "ENUM",
    "CODE",
    "BOOLEAN",
}
SUPPORTED_CARDINALITIES = {"ONE_TO_ONE", "ONE_TO_MANY", "MANY_TO_ONE", "MANY_TO_MANY"}


class OntologyError(Exception):
    """本体定义非法（结构错误或语义错误）。"""


@dataclass(frozen=True)
class PropertyDefinition:
    name: str
    data_type: str = "STRING"
    required: bool = False
    enum_values: tuple[str, ...] = ()
    pattern: str | None = None
    min_value: float | None = None
    max_value: float | None = None
    display_name: str | None = None
    description: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "displayName": self.display_name,
            "dataType": self.data_type,
            "required": self.required,
            "enumValues": list(self.enum_values),
            "pattern": self.pattern,
            "minValue": self.min_value,
            "maxValue": self.max_value,
            "description": self.description,
        }


@dataclass(frozen=True)
class EntityTypeDefinition:
    name: str
    display_name: str | None = None
    profile: str = "project"
    business_key: str | None = None
    business_key_pattern: str | None = None
    properties: dict[str, PropertyDefinition] = field(default_factory=dict)
    description: str | None = None

    @property
    def required_properties(self) -> tuple[str, ...]:
        return tuple(name for name, prop in self.properties.items() if prop.required)

    def property(self, name: str) -> PropertyDefinition | None:
        return self.properties.get(name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "displayName": self.display_name,
            "profile": self.profile,
            "businessKey": self.business_key,
            "businessKeyPattern": self.business_key_pattern,
            "requiredProperties": list(self.required_properties),
            "properties": [prop.to_dict() for prop in self.properties.values()],
            "description": self.description,
        }


@dataclass(frozen=True)
class RelationTypeDefinition:
    name: str
    source_type: str
    target_type: str
    display_name: str | None = None
    cardinality: str = "MANY_TO_MANY"
    required_properties: tuple[str, ...] = ()
    to_dict_keys: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "displayName": self.display_name,
            "source": self.source_type,
            "target": self.target_type,
            "cardinality": self.cardinality,
            "requiredProperties": list(self.required_properties),
        }


@dataclass(frozen=True)
class ConstraintDefinition:
    code: str
    target_type: str
    kind: str = "EXPRESSION"
    field: str | None = None
    expression: str | None = None
    severity: str = "ERROR"
    message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.code,
            "target": self.target_type,
            "kind": self.kind,
            "field": self.field,
            "expression": self.expression,
            "severity": self.severity,
            "message": self.message,
        }


@dataclass(frozen=True)
class OntologyDefinition:
    domain_pack: str
    version: str
    entity_types: dict[str, EntityTypeDefinition]
    relation_types: dict[str, RelationTypeDefinition]
    constraints: tuple[ConstraintDefinition, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def checksum(self) -> str:
        canonical = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def entity_type(self, name: str) -> EntityTypeDefinition | None:
        return self.entity_types.get(name)

    def relation_type(self, name: str) -> RelationTypeDefinition | None:
        return self.relation_types.get(name)

    def types_for_profile(self, profile: str) -> dict[str, EntityTypeDefinition]:
        return {name: item for name, item in self.entity_types.items() if item.profile == profile}

    def to_dict(self) -> dict[str, Any]:
        return {
            "domainPack": self.domain_pack,
            "ontologyVersion": self.version,
            "entityTypes": [item.to_dict() for item in self.entity_types.values()],
            "relationTypes": [item.to_dict() for item in self.relation_types.values()],
            "constraints": [item.to_dict() for item in self.constraints],
        }


def _as_property(name: str, data: dict[str, Any] | None, *, required_default: bool = False) -> PropertyDefinition:
    data = data or {}
    data_type = str(data.get("dataType") or data.get("type") or "STRING").upper()
    if data_type not in SUPPORTED_DATA_TYPES:
        raise OntologyError(f"属性 {name} 的数据类型不支持: {data_type}")
    enum_values = data.get("enumValues") or data.get("enum") or ()
    return PropertyDefinition(
        name=name,
        display_name=data.get("displayName"),
        data_type=data_type,
        required=bool(data.get("required", required_default)),
        enum_values=tuple(str(item) for item in enum_values),
        pattern=data.get("pattern"),
        min_value=data.get("minValue"),
        max_value=data.get("maxValue"),
        description=data.get("description"),
    )


def _parse_entity_type(data: dict[str, Any]) -> EntityTypeDefinition:
    name = data.get("name")
    if not name:
        raise OntologyError("entityTypes 缺少 name")
    required_properties = [str(item) for item in data.get("requiredProperties") or []]
    raw_properties = data.get("properties") or []
    properties: dict[str, PropertyDefinition] = {}
    if isinstance(raw_properties, dict):
        raw_properties = [
            {"name": key, **(value or {})} for key, value in raw_properties.items()
        ]
    for item in raw_properties:
        if not isinstance(item, dict) or not item.get("name"):
            raise OntologyError(f"实体 {name} 的 properties 项必须包含 name")
        prop_name = str(item["name"])
        properties[prop_name] = _as_property(
            prop_name, item, required_default=prop_name in required_properties
        )
    # 只声明了 requiredProperties 的旧写法：补成 STRING 必填属性，保持兼容
    for prop_name in required_properties:
        if prop_name not in properties:
            properties[prop_name] = _as_property(prop_name, None, required_default=True)
    business_key = data.get("businessKey")
    if business_key and business_key not in properties:
        properties[str(business_key)] = PropertyDefinition(
            name=str(business_key), data_type="STRING", required=True
        )
    return EntityTypeDefinition(
        name=str(name),
        display_name=data.get("displayName"),
        profile=str(data.get("profile") or "project"),
        business_key=str(business_key) if business_key else None,
        business_key_pattern=data.get("businessKeyPattern"),
        properties=properties,
        description=data.get("description"),
    )


def _parse_relation_type(data: dict[str, Any]) -> RelationTypeDefinition:
    name = data.get("name")
    source = data.get("source") or data.get("sourceType")
    target = data.get("target") or data.get("targetType")
    if not name or not source or not target:
        raise OntologyError("relationTypes 项必须包含 name / source / target")
    cardinality = str(data.get("cardinality") or "MANY_TO_MANY").upper()
    if cardinality not in SUPPORTED_CARDINALITIES:
        raise OntologyError(f"关系 {name} 的基数不支持: {cardinality}")
    return RelationTypeDefinition(
        name=str(name),
        display_name=data.get("displayName"),
        source_type=str(source),
        target_type=str(target),
        cardinality=cardinality,
        required_properties=tuple(str(item) for item in data.get("requiredProperties") or []),
    )


def _parse_constraint(data: dict[str, Any]) -> ConstraintDefinition:
    code = data.get("id") or data.get("code")
    target = data.get("target") or data.get("targetType")
    if not code or not target:
        raise OntologyError("constraints 项必须包含 id / target")
    return ConstraintDefinition(
        code=str(code),
        target_type=str(target),
        kind=str(data.get("kind") or "EXPRESSION").upper(),
        field=data.get("field"),
        expression=data.get("expression"),
        severity=str(data.get("severity") or "ERROR").upper(),
        message=data.get("message"),
    )


def parse_ontology(data: dict[str, Any], *, domain_pack: str | None = None) -> OntologyDefinition:
    if not isinstance(data, dict):
        raise OntologyError("本体定义顶层必须是映射")
    version = data.get("ontologyVersion") or data.get("version")
    pack = domain_pack or data.get("domainPack")
    if not version:
        raise OntologyError("本体缺少 ontologyVersion")
    if not pack:
        raise OntologyError("本体缺少 domainPack")

    entity_types: dict[str, EntityTypeDefinition] = {}
    for item in data.get("entityTypes") or []:
        if not isinstance(item, dict):
            raise OntologyError("entityTypes 项必须是映射")
        parsed = _parse_entity_type(item)
        if parsed.name in entity_types:
            raise OntologyError(f"实体类型重复: {parsed.name}")
        entity_types[parsed.name] = parsed

    relation_types: dict[str, RelationTypeDefinition] = {}
    for item in data.get("relationTypes") or []:
        if not isinstance(item, dict):
            raise OntologyError("relationTypes 项必须是映射")
        parsed = _parse_relation_type(item)
        if parsed.name in relation_types:
            raise OntologyError(f"关系类型重复: {parsed.name}")
        relation_types[parsed.name] = parsed

    constraints = tuple(
        _parse_constraint(item) for item in data.get("constraints") or [] if isinstance(item, dict)
    )
    return OntologyDefinition(
        domain_pack=str(pack),
        version=str(version),
        entity_types=entity_types,
        relation_types=relation_types,
        constraints=constraints,
        raw=data,
    )


def load_ontology_file(path: str | Path) -> OntologyDefinition:
    file_path = Path(path)
    if not file_path.is_file():
        raise OntologyError(f"本体文件不存在: {file_path}")
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise OntologyError(f"本体 YAML 解析失败: {exc}") from exc
    return parse_ontology(data)


def pack_ontology_path(pack_id: str = "audit") -> Path:
    """领域包本体的默认路径（manifest.ontologyRef 缺省为 ontology/ontology.yaml）。"""
    return REPO_ROOT / "domain-packs" / pack_id / "ontology" / "ontology.yaml"


def load_pack_ontology(pack_id: str = "audit") -> OntologyDefinition:
    return load_ontology_file(pack_ontology_path(pack_id))


def _diff_property(
    entity: str, old: PropertyDefinition, new: PropertyDefinition
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    breaking: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    path = f"{entity}.{old.name}"
    if old.data_type != new.data_type:
        breaking.append(
            {
                "code": "PROPERTY_TYPE_CHANGED",
                "path": path,
                "message": f"属性类型从 {old.data_type} 改为 {new.data_type}，存量数据无法兼容",
            }
        )
    if new.required and not old.required:
        breaking.append(
            {
                "code": "PROPERTY_NEWLY_REQUIRED",
                "path": path,
                "message": "可选属性改为必填，存量数据会缺失",
            }
        )
    if old.required and not new.required:
        warnings.append(
            {"code": "PROPERTY_OPTIONALIZED", "path": path, "message": "必填属性改为可选"}
        )
    removed_enum = set(old.enum_values) - set(new.enum_values)
    if removed_enum:
        breaking.append(
            {
                "code": "ENUM_VALUE_REMOVED",
                "path": path,
                "message": f"枚举值被删除: {sorted(removed_enum)}",
            }
        )
    added_enum = set(new.enum_values) - set(old.enum_values)
    if added_enum:
        warnings.append(
            {"code": "ENUM_VALUE_ADDED", "path": path, "message": f"新增枚举值: {sorted(added_enum)}"}
        )
    if old.pattern != new.pattern and new.pattern is not None:
        warnings.append(
            {
                "code": "PATTERN_CHANGED",
                "path": path,
                "message": "格式正则发生变化，需回归已有数据",
            }
        )
    if (old.min_value, old.max_value) != (new.min_value, new.max_value):
        warnings.append(
            {
                "code": "RANGE_CHANGED",
                "path": path,
                "message": "数值范围发生变化，需回归已有数据",
            }
        )
    return breaking, warnings


def check_compatibility(
    new: OntologyDefinition, old: OntologyDefinition | None
) -> dict[str, Any]:
    """对比上一份已发布版本，返回兼容性结论。

    规则（与设计文档 Step 1 一致）：
    - 新增实体/关系/可选字段：通过；
    - 删除实体/关系/字段、修改字段类型、可选改必填、删除枚举值：拒绝发布。
    """
    if old is None:
        return {
            "compatible": True,
            "baseline": None,
            "breaking": [],
            "warnings": [],
            "added": [],
            "removed": [],
        }

    breaking: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    added: list[str] = []
    removed: list[str] = []

    for name, entity in new.entity_types.items():
        old_entity = old.entity_types.get(name)
        if old_entity is None:
            added.append(f"entity:{name}")
            continue
        if old_entity.business_key != entity.business_key:
            breaking.append(
                {
                    "code": "BUSINESS_KEY_CHANGED",
                    "path": f"entity:{name}",
                    "message": f"业务键从 {old_entity.business_key} 改为 {entity.business_key}",
                }
            )
        if old_entity.profile != entity.profile:
            warnings.append(
                {
                    "code": "ENTITY_PROFILE_CHANGED",
                    "path": f"entity:{name}",
                    "message": "实体 profile 发生变化",
                }
            )
        for prop_name, old_prop in old_entity.properties.items():
            new_prop = entity.properties.get(prop_name)
            if new_prop is None:
                breaking.append(
                    {
                        "code": "PROPERTY_REMOVED",
                        "path": f"{name}.{prop_name}",
                        "message": "字段被删除",
                    }
                )
                continue
            prop_breaking, prop_warnings = _diff_property(name, old_prop, new_prop)
            breaking.extend(prop_breaking)
            warnings.extend(prop_warnings)
        for prop_name in entity.properties:
            if prop_name not in old_entity.properties:
                if entity.properties[prop_name].required:
                    breaking.append(
                        {
                            "code": "PROPERTY_ADDED_REQUIRED",
                            "path": f"{name}.{prop_name}",
                            "message": "新增必填字段会让存量数据缺失",
                        }
                    )
                else:
                    added.append(f"property:{name}.{prop_name}")

    for name in old.entity_types:
        if name not in new.entity_types:
            breaking.append(
                {"code": "ENTITY_TYPE_REMOVED", "path": f"entity:{name}", "message": "实体类型被删除"}
            )
            removed.append(f"entity:{name}")

    for name, relation in new.relation_types.items():
        old_relation = old.relation_types.get(name)
        if old_relation is None:
            added.append(f"relation:{name}")
            continue
        if (old_relation.source_type, old_relation.target_type) != (
            relation.source_type,
            relation.target_type,
        ):
            breaking.append(
                {
                    "code": "RELATION_ENDPOINT_CHANGED",
                    "path": f"relation:{name}",
                    "message": "关系端点类型被修改",
                }
            )
        if old_relation.cardinality != relation.cardinality:
            stricter = (old_relation.cardinality, relation.cardinality) in {
                ("MANY_TO_MANY", "MANY_TO_ONE"),
                ("MANY_TO_MANY", "ONE_TO_ONE"),
                ("ONE_TO_MANY", "ONE_TO_ONE"),
                ("MANY_TO_ONE", "ONE_TO_ONE"),
            }
            target = breaking if stricter else warnings
            target.append(
                {
                    "code": "RELATION_CARDINALITY_CHANGED",
                    "path": f"relation:{name}",
                    "message": f"基数从 {old_relation.cardinality} 改为 {relation.cardinality}",
                }
            )

    for name in old.relation_types:
        if name not in new.relation_types:
            breaking.append(
                {"code": "RELATION_TYPE_REMOVED", "path": f"relation:{name}", "message": "关系类型被删除"}
            )
            removed.append(f"relation:{name}")

    old_constraints = {item.code for item in old.constraints}
    new_constraints = {item.code for item in new.constraints}
    for code in sorted(new_constraints - old_constraints):
        warnings.append(
            {"code": "CONSTRAINT_ADDED", "path": f"constraint:{code}", "message": "新增约束"}
        )
    for code in sorted(old_constraints - new_constraints):
        warnings.append(
            {"code": "CONSTRAINT_REMOVED", "path": f"constraint:{code}", "message": "约束被删除"}
        )

    return {
        "compatible": not breaking,
        "baseline": old.version,
        "breaking": breaking,
        "warnings": warnings,
        "added": added,
        "removed": removed,
    }


__all__ = [
    "ConstraintDefinition",
    "EntityTypeDefinition",
    "OntologyDefinition",
    "OntologyError",
    "PropertyDefinition",
    "RelationTypeDefinition",
    "SUPPORTED_CARDINALITIES",
    "SUPPORTED_DATA_TYPES",
    "check_compatibility",
    "load_ontology_file",
    "load_pack_ontology",
    "pack_ontology_path",
    "parse_ontology",
]
