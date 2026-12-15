"""文档接入与解析包：对象存储、PDF/DOCX 解析、条款切分。"""

from compliance_ingestion.clause_split import ClauseNode, build_rows, split_clauses
from compliance_ingestion.objectstore import (
    LocalObjectStore,
    MinioObjectStore,
    ObjectStore,
    ObjectStoreError,
    StoredObject,
    build_object_store,
    build_storage_key,
)
from compliance_ingestion.parsing import (
    SUPPORTED_EXTENSIONS,
    ParseError,
    ParsedDocument,
    TextSpan,
    detect_kind,
    parse_document,
)

__all__ = [
    "SUPPORTED_EXTENSIONS",
    "ClauseNode",
    "LocalObjectStore",
    "MinioObjectStore",
    "ObjectStore",
    "ObjectStoreError",
    "ParseError",
    "ParsedDocument",
    "StoredObject",
    "TextSpan",
    "build_object_store",
    "build_rows",
    "build_storage_key",
    "detect_kind",
    "parse_document",
    "split_clauses",
]
