# 第七阶段验收记录：人工复核、报告与运营闭环

- 验收日期：2026-12-15
- 执行环境：Linux；SQLite `var/dev.db`；memory 图后端；无 Docker / Java / PostgreSQL / Neo4j；
  未接公网大模型；Python 3.13 venv；Node 22。
- 结论：**功能通过**；全量测试 **180 passed, 6 skipped**（跳过均为 Neo4j 集成用例）；
  PDF 中文可正常显示与检索，但字体未嵌入，已在导出记录中明确标注。

## 1. 交付范围

| 需求 | 实现 | 验收方式 |
|---|---|---|
| 复核工作台筛选 | `GET /v1/projects/{id}/review/items` 支持环节/风险/复核状态/融合状态/关键词/运行 | API 集成测试 + 浏览器 |
| 详情原文与依据 | `GET /v1/review/items/{id}` 聚合条款正文、page/bbox/paragraph、规则快照、模型 Finding、推理链、引用校验、复核历史 | 集成测试断言原文、坐标、规则依据、trace、citation |
| 确认/误报/补充/批量 | `POST /review/items/{id}/actions`、`POST /projects/{id}/review/batch` | 单元 + 集成测试 |
| 复核留痕 | `review_records`（操作人/时间/意见/from→to）、`review_batches`、`audit_logs` | 历史接口断言 4 条记录、顺序与状态 |
| 三种报告模板 | `finding-report.yaml`、`audit-working-paper.yaml`、`risk-list.yaml` | 模板加载测试 + API 列表 |
| 变量绑定与快照 | `report_versions.content/findings_snapshot/context/digest` | 生成后断言变量、行数据、SHA-256 |
| 报告复核与审批 | `submit-review → review → approve`，驳回必填意见 | 状态机单元测试 + API |
| 未复核/未审批禁止导出 | `REPORT_NOT_APPROVED`、`REPORT_FINDINGS_NOT_REVIEWED`、`REPORT_VERSION_TAMPERED` | API 409 断言 |
| Word/Excel/PDF 导出 | `compliance_operations.exporters` | 三格式落盘、下载、sha256 比对 |
| 水印与指纹 | 页眉/页脚水印、PDF 斜向水印、`report_exports.sha256` | 读取 docx/xlsx 页眉、PDF 文本断言 |
| 报告版本对比 | `GET /reports/{id}/compare` 新增/移除/字段级结论变化 | 复核后重新生成，断言 changed=4 |
| 报告台账 | `GET /projects/{id}/reports` | 三个模板各一条 |
| 运营统计 | `GET /projects/{id}/operations/stats` | 断言 total/ruleHits/误报率/分布/一致性/引用 |
| 误报回流规则 | `ruleFeedback` 按 `ruleFindingIds` 归属 | 误报关联规则命中 1、误报 1 |
| 前端三页 | `/review`、`/reports`、`/operations` | `npm run build` + 浏览器实测 |
| 跨租户 | 全部资源仓储强制 tenant | 复核/报告/统计/下载均 404 |

## 2. 数据模型与迁移

`0007_review_reports`：

- 新表：`review_batches`、`review_records`、`reports`、`report_versions`、
  `report_approvals`、`report_exports`；
- `fused_findings` 新增：`review_decision`、`review_note`、`reviewed_by`、
  `reviewed_at`、`review_batch_id`；
- 数据迁移：`review_status` 的 `APPROVED/REJECTED` 映射为
  `CONFIRMED/FALSE_POSITIVE`，`NOT_REQUIRED/PENDING` 保持不变。

SQLite 执行：

```bash
DATABASE_URL=sqlite:///./var/dev.db .venv/bin/alembic upgrade head
```

PostgreSQL 离线 DDL：

```bash
DATABASE_URL=postgresql+psycopg://user:pass@localhost/db \
  .venv/bin/alembic upgrade head --sql
```

## 3. 测试结果

```text
.venv/bin/python -m pytest -q
180 passed, 6 skipped, 2 warnings in 67.44s
```

跳过原因（均为环境限制，不代表已验证）：

- `tests/integration/test_neo4j_graph.py` 6 个用例：未设置 `NEO4J_TEST_URI`；
  本机无 Docker、无 Java，无法启动 Neo4j 5。

新增测试覆盖：

- `tests/unit/test_review_reports.py`
  - 复核状态流转：确认 → 补充说明 → 误报 → 重新打开，历史 4 条；
  - 误报/补充说明必须填写意见，未确认疑点不能重新打开；
  - 批量复核对跨租户目标跳过，不修改他人数据；
  - 模板声明式校验（缺字段、空表格列被拒绝）；
  - 报告生成/快照/变量绑定/版本对比；
  - 报告状态机与两级导出门槛；
  - 三格式导出、指纹、PDF 字体模式诚实返回；
  - 统计口径与误报回流规则。
- `tests/integration/test_review_reports_api.py`
  - 真实上传样例 PDF → 6 条规则 → 双引擎筛查 → 7 条融合结论；
  - 复核筛选/详情/确认/误报/批量/历史；
  - 三模板报告生成、审批、未审批与快照过期导出拒绝；
  - Word/Excel/PDF 导出、下载、SHA-256 一致；
  - PDF 中文文本提取、DOCX/XLSX 页眉水印；
  - 版本对比、报告台账、统计、跨租户 404。

## 4. 端到端实测（`var/e2e_stage7.py`）

真实启动 API + Worker + Vite 后执行，关键输出：

```text
document: SUCCEEDED clauses 20
rules: 6
facts imported: 9
dual run: 6eba977c-... COMPLETED
review items: 7 (1 PENDING)
detail: clauses 1 resolved 1 ruleFindings 1 traces 1 citationChecks 2
original text sample: 第六条 page 2 content= 第六条 投标人应当具备与招标项目相适应的资质...
templates: audit.working-paper / audit.finding-list / audit.risk-list
reports: 3 × DRAFT v1 / 7 findings
export before approval: 409 REPORT_NOT_APPROVED
report review: 200 REVIEWED
report approve: 200 APPROVED
export with stale snapshot: 409 REPORT_FINDINGS_NOT_REVIEWED
confirm: 200 PENDING → CONFIRMED
false positive: 200 FALSE_POSITIVE
batch: 200 2 / 2
regenerate: 200 version 2 status DRAFT
compare: {'added': 0, 'removed': 0, 'changed': 4} contentChanged True
submit-review: PENDING_REVIEW
review: REVIEWED
approve: APPROVED
export: docx SUCCEEDED 40168 bytes sha256 f8addf76...
export: xlsx SUCCEEDED 7392 bytes sha256 ca8a57ec...
export: pdf SUCCEEDED 7986 bytes sha256 144d2378... fontMode cid:STSong-Light
stats totals: findings=7 ruleHits=6 reviewed=4 confirmed=3 falsePositives=1
             falsePositiveRate=0.25 consistencyRate=0.7143
rule feedback: AUDIT-CONTRACT-SIGN-004 hits=1 falsePositives=1
```

导出文件落盘于 `var/e2e-stage7/`（不进入 ZIP）：

- PDF：PyMuPDF 提取中文 1,755 字符，包含「疑点」「内部资料」；首页渲染截图确认无乱码；
- DOCX：页眉水印「内部资料 · 租户 … · 报告 … v2」，3 张表格；
- XLSX：页眉水印一致，活动工作表「报告」范围 A1:K31；
- 三个文件的下载内容 SHA-256 与 `report_exports.sha256` 完全一致。

## 5. PDF 中文字体说明

本机中文字体只有 Noto Sans/Serif CJK 的 TTC（CFF 轮廓），reportlab `TTFont` 不支持 CFF，
因此回退到 `UnicodeCIDFont('STSong-Light')`：

- 导出记录：`fontMode=cid:STSong-Light`、`fontEmbedded=false`；
- PDF 文本层中文可检索，Chrome/PyMuPDF 渲染正常；
- 显示依赖阅读器的 Adobe-GB1 字体替换，不宣称“字体已嵌入”；
- 如提供可嵌入 TTF，可设置 `PDF_CJK_FONT=/path/font.ttf` 自动切换为嵌入模式；
- 若连 CID 字体也不可用，导出返回 `503 REPORT_PDF_FONT_UNAVAILABLE` 并写
  `status=UNAVAILABLE` 记录，不生成伪成功文件。

## 6. 前端验证

```text
cd apps/web && npm run build
vue-tsc --noEmit && vite build  → 通过
```

浏览器实测：

- `/review`：标题、项目选择、环节/风险/复核状态/融合状态筛选、7 行疑点表、批量复核区；
- `/reports`：模板下拉包含三个模板，生成草稿成功，台账出现记录，详情抽屉展示
  「报告正文预览」「版本与快照」与导出按钮；
- `/operations`：六张统计卡、分布表、高发主体、误报回流规则表、口径说明均渲染。

## 7. 已知限制

1. PDF 中文未嵌入（见第 5 节）。
2. 报告正文为结构化内容，复杂版式需按客户模板扩展。
3. 统计默认单次运行，跨运行趋势未聚合。
4. 复核对象为融合结论；未进入融合的单规则 Finding 不在复核工作台。
5. 复核结论变化后需重新生成报告版本，旧版本冻结不自动更新。
6. Neo4j 集成用例因无 Docker/Java 跳过，图库真实读写未在本环境验证。

## 8. 复现命令

```bash
cd compliance-kg
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory \
MEMORY_GRAPH_PATH=var/memory-graph.json OBJECT_STORE_BACKEND=local \
  .venv/bin/uvicorn app.main:app --app-dir apps/api --host 0.0.0.0 --port 8000

DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory \
MEMORY_GRAPH_PATH=var/memory-graph.json OBJECT_STORE_BACKEND=local \
  .venv/bin/python -m worker.main --max-jobs 200 --poll-interval 1

cd apps/web && npm run dev -- --host 0.0.0.0
cd ../.. && .venv/bin/python var/e2e_stage7.py
.venv/bin/python -m pytest -q
```
