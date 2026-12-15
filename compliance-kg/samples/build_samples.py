"""生成演示用样例文件（PDF / DOCX，v1 与 v2）。

样例内容为**自拟虚构**的《工程采购管理办法（样例）》，仅用于端到端演示解析、条款切分
与第四阶段的版本比对，不对应任何真实法规或企业制度。

v2 在 v1 基础上覆盖五种差异：
- 修改：第五条 投标保证金比例（2% → 1.5%）
- 拆分：第七条 拆为 第七条 + 第七条之一
- 废止：删除 第八条
- 合并：第十一条 + 第十二条 合并为 第十一条
- 新增：第十四条 档案保存

用法：
    python samples/build_samples.py
"""

from __future__ import annotations

from pathlib import Path

SAMPLE_LINES: list[str] = [
    "工程采购管理办法（样例）",
    "本文档为演示样例，内容为虚构，仅用于验证解析与条款切分，不具备任何法规效力。",
    "第一章 总则",
    "第一条 为规范华越新能源有限公司工程采购行为，依据《中华人民共和国招标投标法》及《工程建设项目施工招标投标办法》，制定本办法。",
    "第二条 本办法适用于本公司及其所属单位开展的工程、服务、货物采购活动。",
    "第三条 采购活动应当遵循公开、公平、公正和诚实信用原则，不得规避招标。",
    "第二章 采购程序",
    "第一节 招标",
    "第四条 单项合同估算价达到1200万元的工程采购项目，应当采用公开招标方式。",
    "（一）招标人应当在指定媒介发布招标公告，公告期限不得少于5个工作日。",
    "（二）招标公告中应当载明投标人资格条件、评标办法和投标保证金金额。",
    "第五条 投标保证金不得超过招标项目估算价的2%，即24万元。",
    "第六条 投标人应当具备与招标项目相适应的资质，资质证书有效期应覆盖投标截止日2026年3月15日。",
    "第二节 评标与定标",
    "第七条 评标委员会由5名以上单数成员组成，其中技术经济专家不得少于成员总数的三分之二。",
    "第八条 禁止评标委员会成员私下接触投标人，严禁泄露评标情况。",
    "第九条 中标人确定后，招标人应当在3个工作日内发出中标通知书，并同时通知未中标人。",
    "第三章 合同与支付",
    "第十条 招标人和中标人应当自中标通知书发出之日起30日内，按照招标文件和中标人的投标文件订立书面合同。",
    "第十一条 合同履行完毕后，采购人应当组织验收；验收不合格的，不得支付尾款。",
    "第十二条 付款应当按照合同约定执行，任何部门不得擅自变更付款条件。",
    "第十三条 本办法自2026年1月1日起施行，由采购管理部负责解释。",
]

V2_LINES: list[str] = [
    "工程采购管理办法（样例）",
    "本文档为演示样例，内容为虚构，仅用于验证解析与条款切分，不具备任何法规效力。",
    "第一章 总则",
    "第一条 为规范华越新能源有限公司工程采购行为，依据《中华人民共和国招标投标法》及《工程建设项目施工招标投标办法》，制定本办法。",
    "第二条 本办法适用于本公司及其所属单位开展的工程、服务、货物采购活动。",
    "第三条 采购活动应当遵循公开、公平、公正和诚实信用原则，不得规避招标。",
    "第二章 采购程序",
    "第一节 招标",
    "第四条 单项合同估算价达到1200万元的工程采购项目，应当采用公开招标方式。",
    "（一）招标人应当在指定媒介发布招标公告，公告期限不得少于5个工作日。",
    "（二）招标公告中应当载明投标人资格条件、评标办法和投标保证金金额。",
    "第五条 投标保证金不得超过招标项目估算价的1.5%，即18万元。",
    "第六条 投标人应当具备与招标项目相适应的资质，资质证书有效期应覆盖投标截止日2026年3月15日。",
    "第二节 评标与定标",
    "第七条 评标委员会由5名以上单数成员组成。",
    "第七条之一 评标委员会中的技术经济专家不得少于成员总数的三分之二，且不得与投标人存在利害关系。",
    "第九条 中标人确定后，招标人应当在3个工作日内发出中标通知书，并同时通知未中标人。",
    "第三章 合同与支付",
    "第十条 招标人和中标人应当自中标通知书发出之日起30日内，按照招标文件和中标人的投标文件订立书面合同。",
    "第十一条 合同履行完毕后，采购人应当组织验收；验收不合格的，不得支付尾款。付款应当按照合同约定执行，任何部门不得擅自变更付款条件。",
    "第十三条 本办法自2026年1月1日起施行，由采购管理部负责解释。",
    "第十四条 采购文件、投标文件、评标报告和合同文本应当自采购活动结束之日起保存十五年备查。",
]

OUT_DIR = Path(__file__).resolve().parent


def build_docx(lines: list[str], path: Path) -> None:
    import docx

    document = docx.Document()
    for index, line in enumerate(lines):
        if index == 0:
            document.add_heading(line, level=1)
        else:
            document.add_paragraph(line)
    document.save(path)


def build_pdf(lines: list[str], path: Path) -> None:
    import fitz

    font = fitz.Font("china-s")
    fontsize = 11
    line_height = 20
    margin = 56
    # 第二章起另起一页：让页码映射在演示中可见（同一条款树可跨页）
    page_break_before = {"第二章 采购程序"}
    doc = fitz.open()
    page = doc.new_page()
    writer = fitz.TextWriter(page.rect)
    y = margin + fontsize

    for index, line in enumerate(lines):
        if line in page_break_before or y > page.rect.height - margin:
            writer.write_text(page)
            page = doc.new_page()
            writer = fitz.TextWriter(page.rect)
            y = margin + fontsize
        if index == 0:
            writer.append((margin, y), line, font=font, fontsize=16)
            y += 12
        else:
            # 简单换行：按 38 字切分，保证每行都能被 PDF 解析成独立行
            for chunk_start in range(0, len(line), 38):
                chunk = line[chunk_start : chunk_start + 38]
                writer.append((margin, y), chunk, font=font, fontsize=fontsize)
                y += line_height
            continue
        y += line_height

    writer.write_text(page)
    doc.subset_fonts()
    doc.save(path, garbage=3, deflate=True)
    doc.close()


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    targets = [
        (SAMPLE_LINES, "工程采购管理办法-样例"),
        (V2_LINES, "工程采购管理办法-样例-v2"),
    ]
    for lines, stem in targets:
        docx_path = OUT_DIR / f"{stem}.docx"
        pdf_path = OUT_DIR / f"{stem}.pdf"
        build_docx(lines, docx_path)
        build_pdf(lines, pdf_path)
        print(f"已生成: {docx_path} ({docx_path.stat().st_size} 字节)")
        print(f"已生成: {pdf_path} ({pdf_path.stat().st_size} 字节)")


if __name__ == "__main__":
    main()
