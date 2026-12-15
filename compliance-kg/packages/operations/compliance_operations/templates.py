"""报告模板加载与校验（domain-packs/<pack>/report-templates/*.yaml）。

模板只描述结构，不内嵌 Python：变量绑定、表格列与导出策略都是声明式的，
导出器只消费渲染后的统一文档结构，便于后续新增模板而不改代码。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

SECTION_TYPES = {"cover", "key_values", "paragraphs", "table"}
DEFAULT_EXPORT_POLICY: dict[str, Any] = {
    "requireReviewedFindings": True,
    "requireApproval": True,
    "watermark": True,
}


class ReportTemplateError(Exception):
    """模板缺失、结构非法或重复。"""


@dataclass(frozen=True)
class ReportTemplate:
    template_id: str
    version: str
    name: str
    report_type: str
    format: str
    description: str
    variables: list[dict[str, Any]]
    sections: list[dict[str, Any]]
    export_policy: dict[str, Any]
    ref: str
    digest: str
    raw: dict[str, Any]

    def to_snapshot(self) -> dict[str, Any]:
        """冻结到报告记录里的模板快照（不含绝对路径）。"""
        return {
            "templateId": self.template_id,
            "version": self.version,
            "name": self.name,
            "reportType": self.report_type,
            "format": self.format,
            "description": self.description,
            "ref": self.ref,
            "digest": self.digest,
            "variables": self.variables,
            "sections": self.sections,
            "exportPolicy": self.export_policy,
        }

    def to_summary(self) -> dict[str, Any]:
        return {
            "templateId": self.template_id,
            "version": self.version,
            "name": self.name,
            "reportType": self.report_type,
            "format": self.format,
            "description": self.description,
            "ref": self.ref,
            "digest": self.digest,
            "variables": self.variables,
            "sections": self.sections,
            "exportPolicy": self.export_policy,
        }


def _canonical(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ReportTemplateError(message)


def parse_template(data: dict[str, Any], *, ref: str = "") -> ReportTemplate:
    """校验模板结构并返回不可变对象。"""
    _require(isinstance(data, dict), f"{ref}: 模板顶层必须是映射")
    for key in ("templateId", "version", "name", "reportType", "variables", "sections"):
        _require(bool(data.get(key)), f"{ref}: 缺少必填字段 {key}")

    variables = data["variables"]
    _require(isinstance(variables, list), f"{ref}: variables 必须是列表")
    seen_vars: set[str] = set()
    for index, item in enumerate(variables):
        _require(isinstance(item, dict), f"{ref}: 变量 #{index + 1} 必须是映射")
        name = str(item.get("name") or "").strip()
        _require(bool(name), f"{ref}: 变量 #{index + 1} 缺少 name")
        _require(name not in seen_vars, f"{ref}: 变量 {name} 重复")
        seen_vars.add(name)

    sections = data["sections"]
    _require(isinstance(sections, list) and sections, f"{ref}: sections 不能为空")
    seen_sections: set[str] = set()
    for index, section in enumerate(sections):
        _require(isinstance(section, dict), f"{ref}: 章节 #{index + 1} 必须是映射")
        section_id = str(section.get("id") or "").strip()
        _require(bool(section_id), f"{ref}: 章节 #{index + 1} 缺少 id")
        _require(section_id not in seen_sections, f"{ref}: 章节 {section_id} 重复")
        seen_sections.add(section_id)
        section_type = str(section.get("type") or "").strip()
        _require(
            section_type in SECTION_TYPES,
            f"{ref}: 章节 {section_id} 的 type={section_type} 不受支持"
            f"（可选 {sorted(SECTION_TYPES)}）",
        )
        if section_type == "table":
            columns = section.get("columns")
            _require(
                isinstance(columns, list) and columns,
                f"{ref}: 表格章节 {section_id} 缺少 columns",
            )
            for column in columns:
                _require(
                    isinstance(column, dict) and column.get("key") and column.get("label"),
                    f"{ref}: 表格章节 {section_id} 的列必须包含 key 与 label",
                )
        if section_type == "paragraphs":
            paragraphs = section.get("paragraphs")
            _require(
                isinstance(paragraphs, list) and paragraphs,
                f"{ref}: 段落章节 {section_id} 缺少 paragraphs",
            )

    policy = {**DEFAULT_EXPORT_POLICY, **(data.get("exportPolicy") or {})}
    digest = hashlib.sha256(_canonical(data).encode("utf-8")).hexdigest()
    return ReportTemplate(
        template_id=str(data["templateId"]),
        version=str(data["version"]),
        name=str(data["name"]),
        report_type=str(data["reportType"]),
        format=str(data.get("format") or "docx"),
        description=str(data.get("description") or ""),
        variables=list(variables),
        sections=list(sections),
        export_policy=policy,
        ref=ref,
        digest=digest,
        raw=data,
    )


def load_template_file(path: Path, *, ref: str | None = None) -> ReportTemplate:
    if not path.is_file():
        raise ReportTemplateError(f"报告模板不存在: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ReportTemplateError(f"报告模板 YAML 解析失败: {path}: {exc}") from exc
    return parse_template(data, ref=ref or path.name)


def load_report_templates(
    pack_root: str | Path, *, pack_id: str = "audit"
) -> list[ReportTemplate]:
    """加载领域包内全部报告模板，按 templateId 去重。"""
    directory = Path(pack_root) / pack_id / "report-templates"
    if not directory.is_dir():
        raise ReportTemplateError(f"报告模板目录不存在: {directory}")
    templates: list[ReportTemplate] = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*.yaml")):
        template = load_template_file(
            path, ref=f"report-templates/{path.name}"
        )
        if template.template_id in seen:
            raise ReportTemplateError(f"报告模板 {template.template_id} 重复定义")
        seen.add(template.template_id)
        templates.append(template)
    if not templates:
        raise ReportTemplateError(f"报告模板目录为空: {directory}")
    return templates


def get_template(
    pack_root: str | Path, template_id: str, *, pack_id: str = "audit"
) -> ReportTemplate:
    for template in load_report_templates(pack_root, pack_id=pack_id):
        if template.template_id == template_id:
            return template
    raise ReportTemplateError(f"未知的报告模板: {template_id}")


__all__ = [
    "DEFAULT_EXPORT_POLICY",
    "ReportTemplate",
    "ReportTemplateError",
    "SECTION_TYPES",
    "get_template",
    "load_report_templates",
    "load_template_file",
    "parse_template",
]
