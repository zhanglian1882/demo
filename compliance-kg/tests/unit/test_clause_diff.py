"""条款比对单元测试：五种差异类型、相似度锚定、人工确认标记。"""

from __future__ import annotations

from compliance_changes.diff import (
    ClauseSnapshot,
    compute_diffs,
    similarity,
    summarize,
)


def _clause(no: str, content: str, ordinal: int) -> ClauseSnapshot:
    return ClauseSnapshot(
        clause_id=f"id-{no}-{ordinal}",
        clause_no=no,
        clause_type="ARTICLE",
        level=2,
        title=None,
        content=f"{no} {content}",
        ordinal=ordinal,
    )


def test_unchanged_clause_is_not_reported():
    old = [_clause("第一条", "为了规范采购行为，制定本办法。", 0)]
    new = [_clause("第一条", "为了规范采购行为，制定本办法。", 0)]
    assert compute_diffs(old, new) == []


def test_modified_clause_by_same_clause_no():
    old = [_clause("第五条", "投标保证金不得超过估算价的2%，即24万元。", 0)]
    new = [_clause("第五条", "投标保证金不得超过估算价的1.5%，即18万元。", 0)]
    diffs = compute_diffs(old, new)
    assert len(diffs) == 1
    assert diffs[0].change_type == "MODIFIED"
    assert diffs[0].needs_review is False
    assert diffs[0].similarity > 0.8
    assert diffs[0].detail["method"] == "same_clause_no"


def test_added_and_repealed_clauses():
    old = [
        _clause("第一条", "总则内容保持不变。", 0),
        _clause("第八条", "禁止评标委员会成员私下接触投标人，严禁泄露评标情况。", 1),
    ]
    new = [
        _clause("第一条", "总则内容保持不变。", 0),
        _clause("第十四条", "采购文件、投标文件与合同文本保存十五年备查。", 1),
    ]
    diffs = compute_diffs(old, new)
    types = {item.change_type for item in diffs}
    assert types == {"ADDED", "REPEALED"}
    added = next(item for item in diffs if item.change_type == "ADDED")
    repealed = next(item for item in diffs if item.change_type == "REPEALED")
    assert added.clause_no == "第十四条"
    assert repealed.clause_no == "第八条"
    assert added.needs_review is False and repealed.needs_review is False


def test_split_clause_requires_review():
    old = [
        _clause(
            "第七条",
            "评标委员会由5名以上单数成员组成，其中技术经济专家不得少于成员总数的三分之二。",
            0,
        )
    ]
    new = [
        _clause("第七条", "评标委员会由5名以上单数成员组成。", 0),
        _clause(
            "第七条之一",
            "评标委员会中的技术经济专家不得少于成员总数的三分之二，且不得与投标人存在利害关系。",
            1,
        ),
    ]
    diffs = compute_diffs(old, new)
    assert len(diffs) == 1
    diff = diffs[0]
    assert diff.change_type == "SPLIT"
    assert diff.needs_review is True
    assert [item.clause_no for item in diff.to_clauses] == ["第七条", "第七条之一"]


def test_merge_clause_requires_review():
    old = [
        _clause("第十一条", "合同履行完毕后，采购人应当组织验收；验收不合格的，不得支付尾款。", 0),
        _clause("第十二条", "付款应当按照合同约定执行，任何部门不得擅自变更付款条件。", 1),
    ]
    new = [
        _clause(
            "第十一条",
            "合同履行完毕后，采购人应当组织验收；验收不合格的，不得支付尾款。"
            "付款应当按照合同约定执行，任何部门不得擅自变更付款条件。",
            0,
        )
    ]
    diffs = compute_diffs(old, new)
    assert len(diffs) == 1
    diff = diffs[0]
    assert diff.change_type == "MERGED"
    assert diff.needs_review is True
    assert [item.clause_no for item in diff.from_clauses] == ["第十一条", "第十二条"]


def test_similarity_anchor_for_renumbered_clause():
    old = [_clause("第九条", "中标人确定后，招标人应当在3个工作日内发出中标通知书。", 0)]
    new = [_clause("第十条", "中标人确定后，招标人应当在3个工作日内发出中标通知书。", 0)]
    diffs = compute_diffs(old, new)
    assert len(diffs) == 1
    assert diffs[0].change_type == "MODIFIED"
    assert diffs[0].needs_review is True
    assert diffs[0].detail["method"] == "similarity_anchor"


def test_summary_counts_and_similarity_helper():
    old = [
        _clause("第一条", "总则内容保持不变。", 0),
        _clause("第八条", "禁止评标委员会成员私下接触投标人，严禁泄露评标情况。", 1),
    ]
    new = [
        _clause("第一条", "总则内容保持不变。", 0),
        _clause("第十四条", "采购文件、投标文件与合同文本保存十五年备查。", 1),
    ]
    summary = summarize(compute_diffs(old, new))
    assert summary == {
        "added": 1,
        "modified": 0,
        "repealed": 1,
        "split": 0,
        "merged": 0,
        "total": 2,
        "needsReview": 0,
    }
    assert similarity("abc", "abc") == 1.0
    assert similarity("", "") == 1.0
    assert similarity("abc", "") == 0.0
