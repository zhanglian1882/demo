# 第二阶段验收记录（文档 → 图谱最小闭环）

日期：2026-12-15
环境：Linux / Python 3.13.5 / Node 22.23.4；**无 Docker、无 Java、无可用 PostgreSQL 与 Neo4j 服务**
本记录只写实际执行到的结果；未执行项直接标注"未验证"。

## 1. 交付物

| 交付物 | 路径 | 状态 |
|---|---|---|
| 文档/版本/条款/实体/三元组模型与迁移 | `packages/core/compliance_core/models/{document,clause}.py`、`infra/migrations/versions/0002_documents_clauses.py` | 已实现，SQLite 实跑通过，PG 离线 DDL 通过 |
| 对象存储适配 | `packages/ingestion/compliance_ingestion/objectstore.py` | 本地文件系统（默认）已跑通；MinIO 实现已写但**未连服务验证** |
| PDF/DOCX 解析 | `packages/ingestion/compliance_ingestion/parsing.py` | 已实现，样例文件实测通过 |
| 条款切分 | `packages/ingestion/compliance_ingestion/clause_split.py` | 已实现，章/节/条/项 四级 + 物化路径 + 坐标映射 |
| 规则抽取与融合 | `packages/knowledge/compliance_knowledge/extraction.py` | 已实现，`rule:v1`；模型抽取仅留协议与 `NullModelExtractor` |
| 图谱投影与子图 | `packages/knowledge/compliance_knowledge/projection.py` | 已实现，memory 实跑通过；Neo4j **未连通验证** |
| 流水线 | `packages/ingestion/compliance_ingestion/pipeline.py` + `worker.handlers.ingestion.pipeline` | 已实现，Worker 实跑通过 |
| 文档/条款/子图 API | `apps/api/app/api/documents.py`、`apps/api/app/api/graph.py` | 已实现，curl 实测通过 |
| 前端 | `apps/web/src/views/DocumentsView.vue`、`GraphExplorerView.vue` | 已实现、构建通过、浏览器实测通过 |
| 样例 | `samples/工程采购管理办法-样例.{pdf,docx}` + `samples/build_samples.py` | 自拟虚构内容，PDF 32 KB / DOCX 37 KB |
| 测试 | `tests/unit/{test_clause_split,test_extraction}.py`、`tests/integration/{test_parsing_files,test_documents_api}.py` | 87 passed / 6 skipped |

## 2. 测试执行

```text
$ .venv/bin/python -m pytest -q
87 passed, 6 skipped, 2 warnings in 8.00s
```

跳过明细：`tests/integration/test_neo4j_graph.py` 的 6 个用例（连通性、节点读写、租户隔离、非法标签、
关系与子图、按版本清理），原因统一为：

```text
未检测到 NEO4J_TEST_URI：本次执行环境无 Docker、无 Java，无法启动 Neo4j 5 实例；
该用例需要真实图库，故跳过（不代表图库读写已验证）
```

第二阶段新增用例分布：

| 文件 | 覆盖点 |
|---|---|
| `tests/unit/test_clause_split.py` | 层级/编号识别、父子关系、物化路径、字符区间、bbox 映射、`第八条之一`、无标记退化 |
| `tests/unit/test_extraction.py` | 7 类实体、偏移回指原文、PDF 折行导致《…》含换行的清洗、主体前缀剥离、"本公司/本办法"不误判为实体、融合去重、模型抽取器不可用 |
| `tests/integration/test_parsing_files.py` | 样例 PDF（2 页 + bbox + 跨页条款）、样例 DOCX（段落序号、无 bbox）、不支持类型、损坏 PDF、空文件 |
| `tests/integration/test_documents_api.py` | 上传 202 → Worker → 条款树/条款详情/子图；重复上传 200；版本链与 SUPERSEDES；跨租户隔离（文档/条款/子图/图节点）；不支持类型 415；破损 PDF 失败入队 + 重试 |

## 3. 迁移验证

```text
$ DATABASE_URL=sqlite:////tmp/m2.db alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade 0001_initial -> 0002_documents_clauses
$ sqlite3 /tmp/m2.db ".tables"
alembic_version  audit_logs  clauses  document_versions  documents
entities         extracted_triples  jobs  projects  tenants  users

$ DATABASE_URL=postgresql+psycopg://... alembic upgrade head --sql | wc -l
239
```

**未在真实 PostgreSQL 实例上执行过 0002 迁移。**

## 4. 端到端实跑证据

服务：`DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory`（对象存储 local）

| 步骤 | 请求/动作 | 实际结果 |
|---|---|---|
| 上传 PDF | `POST /v1/projects/{id}/documents`（multipart） | `202`，`duplicate=false`，返回 `documentId/versionId/jobId` |
| 解析前查条款 | `GET /v1/documents/{id}/clauses` | `409 {"code":"DOCUMENT_NOT_PARSED"}` |
| Worker 解析 | `python -m worker.main --once` | 日志 `job succeeded`；`parseStatus=SUCCEEDED`、`pageCount=2`、`clauseCount=20`、`parser=pymupdf` |
| 条款树 | `GET /v1/documents/{id}/clauses` | 根节点 3 个（第一/二/三章），章下挂节/条，`bbox` 有值、`page` 覆盖 1 与 2 |
| 条款详情 | `GET /v1/clauses/{clauseId}` | 正文完整，实体含 `CLAUSE_REF/SUBJECT/REGULATION`，示例：`REGULATION=中华人民共和国招标投标法`、`SUBJECT=华越新能源有限公司` |
| 候选/融合三元组 | 同上 | 第一条：4 条融合三元组（`CITES_REGULATION` ×2、`MENTIONS_SUBJECT` 等），每条带 `evidence`（页码 + bbox + 引文） |
| 重复上传 | 同一 PDF 再传 | `200`，`duplicate=true`，`jobId=null`，任务总数不增加 |
| 追加版本 | 以 `documentId` 上传 DOCX | `202`，`versionNo=2`；版本链 `v2.supersedesVersionId = v1.id` |
| Worker 解析 v2 | `--once` | `parser=python-docx`、`clauseCount=20`、`entityCount=39`、`fusedTripleCount=39`；warning：DOCX 无分页信息 |
| 子图（depth=4） | `GET /v1/graph/documents/{id}/subgraph?depth=4` | `58` 节点 / `57` 关系：Document 2、Clause 20、Entity 36；关系 `CONTAINS 20 / MENTIONS 36 / SUPERSEDES 1` |
| 租户隔离 | 用另一租户头访问同一文档/条款/子图 | 全部 `404`；`GET /v1/graph/nodes` 返回 `[]` |
| 失败入队 | 上传伪造 PDF | `202` → Worker 后 `job.status=FAILED`、`parseStatus=FAILED`、`errorMessage` 含 `ParseError` |
| 重试 | `POST .../versions/{versionId}/retry` | `202`，新 jobId，`parseStatus=QUEUED`；再跑 Worker 仍失败并留痕（同一坏文件，结果可复现） |

## 5. 前端实测（桌面 Chrome）

| 页面 | 验证点 | 结果 |
|---|---|---|
| `/documents` | 标题「文档与条款」；列表出现「工程采购管理办法-样例.pdf」`SUCCEEDED`、`1 / 20`；点「查看条款」后左侧条款树出现第一/二/三章；点「第一条」右侧显示正文（含《中华人民共和国招标投标法》）与融合三元组表格 | 通过 |
| `/graph` | 「图谱视图」标题；黄色横幅提示当前为内存桩非 Neo4j；画布渲染 SVG 节点与箭头；统计与图例显示 Document × 2 / Clause × 18 / Entity × 18、CONTAINS / MENTIONS / SUPERSEDES | 通过（默认深度 3 时只展开到部分条款，已把页面默认深度改为 4，并标注深度含义） |

构建校验：`npm run build`（vue-tsc + vite）通过。

## 6. 明确未验证 / 未实现

1. **Neo4j 5 真实读写**：`SUPERSEDES`、按版本清理 `delete_version_projection`、子图遍历在 Neo4j 上
   只有代码与（跳过的）测试，没有真实执行过；`bolt://127.0.0.1:7687` 连接被拒绝。
2. **MinIO 适配器**：仅按接口实现，未连服务，也未安装 `minio` 依赖验证。
3. **PostgreSQL**：迁移只在 SQLite 实际执行；PG 侧仅离线 DDL。
4. **Excel / 其他格式**：未支持（`detect_kind` 只认 PDF/DOCX）。
5. **OCR**：扫描件会失败入队，未实现识别。
6. **模型抽取**：未接入，调用 `NullModelExtractor` 会抛 `NotImplementedError`。
7. **规则精度**：主体/金额/日期为显式写法匹配，未做指代消解与跨条款实体归一；"公司"结尾的短语仍可能误判。
8. **性能与规模**：单文件 50 MB 上限、子图 300 节点上限、BFS 逐层展开，均未做压测。
9. **幂等键与并发**：Worker 仍为单实例轮询；同一版本并发重试未加锁。
