"""报告导出：Word（python-docx）、Excel（openpyxl）、PDF（reportlab）。

约束：
- 三个格式都带页眉/页脚水印与生成记录，文件内容做 SHA-256 指纹；
- PDF 中文字体优先嵌入本地 TTF；只有 CID 字体可用时明确返回
  `fontMode=cid:STSong-Light`、`fontEmbedded=false`，不伪造成"已嵌入"；
- 中文字体完全不可用时抛 `PdfFontUnavailable`，由上层记录 UNAVAILABLE。
"""

from __future__ import annotations

import glob
import hashlib
import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

CJK_FONT_NAME = "ComplianceCJK"
CID_FONT_NAME = "STSong-Light"
SUPPORTED_FORMATS = {"docx", "xlsx", "pdf"}


class ExportError(Exception):
    """导出失败（格式不支持、内容非法等）。"""


class PdfFontUnavailable(ExportError):
    """PDF 中文字体不可用：必须显式失败，不能输出空白/乱码文件。"""


@dataclass
class ExportArtifact:
    format: str
    content: bytes
    file_name: str
    media_type: str
    sha256: str
    watermark: str
    font_mode: str | None = None
    font_embedded: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def size_bytes(self) -> int:
        return len(self.content)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_name(value: str, fallback: str = "report") -> str:
    allowed = []
    for char in value:
        if char.isalnum() or char in {"-", "_", "(", ")", "（", "）"}:
            allowed.append(char)
        else:
            allowed.append("_")
    text = "".join(allowed).strip("_")
    return text[:80] or fallback


def _iter_sections(content: dict[str, Any]):
    for section in content.get("sections") or []:
        yield section


# ---------------------------------------------------------------- DOCX
def _set_run_font(run, size: float | None = None, bold: bool = False, color: str | None = None):
    run.font.name = "宋体"
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")
    if size is not None:
        run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def _add_page_field(paragraph) -> None:
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)


def _repeat_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def _docx_header_footer(section, watermark: str) -> None:
    header = section.header
    paragraph = header.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(watermark)
    _set_run_font(run, size=8, color="909399")
    footer = section.footer
    footer_paragraph = footer.paragraphs[0]
    footer_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer_paragraph.add_run("第 ")
    _set_run_font(run, size=8, color="909399")
    _add_page_field(footer_paragraph)
    run = footer_paragraph.add_run(" 页 · 合规知识图谱平台")
    _set_run_font(run, size=8, color="909399")


def export_docx(content: dict[str, Any], *, watermark: str, title: str) -> ExportArtifact:
    document = Document()
    style = document.styles["Normal"]
    style.font.name = "宋体"
    style.font.size = Pt(10)
    style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")

    section = document.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    section.left_margin = Cm(1.5)
    section.right_margin = Cm(1.5)
    _docx_header_footer(section, watermark)

    heading = document.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = heading.add_run(str(content.get("title") or title))
    _set_run_font(run, size=18, bold=True)

    meta = document.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(
        meta.add_run(
            f"模板 {content.get('templateId')} v{content.get('templateVersion')} · "
            f"生成时间 {content.get('generatedAt')}"
        ),
        size=8,
        color="909399",
    )
    document.add_paragraph()

    for section_data in _iter_sections(content):
        section_title = str(section_data.get("title") or "")
        if section_title:
            paragraph = document.add_paragraph()
            _set_run_font(paragraph.add_run(section_title), size=13, bold=True)
        section_type = section_data.get("type")
        if section_type in {"cover", "key_values"}:
            rows = section_data.get("fields") or []
            table = document.add_table(rows=0, cols=2)
            table.style = "Table Grid"
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            for row_data in rows:
                cells = table.add_row().cells
                _set_run_font(cells[0].paragraphs[0].add_run(str(row_data.get("label"))), size=9, bold=True)
                _set_run_font(cells[1].paragraphs[0].add_run(str(row_data.get("value"))), size=9)
                cells[0].width = Cm(4)
                cells[1].width = Cm(20)
        elif section_type == "paragraphs":
            for line in section_data.get("paragraphs") or []:
                paragraph = document.add_paragraph()
                _set_run_font(paragraph.add_run(str(line)), size=9)
        elif section_type == "table":
            columns = section_data.get("columns") or []
            rows = section_data.get("rows") or []
            table = document.add_table(rows=1, cols=max(1, len(columns)))
            table.style = "Table Grid"
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            table.autofit = True
            header_cells = table.rows[0].cells
            _repeat_header(table.rows[0])
            for index, column in enumerate(columns):
                _set_run_font(
                    header_cells[index].paragraphs[0].add_run(str(column.get("label"))),
                    size=8,
                    bold=True,
                )
                header_cells[index].width = Cm(float(column.get("width") or 2))
            for row_data in rows:
                cells = table.add_row().cells
                for index, column in enumerate(columns):
                    text = str(row_data.get(str(column.get("key")), "—"))
                    _set_run_font(cells[index].paragraphs[0].add_run(text), size=7.5)
                    cells[index].width = Cm(float(column.get("width") or 2))
        document.add_paragraph()

    buffer = io.BytesIO()
    document.save(buffer)
    data = buffer.getvalue()
    return ExportArtifact(
        format="docx",
        content=data,
        file_name=f"{_safe_name(title)}.docx",
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        sha256=_sha256(data),
        watermark=watermark,
        font_mode="宋体（文档字体声明，是否安装取决于打开端）",
        font_embedded=False,
    )


# ---------------------------------------------------------------- XLSX
def export_xlsx(content: dict[str, Any], *, watermark: str, title: str) -> ExportArtifact:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "报告"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.oddHeader.center.text = watermark
    sheet.oddFooter.center.text = "第 &P 页 / 共 &N 页 · 合规知识图谱平台"

    thin = Side(style="thin", color="D0D7DE")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill("solid", fgColor="F2F6FC")

    sheet.merge_cells("A1:F1")
    cell = sheet["A1"]
    cell.value = str(content.get("title") or title)
    cell.font = Font(name="宋体", size=16, bold=True)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 28

    row = 3
    width_hints: dict[int, int] = {}

    for section_data in _iter_sections(content):
        title_text = str(section_data.get("title") or "")
        if title_text:
            sheet.cell(row=row, column=1, value=title_text).font = Font(
                name="宋体", size=12, bold=True
            )
            row += 1
        section_type = section_data.get("type")
        if section_type in {"cover", "key_values"}:
            for field_row in section_data.get("fields") or []:
                sheet.cell(row=row, column=1, value=str(field_row.get("label"))).font = Font(
                    name="宋体", size=10, bold=True
                )
                sheet.cell(row=row, column=1).border = border
                sheet.cell(row=row, column=2, value=str(field_row.get("value"))).font = Font(
                    name="宋体", size=10
                )
                sheet.cell(row=row, column=2).border = border
                row += 1
        elif section_type == "paragraphs":
            for line in section_data.get("paragraphs") or []:
                sheet.cell(row=row, column=1, value=str(line)).font = Font(
                    name="宋体", size=9
                )
                row += 1
        elif section_type == "table":
            columns = section_data.get("columns") or []
            for index, column in enumerate(columns, start=1):
                cell = sheet.cell(row=row, column=index, value=str(column.get("label")))
                cell.font = Font(name="宋体", size=9, bold=True)
                cell.fill = header_fill
                cell.border = border
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                width_hints[index] = max(
                    width_hints.get(index, 8),
                    min(40, max(8, len(str(column.get("label"))) * 2)),
                )
            row += 1
            for row_data in section_data.get("rows") or []:
                for index, column in enumerate(columns, start=1):
                    value = str(row_data.get(str(column.get("key")), "—"))
                    cell = sheet.cell(row=row, column=index, value=value)
                    cell.font = Font(name="宋体", size=8)
                    cell.border = border
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    width_hints[index] = max(
                        width_hints.get(index, 8),
                        min(50, max(8, len(value) * 1.2)),
                    )
                row += 1
        row += 1

    for index, width in width_hints.items():
        sheet.column_dimensions[get_column_letter(index)].width = width

    buffer = io.BytesIO()
    workbook.save(buffer)
    data = buffer.getvalue()
    return ExportArtifact(
        format="xlsx",
        content=data,
        file_name=f"{_safe_name(title)}.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        sha256=_sha256(data),
        watermark=watermark,
        font_mode="宋体（单元格字体声明）",
        font_embedded=False,
    )


# ---------------------------------------------------------------- PDF
def _candidate_ttf_fonts() -> list[str]:
    candidates: list[str] = []
    env_font = os.environ.get("PDF_CJK_FONT")
    if env_font:
        candidates.append(env_font)
    patterns = [
        "/usr/share/fonts/**/NotoSansCJK*SC*.ttf",
        "/usr/share/fonts/**/NotoSansSC*.otf",
        "/usr/share/fonts/**/wqy*.ttf",
        "/usr/share/fonts/**/simhei.ttf",
        "/usr/share/fonts/**/msyh*.ttf",
        "/usr/share/fonts/**/SourceHanSans*.otf",
    ]
    for pattern in patterns:
        candidates.extend(sorted(glob.glob(pattern, recursive=True)))
    return candidates


def register_pdf_font() -> tuple[str, str, bool, str | None]:
    """返回 (fontName, fontMode, embedded, note)。"""
    attempted: list[str] = []
    for path in _candidate_ttf_fonts():
        candidate = Path(path)
        if not candidate.is_file():
            continue
        attempted.append(candidate.name)
        try:
            pdfmetrics.registerFont(TTFont(CJK_FONT_NAME, str(candidate)))
            return (
                CJK_FONT_NAME,
                f"ttf:{candidate.name}",
                True,
                None,
            )
        except Exception:
            continue
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(CID_FONT_NAME))
    except Exception as exc:  # pragma: no cover - 环境完全没有中文字体时
        raise PdfFontUnavailable(
            "PDF 中文字体不可用：未找到可嵌入 TTF，且 reportlab CID 字体注册失败"
            f"（{type(exc).__name__}: {exc}）"
        ) from exc
    note = (
        "使用 reportlab CID 字体 STSong-Light（UnicodeCIDFont），未嵌入字体文件；"
        "PDF 文本层可正常检索中文，显示依赖阅读器的 Adobe-GB1 字体替换"
    )
    if attempted:
        note += f"；尝试嵌入但不受支持的字体：{', '.join(attempted[:3])}"
    return CID_FONT_NAME, f"cid:{CID_FONT_NAME}", False, note


def _pdf_styles(font_name: str) -> dict[str, ParagraphStyle]:
    return {
        "title": ParagraphStyle(
            "title",
            fontName=font_name,
            fontSize=18,
            leading=24,
            alignment=TA_CENTER,
            spaceAfter=8,
        ),
        "meta": ParagraphStyle(
            "meta",
            fontName=font_name,
            fontSize=8,
            leading=11,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#7a8699"),
            spaceAfter=10,
        ),
        "heading": ParagraphStyle(
            "heading",
            fontName=font_name,
            fontSize=12,
            leading=16,
            spaceBefore=8,
            spaceAfter=4,
            textColor=colors.HexColor("#1f2d3d"),
        ),
        "body": ParagraphStyle(
            "body",
            fontName=font_name,
            fontSize=9,
            leading=13,
        ),
        "cell": ParagraphStyle(
            "cell",
            fontName=font_name,
            fontSize=7.5,
            leading=10,
        ),
        "cell_header": ParagraphStyle(
            "cell_header",
            fontName=font_name,
            fontSize=8,
            leading=10,
            textColor=colors.white,
        ),
        "label": ParagraphStyle(
            "label",
            fontName=font_name,
            fontSize=9,
            leading=13,
        ),
    }


def export_pdf(content: dict[str, Any], *, watermark: str, title: str) -> ExportArtifact:
    font_name, font_mode, embedded, note = register_pdf_font()
    styles = _pdf_styles(font_name)
    buffer = io.BytesIO()

    def _on_page(canvas, doc):  # noqa: ANN001
        width, height = landscape(A4)
        canvas.saveState()
        try:
            canvas.setFillAlpha(0.12)
        except Exception:
            pass
        canvas.setFillColor(colors.HexColor("#8a94a6"))
        canvas.setFont(font_name, 40)
        canvas.translate(width / 2, height / 2)
        canvas.rotate(30)
        canvas.drawCentredString(0, 0, watermark)
        canvas.restoreState()
        canvas.saveState()
        canvas.setFont(font_name, 8)
        canvas.setFillColor(colors.HexColor("#7a8699"))
        canvas.drawString(1.5 * cm, 1.0 * cm, watermark)
        canvas.drawRightString(width - 1.5 * cm, 1.0 * cm, f"第 {doc.page} 页")
        canvas.restoreState()

    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
        title=str(content.get("title") or title),
        author="合规知识图谱平台",
    )

    story: list[Any] = [
        Paragraph(str(content.get("title") or title), styles["title"]),
        Paragraph(
            f"模板 {content.get('templateId')} v{content.get('templateVersion')} · "
            f"生成时间 {content.get('generatedAt')}",
            styles["meta"],
        ),
    ]

    for section_data in _iter_sections(content):
        title_text = str(section_data.get("title") or "")
        if title_text:
            story.append(Paragraph(title_text, styles["heading"]))
        section_type = section_data.get("type")
        if section_type in {"cover", "key_values"}:
            rows = [
                [
                    Paragraph(str(item.get("label")), styles["label"]),
                    Paragraph(str(item.get("value")), styles["label"]),
                ]
                for item in section_data.get("fields") or []
            ]
            if rows:
                table = Table(rows, colWidths=[5 * cm, 19 * cm])
                table.setStyle(
                    TableStyle(
                        [
                            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0d7de")),
                            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f2f6fc")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 4),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                        ]
                    )
                )
                story.append(table)
        elif section_type == "paragraphs":
            for line in section_data.get("paragraphs") or []:
                story.append(Paragraph(str(line), styles["body"]))
        elif section_type == "table":
            columns = section_data.get("columns") or []
            rows = section_data.get("rows") or []
            data = [
                [Paragraph(str(column.get("label")), styles["cell_header"]) for column in columns]
            ]
            for row_data in rows:
                data.append(
                    [
                        Paragraph(str(row_data.get(str(column.get("key")), "—")), styles["cell"])
                        for column in columns
                    ]
                )
            if data:
                total_width = 26.4 * cm
                raw_widths = [float(column.get("width") or 2) for column in columns]
                scale = total_width / max(0.1, sum(raw_widths))
                widths = [width * scale for width in raw_widths]
                table = Table(data, colWidths=widths, repeatRows=1)
                table.setStyle(
                    TableStyle(
                        [
                            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0d7de")),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#3a4a63")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 3),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                            ("TOPPADDING", (0, 0), (-1, -1), 3),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ]
                    )
                )
                story.append(KeepTogether([table]) if len(rows) <= 2 else table)
        story.append(Spacer(1, 6))

    document.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    data = buffer.getvalue()
    warnings = [note] if note else []
    return ExportArtifact(
        format="pdf",
        content=data,
        file_name=f"{_safe_name(title)}.pdf",
        media_type="application/pdf",
        sha256=_sha256(data),
        watermark=watermark,
        font_mode=font_mode,
        font_embedded=embedded,
        warnings=warnings,
    )


def export_document(
    export_format: str, content: dict[str, Any], *, watermark: str, title: str
) -> ExportArtifact:
    fmt = (export_format or "").lower().strip()
    if fmt not in SUPPORTED_FORMATS:
        raise ExportError(f"不支持的导出格式: {export_format}（可选 docx/xlsx/pdf）")
    if fmt == "docx":
        return export_docx(content, watermark=watermark, title=title)
    if fmt == "xlsx":
        return export_xlsx(content, watermark=watermark, title=title)
    return export_pdf(content, watermark=watermark, title=title)


__all__ = [
    "ExportArtifact",
    "ExportError",
    "PdfFontUnavailable",
    "SUPPORTED_FORMATS",
    "export_document",
    "export_docx",
    "export_pdf",
    "export_xlsx",
    "register_pdf_font",
]
