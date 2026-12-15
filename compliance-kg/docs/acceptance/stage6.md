# 第六阶段验收记录：混合检索、模型筛查与结果融合

- 验收日期：2026-12-15
- 运行环境：Python 3.13.5、Node 22、SQLite 正本、memory 图桩、无 Docker / PostgreSQL / Neo4j / 模型服务
- 结论：**本阶段功能在 SQLite + memory 图桩上通过端到端实测；真实模型、PG、Neo4j 未验证**

## 1. 验收范围

| 项 | 要求 | 实现 |
|---|---|---|
| 检索 | BM25、向量、关系三路；租户/项目/效力过滤；RRF 去重截断 | `compliance_retrieval`：`BM25Index`、`HashingTfidfEmbeddingProvider`、`RelationRecall`、`reciprocal_rank_fusion` |
| 向量边界 | EmbeddingProvider，默认本地确定性 hash/TF-IDF，明确不是 BGE | provider=`local-hashing-tfidf-v1`、`isModel=false`、note 明示 |
| 引用校验 | 存在性、引文一致性、坐标有效性；失败即拒绝 | `CitationValidator` + `citation_checks` |
| 模型筛查 | provider 接口；本地启发式 + Null；测试 fixture | `HeuristicModelProvider`、`NullModelProvider`、`PROVIDER_FACTORIES` |
| 双引擎 | 并行、故障隔离、单引擎 incomplete/degraded、双失败 FAILED | `run_dual_screening` + `screening_runs` |
| 融合 | 按环节/对象/疑点/证据重叠对齐；一致提升置信度；冲突人工复核 | `fuse_findings` → `fused_findings` |
| API | 检索、双引擎 202+jobId、任务状态、FusedFinding、引用报告 | `apps/api/app/api/retrieval.py` |
| 前端 | 检索页（三路/混合、过滤、高亮）、筛查页（引擎状态、融合、引用标记） | `/search`、`/screening` |
| 文档 | README、docs、stage6 | 已更新 |

## 2. 数据模型（迁移 `0006_retrieval_screening`）

新增表：

- `retrieval_runs`：查询、模式、过滤、结果数、embedding provider、`is_model`、诊断；
- `retrieval_hits`：条款、各通道排名/分数、RRF 分、rank、片段；
- `screening_runs`：双引擎状态、provider、统计、融合摘要、错误、起止时间；
- `model_findings`：provider、`is_model`、对象/疑点/风险/置信度、证据、引用状态；
- `fused_findings`：对齐状态、置信度、`incomplete`、`requires_review`、冲突等级、引擎状态、引用摘要；
- `citation_checks`：目标（RULE_FINDING / MODEL_FINDING）、条款、版本、页码/bbox/段落、引文、
  三项校验结果、问题码。

新增定位列：

- `document_versions.paragraph_count`：DOCX 段落总数；
- `clauses.paragraph_index`：条款锚定的段落序号（1 起）。

迁移验证：

```bash
DATABASE_URL=sqlite:///./var/dev.db .venv/bin/alembic upgrade head
# 0006_retrieval_screening 通过

DATABASE_URL=postgresql+psycopg://... .venv/bin/alembic upgrade head --sql
# 离线 PG DDL 生成通过（由 test_migrations.py 覆盖）
```

## 3. 测试结果

```bash
cd compliance-kg
.venv/bin/python -m pytest -q
```

结果：**171 passed, 6 skipped**。跳过项均为无 `NEO4J_TEST_URI` 的 Neo4j 集成用例（本环境无 Docker/Java）。

新增覆盖：

| 类型 | 用例 |
|---|---|
| 分词 / BM25 | 中文单字+二元组、归一化、排名、空查询 |
| 向量 | 确定性、L2 归一、`is_model=false`、note 不是 BGE |
| RRF | 去重、跨通道排名、截断、稳定排序 |
| 关系召回 | Entity→Clause 扩展、空结果、图谱不可用降级 |
| 引用校验 | 正常通过、虚构条款、版本不一致、引文不一致、页码越界、bbox 越界/结构非法、跨项目、DOCX 段落有效/越界/不一致/不应有 bbox、PARTIAL/REJECTED 汇总 |
| 融合 | 一致提升置信度、风险冲突、风险差过大、证据不重叠、引用拒绝强制 HIGH、单引擎 incomplete |
| 检索 API | 三路召回、hybrid RRF、文档过滤、效力过滤、审计列表、跨租户 404 |
| 双引擎 API | heuristic 融合（ALIGNED/CONFLICT/MODEL_ONLY）、引用报告、模型故障隔离、规则故障隔离、双失败 FAILED、fixture 三类坏证据拒绝、跨租户 404 |

## 4. 端到端实测（真实 API + Worker + 样例 PDF）

脚本：`var/e2e_stage6.py`（本地演示脚本，未打包进 ZIP）。

```text
document: SUCCEEDED clauses 20
rules: 6
facts imported: 9
retrieval[bm25]:     hits=5 top=第五条 channels=['BM25']
retrieval[vector]:   hits=5 top=第五条 channels=['VECTOR']  embedding=local-hashing-tfidf-v1
retrieval[relation]: hits=5 top=第五条 channels=['RELATION']
retrieval[hybrid]:   hits=5 top=第五条 channels=['BM25','VECTOR','RELATION'] rrf=0.0442623
dual status: SUCCEEDED
run status: COMPLETED
engines: rule=(SUCCEEDED, 6), model=(SUCCEEDED, 7)
stats: ruleFindings=6, modelFindings=7, fusedFindings=7, citationChecks=17
fused:
  ALIGNED    high   ACCEPTED  INV-2026-001  发票金额与合同不一致
  ALIGNED    high   PARTIAL   BID-2026-002  资质有效期异常
  ALIGNED    high   PARTIAL   AWD-2026-001  中标人资质证书缺失
  ALIGNED    medium PARTIAL   BID-2026-001  投标保证金超限
  ALIGNED    medium PARTIAL   CON-2026-001  合同签订超期
  CONFLICT   medium PARTIAL   BID-2026-002  投标有效期不足
  MODEL_ONLY low    ACCEPTED  BID-2026-003  投标保证金比例接近上限
citation report: PARTIAL 12/17 byCode={'CLAUSE_NOT_FOUND': 5}
aligned detail: 发票金额与合同不一致 confidence=0.99 modelFindings=1 citationChecks=2
null provider: job=SUCCEEDED run=DEGRADED engines={'rule':'SUCCEEDED','model':'FAILED'}
null fused: ['RULE_ONLY'] incomplete=True
```

说明：

- 规则的法条引用中包含未入库的《招标投标法》/实施条例，因此引用校验按 `CLAUSE_NOT_FOUND`
  拒绝；这直接导致「投标有效期不足」在双引擎中判为 `CONFLICT` 并进入人工复核，符合
  “引用失败不能作为放行依据”的要求。
- `provider=null` 时规则结果仍返回，运行 `DEGRADED`，全部融合结论 `RULE_ONLY` 且 `incomplete=true`。
- 模型启发式的结论不是大模型结果，`provider=heuristic`、`isModel=false` 已在运行详情与页面明示。

## 5. 前端验收

- `npm run build`（vue-tsc + vite）通过。
- `/search`：项目、模式（BM25/向量/关系/混合）、TopK、效力、文档过滤；结果展示通道、
  通道排名、分数/RRF、页码/段落/bbox、片段高亮；诊断条展示向量 provider 与 `isModel=false`。
- `/screening`：项目、provider、导入样例事实、发起双引擎筛查、任务状态轮询；运行详情展示
  规则/模型引擎状态卡、融合统计、引用报告；融合结论表展示状态/风险/置信度/引用/不完整/待复核，
  详情抽屉展示模型结论、冲突 JSON、逐条引用校验（存在/一致/坐标与问题码）。

## 6. 已知限制

1. 未接入真实向量模型（BGE 等）与公网大模型；默认实现是本地 hash/TF-IDF 与启发式 provider。
2. PostgreSQL / Neo4j 未在真实服务验证；图相关链路只跑 memory 桩，Neo4j 用例跳过。
3. 引用校验的 PDF 页面尺寸依赖对象存储与 PyMuPDF；对象缺失时按保守策略拒绝 bbox。
4. 融合只在一次筛查运行内对齐；冲突落 `PENDING`，人工复核的批准/驳回工作流未实现。
5. 检索语料按项目全量载入内存，规模大时需切换 OpenSearch/向量库。
