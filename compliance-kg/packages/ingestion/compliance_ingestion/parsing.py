"""文档解析：PDF（PyMuPDF，保留页码与 bbox）与 DOCX（python-docx，保留段落序号）。

统一产出 ParsedDocument：
- text：全文纯文本，作为条款切分的唯一输入；
- spans：行级片段（页码 + bbox + 字符区间），用于把条款反查回原文位置。

坐标可信度：
- PDF：page 从 1 开始，bbox 为行级 [x0, y0, x1, y1]（PDF 点坐标）；
- DOCX：无分页信息，page 固定为 1，bbox 为 None，另给 paragraph（段落序号），
  前端会据此提示"DOCX 仅定位到段落"。这一限制写入 warnings，不假装有精确坐标。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED_EXTENSIONS = {".pdf", ".docx"}


class ParseError(Exception):
    """解析失败（进入异常队列，可重试）。"""


@dataclass(frozen=True)
class TextSpan:
    page: int
    text: str
    start: int
    end: int
    bbox: tuple[float, float, float, float] | None = None
    paragraph: int | None = None


@dataclass
class ParsedDocument:
    text: str
    spans: list[TextSpan]
    page_count: int
    parser: str
    warnings: list[str] = field(default_factory=list)

    def locate(self, start: int, end: int) -> tuple[int | None, list[float] | None]:
        """把字符区间映射回 (页码, 包围盒)。取所有重叠片段的并集。"""
        page: int | None = None
        box: list[float] | None = None
        for span in self.spans:
            if span.start >= end or span.end <= start:
                continue
            if span.bbox is None:
                if page is None:
                    page = span.page
                continue
            if page is None:
                page = span.page
            if box is None:
                box = list(span.bbox)
            else:
                box = [
                    min(box[0], span.bbox[0]),
                    min(box[1], span.bbox[1]),
                    max(box[2], span.bbox[2]),
                    max(box[3], span.bbox[3]),
                ]
        return page, box

    def locate_paragraph(self, start: int, end: int) -> int | None:
        """把字符区间映射回 DOCX 段落序号（1 起）；PDF 返回 None。"""
        for span in self.spans:
            if span.paragraph is None:
                continue
            if span.start >= end or span.end <= start:
                continue
            return span.paragraph
        return None

    @property
    def paragraph_count(self) -> int:
        """DOCX 段落总数（1 起）；PDF 为 0。"""
        values = [span.paragraph for span in self.spans if span.paragraph]
        return max(values) if values else 0


def detect_kind(filename: str, mime_type: str | None = None) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in SUPPORTED_EXTENSIONS:
        return suffix.lstrip(".")
    if mime_type:
        if "pdf" in mime_type:
            return "pdf"
        if "wordprocessingml" in mime_type or "msword" in mime_type:
            return "docx"
    raise ParseError(f"不支持的文件类型: {filename}（当前支持 PDF / DOCX）")


def parse_document(data: bytes, filename: str, mime_type: str | None = None) -> ParsedDocument:
    kind = detect_kind(filename, mime_type)
    if not data:
        raise ParseError("文件内容为空")
    if kind == "pdf":
        return _parse_pdf(data)
    return _parse_docx(data)


def _parse_pdf(data: bytes) -> ParsedDocument:
    try:
        import fitz  # PyMuPDF
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise ParseError("缺少 PyMuPDF 依赖，无法解析 PDF") from exc

    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ParseError(f"PDF 打开失败: {type(exc).__name__}: {exc}") from exc

    if doc.needs_pass:
        doc.close()
        raise ParseError("PDF 已加密，需要密码，本阶段不支持")

    spans: list[TextSpan] = []
    parts: list[str] = []
    cursor = 0
    warnings: list[str] = []

    for page_no, page in enumerate(doc, start=1):
        try:
            page_dict = page.get_text("dict")
        except Exception as exc:
            raise ParseError(f"第 {page_no} 页文本提取失败: {exc}") from exc
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                text = "".join(span.get("text", "") for span in line.get("spans", []))
                if not text.strip():
                    continue
                bbox = tuple(float(v) for v in line.get("bbox", ()))
                bbox_value = bbox if len(bbox) == 4 else None
                start = cursor
                parts.append(text)
                cursor += len(text)
                spans.append(
                    TextSpan(page=page_no, text=text, start=start, end=cursor, bbox=bbox_value)
                )
                parts.append("\n")
                cursor += 1

    page_count = doc.page_count
    doc.close()

    text = "".join(parts)
    if not text.strip():
        raise ParseError("PDF 未提取到文本（可能是扫描件，需 OCR，本阶段未实现）")
    if not any(span.bbox for span in spans):
        warnings.append("PDF 未返回任何行级坐标，条款坐标不可用")
    return ParsedDocument(
        text=text, spans=spans, page_count=page_count, parser="pymupdf", warnings=warnings
    )


def _parse_docx(data: bytes) -> ParsedDocument:
    try:
        import docx
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise ParseError("缺少 python-docx 依赖，无法解析 DOCX") from exc

    import io

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ParseError(f"DOCX 打开失败: {type(exc).__name__}: {exc}") from exc

    spans: list[TextSpan] = []
    parts: list[str] = []
    cursor = 0
    warnings: list[str] = [
        "DOCX 无分页信息：条款坐标仅精确到段落序号，bbox 不可用"
    ]

    def _append(text: str, paragraph: int | None) -> None:
        nonlocal cursor
        start = cursor
        parts.append(text)
        cursor += len(text)
        spans.append(
            TextSpan(page=1, text=text, start=start, end=cursor, paragraph=paragraph)
        )
        parts.append("\n")
        cursor += 1

    for index, paragraph in enumerate(document.paragraphs, start=1):
        text = paragraph.text.strip()
        if text:
            _append(text, index)

    for table_index, table in enumerate(document.tables, start=1):
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                _append(" | ".join(cells), None)
                warnings.append(f"表格 {table_index} 已按行拼接为文本，单元格坐标不可用")

    text = "".join(parts)
    if not text.strip():
        raise ParseError("DOCX 未提取到文本")
    page_count = 1
    return ParsedDocument(
        text=text, spans=spans, page_count=page_count, parser="python-docx", warnings=warnings
    )
