"""引用校验单元测试：存在性、引文一致性、PDF 页码/bbox 与 DOCX 段落索引。"""

from __future__ import annotations

import uuid

import pytest

from compliance_core.models import Clause, Document, DocumentVersion, Project, Tenant
from compliance_retrieval.citation import CitationValidator, summarize_checks


def _seed(session, *, project_code: str = "P1", docx: bool = False):
    tenant = Tenant(slug=f"t-{uuid.uuid4().hex[:8]}", name="引用校验租户")
    session.add(tenant)
    session.flush()
    project = Project(
        tenant_id=tenant.id, name=f"项目-{project_code}", code=project_code, domain_pack_id="audit"
    )
    session.add(project)
    session.flush()
    document = Document(
        tenant_id=tenant.id,
        project_id=project.id,
        title="工程采购管理办法",
        doc_type="REGULATION",
    )
    session.add(document)
    session.flush()
    version = DocumentVersion(
        tenant_id=tenant.id,
        document_id=document.id,
        version_no=1,
        sha256=uuid.uuid4().hex,
        size_bytes=10,
        mime_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if docx
            else "application/pdf"
        ),
        original_filename="工程采购管理办法.docx" if docx else "工程采购管理办法.pdf",
        storage_key=f"objects/{uuid.uuid4().hex}",
        parse_status="SUCCEEDED",
        page_count=1 if docx else 5,
        paragraph_count=20 if docx else None,
        clause_count=1,
        parser="python-docx" if docx else "pymupdf",
    )
    session.add(version)
    session.flush()
    clause = Clause(
        tenant_id=tenant.id,
        document_id=document.id,
        version_id=version.id,
        level=2,
        clause_type="ARTICLE",
        clause_no="第五条",
        title=None,
        content="第五条 投标保证金不得超过控制价的百分之二。",
        path="0",
        ordinal=0,
        page=1 if docx else 2,
        bbox=None if docx else [10.0, 20.0, 300.0, 60.0],
        paragraph_index=3 if docx else None,
        char_start=0,
        char_end=24,
    )
    session.add(clause)
    session.flush()
    return tenant, project, document, version, clause


@pytest.fixture()
def seeded(session):
    return _seed(session)


def _validator(session, tenant, project, *, resolver=True):
    return CitationValidator(
        session,
        tenant_id=tenant.id,
        project_id=project.id,
        page_size_resolver=(lambda version, page: (595.0, 842.0)) if resolver else None,
    )


def _pdf_evidence(clause, **overrides):
    data = {
        "type": "clause",
        "clauseId": clause.id,
        "clauseNo": clause.clause_no,
        "versionNo": 1,
        "page": 2,
        "bbox": [10.0, 20.0, 300.0, 60.0],
        "quote": "投标保证金不得超过控制价的百分之二",
    }
    data.update(overrides)
    return data


def test_valid_pdf_evidence_is_accepted(session, seeded):
    tenant, project, _document, _version, clause = seeded
    result = _validator(session, tenant, project).validate_evidence(_pdf_evidence(clause))
    assert result.accepted is True
    assert result.existence_ok and result.consistency_ok and result.coordinate_ok
    assert result.issues == []


def test_fabricated_clause_is_rejected(session, seeded):
    tenant, project, _document, _version, clause = seeded
    result = _validator(session, tenant, project).validate_evidence(
        _pdf_evidence(clause, clauseId=str(uuid.uuid4()))
    )
    assert result.accepted is False
    assert not result.existence_ok
    assert {issue.code for issue in result.issues} == {"CLAUSE_NOT_FOUND"}


def test_version_mismatch_is_rejected(session, seeded):
    tenant, project, _document, _version, clause = seeded
    result = _validator(session, tenant, project).validate_evidence(
        _pdf_evidence(clause, versionNo=2)
    )
    assert result.accepted is False
    assert {issue.code for issue in result.issues} == {"CLAUSE_VERSION_MISMATCH"}


def test_quote_mismatch_is_rejected(session, seeded):
    tenant, project, _document, _version, clause = seeded
    result = _validator(session, tenant, project).validate_evidence(
        _pdf_evidence(clause, quote="这条引文在原文中不存在")
    )
    assert result.accepted is False
    assert result.existence_ok is True
    assert result.consistency_ok is False
    assert {issue.code for issue in result.issues} == {"QUOTE_MISMATCH"}


def test_page_out_of_range_is_rejected(session, seeded):
    tenant, project, _document, _version, clause = seeded
    result = _validator(session, tenant, project).validate_evidence(
        _pdf_evidence(clause, page=99)
    )
    assert result.accepted is False
    assert "PAGE_OUT_OF_RANGE" in {issue.code for issue in result.issues}


def test_bbox_out_of_page_is_rejected(session, seeded):
    tenant, project, _document, _version, clause = seeded
    result = _validator(session, tenant, project).validate_evidence(
        _pdf_evidence(clause, bbox=[10.0, 20.0, 5000.0, 5000.0])
    )
    assert result.accepted is False
    assert "BBOX_OUT_OF_PAGE" in {issue.code for issue in result.issues}


def test_bbox_structure_invalid_is_rejected(session, seeded):
    tenant, project, _document, _version, clause = seeded
    result = _validator(session, tenant, project).validate_evidence(
        _pdf_evidence(clause, bbox=[10.0, 20.0, 10.0, 5.0])
    )
    assert result.accepted is False
    assert "BBOX_INVALID" in {issue.code for issue in result.issues}


def test_clause_out_of_project_is_rejected(session):
    tenant, _project, _document, _version, clause = _seed(session, project_code="P1")
    _other_tenant, other_project, _d, _v, _c = _seed(session, project_code="P2")
    result = _validator(session, tenant, other_project).validate_evidence(
        _pdf_evidence(clause)
    )
    assert result.accepted is False
    assert "CLAUSE_OUT_OF_PROJECT" in {issue.code for issue in result.issues}


def test_docx_paragraph_index_is_validated(session):
    tenant, project, _document, _version, clause = _seed(session, docx=True)
    validator = _validator(session, tenant, project)
    base = {
        "type": "clause",
        "clauseId": clause.id,
        "clauseNo": clause.clause_no,
        "versionNo": 1,
        "paragraphIndex": 3,
        "quote": "投标保证金不得超过控制价的百分之二",
    }
    accepted = validator.validate_evidence(base)
    assert accepted.accepted is True, accepted.issues

    out_of_range = validator.validate_evidence({**base, "paragraphIndex": 99})
    assert out_of_range.accepted is False
    assert "DOCX_PARAGRAPH_OUT_OF_RANGE" in {
        issue.code for issue in out_of_range.issues
    }

    mismatch = validator.validate_evidence({**base, "paragraphIndex": 7})
    assert mismatch.accepted is False
    assert "DOCX_PARAGRAPH_MISMATCH" in {issue.code for issue in mismatch.issues}

    with_bbox = validator.validate_evidence({**base, "bbox": [0, 0, 10, 10]})
    assert with_bbox.accepted is False
    assert "BBOX_UNEXPECTED_FOR_DOCX" in {issue.code for issue in with_bbox.issues}


def test_summary_reports_partial_and_rejected(session, seeded):
    tenant, project, _document, _version, clause = seeded
    validator = _validator(session, tenant, project)
    accepted = validator.validate_evidence(_pdf_evidence(clause))
    rejected = validator.validate_evidence(_pdf_evidence(clause, quote="不存在"))
    partial = summarize_checks([accepted, rejected])
    assert partial["status"] == "PARTIAL"
    assert partial["total"] == 2
    assert partial["accepted"] == 1
    assert partial["byCode"] == {"QUOTE_MISMATCH": 1}
    assert summarize_checks([])["status"] == "UNCHECKED"
    assert summarize_checks([rejected])["status"] == "REJECTED"
