# 知识图谱入门：跟着 compliance-kg 看概念怎么落地

> 读者假设：会 Java / 后端开发，知道 REST、关系型数据库、事务；刚开始学知识图谱，希望看到"本体、三元组、图检索"这些词在一个能跑的系统里到底对应哪张表、哪个函数。
>
> 本文所有路径、表名、接口、命令都取自本仓库当前代码（`compliance-kg/`）。凡是"本次实测"的数字，都是在这台机器上用 SQLite + memory 图后端跑出来的；没有跑过的内容会明说是"文档记录"或"未验证"。

---

## 0. 先读这一段：怎么用这份指南

1. **不要先看图谱**。这个项目把"条款正本"和"图视图"分得很开，先看图谱容易误以为图是唯一真相。建议顺序：概念（第 1 节）→ 链路（第 2 节）→ 设计（第 3 节）→ 按第 4 节读代码 → 按第 5 节动手。
2. **每读一个概念，回到第 1 节的对照表**找到它对应的表与文件，避免停留在术语层面。
3. 项目当前是"教学可跑、生产未验收"的状态：SQLite、内存图、哈希向量、启发式模型、Mock IdP 都是替身，第 6 节逐一说明替换点。

运行前提（第 5 节实验 0 会给完整命令）：Python 3.11+、Node 18+（只看后端可以不起前端）；不需要 Docker、不需要 PostgreSQL、不需要 Neo4j、不调用任何大模型。

---

## 1. 用这个项目里的真实对象解释核心概念

先给一张"概念 → 项目对象 → 表/文件"的对照表，后面逐个小节展开。

| 概念 | 在本项目里的具体形态 | 表 / 文件 |
|---|---|---|
| 本体（Ontology） | 领域包里的 `ontology.yaml`：实体类型、属性、关系类型、约束、规则字段白名单 | `domain-packs/audit/ontology/ontology.yaml`；落库为 `ontology_versions` / `ontology_entity_types` / `ontology_property_definitions` / `ontology_relation_types` / `ontology_constraint_definitions` |
| 实体（Entity） | 一条"条款里提到的法规名 / 主体 / 金额 / 日期 / 义务 / 禁止"，带偏移与坐标 | 表 `entities`；图节点 `:Entity` |
| 关系（Relation） | 条款提到实体、文档包含条款、新版本取代旧版本 | 图边 `CONTAINS` / `MENTIONS` / `SUPERSEDES`；本体里的 `relationTypes` |
| 三元组（Triple） | `(subject_type, subject_value, predicate, object_type, object_value)` | 表 `extracted_triples`（`triple_status` = `CANDIDATE` / `FUSED`） |
| 属性（Property） | 本体里声明的 `dataType` / `required` / `enumValues` / `pattern` / `minValue`；实例上的 `properties` | `ontology_property_definitions`；实体与图节点的 `properties` JSON |
| 证据 / 出处（Provenance） | 条款 ID + 版本 + 页码 + bbox（PDF）或段落序号（DOCX）+ 引文 | `clauses.page/bbox/paragraph_index/char_start/char_end`；`clauses` / `extracted_triples` / `findings` 的 `evidence` JSON；表 `citation_checks` |
| 实体消歧与融合（Resolution / Fusion） | 按强标识、规范化名称、字符串相似度归并，剩下的人工裁决 | `packages/quality/compliance_quality/fusion.py`；表 `fusion_candidates` / `fusion_decisions` / `entity_aliases` / `entity_merge_records` |
| 图模式（Graph Schema） | 节点标签 + 边类型 + 属性约定，由 `projection.py` 唯一写入口保证 | `packages/knowledge/compliance_knowledge/projection.py` |
| 图检索（Graph Retrieval） | 从实体节点沿 `MENTIONS` 找回条款，再沿 `CONTAINS` 扩展到父/子条款 | `packages/retrieval/compliance_retrieval/relation.py`；接口 `GET /v1/graph/documents/{documentId}/subgraph` |
| GraphRAG | 本项目实现的是它的"检索骨架"，不是 LLM 全流程：三路召回 + RRF + 引用校验 | `packages/retrieval/compliance_retrieval/service.py` |

### 1.1 本体：先定义"可以出现什么"

本体回答的是 schema 问题：这个领域允许有哪些实体类型、每种类型必须/可选哪些属性、属性能连什么关系、什么值合法。

打开 [ontology.yaml](file:///workspace/demo-krd1y48v/compliance-kg/domain-packs/audit/ontology/ontology.yaml) 可以看到四种声明：

```yaml
entityTypes:
  - name: Bid                 # 实体类型
    profile: project          # project=业务对象；document=文档提及
    businessKey: bidNo        # 业务键（判重/对齐用）
    businessKeyPattern: "^BID-[0-9]{4}-[0-9]{3}$"
    properties:
      - { name: bidAmount, dataType: AMOUNT, required: true, minValue: 0 }
relationTypes:
  - { name: SIGNS, source: Subject, target: Contract, cardinality: ONE_TO_MANY }
constraints:
  - { id: ck_bid_amount_positive, target: Bid, kind: RANGE, field: bidAmount, severity: ERROR }
ruleFields:                   # 规则 DSL 只能引用这些字段
  Bid: [bid.bondAmount, bid.controlPrice, ...]
```

要点：

- **本体是契约，不是文档**。规则 DSL 的字段白名单、质量闸门的必填/枚举/正则校验、融合的业务键，全部读这一份文件。改本体等于改系统行为。
- **本体分两层 profile**：`project` 是审计业务对象（Project/Tender/Bid/…/Subject），`document` 是文档里抽取到的提及（CLAUSE/REGULATION/SUBJECT/AMOUNT/DATE/OBLIGATION/PROHIBITION）。文档提及实体也过同一套校验，这是第五阶段的设计取舍。
- 本体有版本（`ontologyVersion: 0.2.0`），发布后不可原地修改，只能发新版本（见 3.2）。

### 1.2 实体：从文本里"锚"出来的具体东西

一条实体记录长这样（表 `entities`，定义在 [clause.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/core/compliance_core/models/clause.py#L59-L84)）：

| 字段 | 含义 | 例子 |
|---|---|---|
| `entity_type` | 类型，必须在本体里声明 | `AMOUNT` |
| `value` | 原文片段 | `500000` |
| `normalized_value` | 归一化后的值（金额去单位、日期补零） | `500000` |
| `start_offset` / `end_offset` | 相对条款正文的字符区间 | `12` / `18` |
| `page` / `bbox` | 原文坐标（PDF 才有 bbox） | `2` / `[72.0, 340.2, 130.5, 352.7]` |
| `extractor` | 谁抽的 | `rule:v1`（当前只有规则抽取） |
| `confidence` | 置信度 | `1.0` |

关键点：**实体不是凭空生成的标签，它必须能指回原文的某一段字符**。`normalized_value` 是为了后续对齐（"50万元" 与 "500000" 归一到同一值），`start_offset` 是为了让前端能高亮原文。

### 1.3 关系与三元组：把实体连起来

三元组的存储（表 `extracted_triples`）：

```text
subject_type  subject_value   predicate       object_type  object_value
CLAUSE        第五条          SPECIFIES_AMOUNT AMOUNT       500000
```

`triple_status` 区分两个阶段：

- `CANDIDATE`：单条抽取规则命中一次产生一条，可能重复；
- `FUSED`：按 `(subject, predicate, object)` 归并后的结果，供图谱投影使用。

本次实测（样例 PDF v1，`samples/工程采购管理办法-样例.pdf`）：`entities` 39 条，`extracted_triples` 78 条 = 39 CANDIDATE + 39 FUSED。

**三元组 vs 属性的区别**：属性挂在实体上（"这个 Bid 的 bidAmount 是 500000"），三元组表达实体间关系（"条款第五条 规定金额 500000"）。本项目把"条款—实体"这种文档内关系用三元组表达，把业务对象的字段放在 `project_facts.attributes` 里，两者不混。

### 1.4 属性：约束与业务键

- 属性定义在本体：`dataType`（STRING/AMOUNT/DATE/ENUM/CODE/INTEGER）、`required`、`enumValues`、`pattern`、`minValue`。
- 属性值在实例上：`project_facts.attributes`（业务对象）与 `entities.normalized_value`（文档提及）。
- **业务键**（`businessKey`，如 `bidNo`）决定"什么算同一个实体"，也是质量闸门判重与融合强标识归并的依据。

### 1.5 证据与出处：这个项目的"一等公民"

大多数知识图谱 demo 只存 `(s, p, o)`，不存出处；这个项目反过来：**没有出处的结论不许进报告**。证据保存在三处：

1. 条款正本：`clauses.page` / `bbox` / `paragraph_index` / `char_start` / `char_end`；
2. 三元组与疑点：`extracted_triples.evidence`、`findings.evidence`（条款号 + 页码 + bbox + 引文）；
3. 校验结果：表 `citation_checks`（每一条证据的三层校验结论与失败原因码）。

证据长什么样（`screening` 生成的 Finding 里）：

```json
{
  "clauseId": "…", "clauseNo": "第五条", "versionNo": 1,
  "page": 2, "bbox": [72.0, 340.2, 130.5, 352.7],
  "quote": "投标保证金不得超过控制价的百分之二"
}
```

引用校验要求：条款存在 + 版本一致 + 引文能在正文里匹配 + 坐标在页面范围内。任一项不过，这条证据就不能作为放行依据（见 3.5）。

### 1.6 实体消歧与融合：同一个人有好几个名字

"甲方 / 发包人 / 建设单位" 可能是同一个主体；"华越建设集团有限公司" 和 "华越建设集团" 也可能是同一个。项目的融合分三步（[fusion.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/quality/compliance_quality/fusion.py)）：

| 步骤 | 依据 | 结果 |
|---|---|---|
| 强标识归并 | 统一社会信用代码等业务键完全一致 | 直接合并，`matchReason=STRONG_ID` |
| 名称规范化 | 去空白/全半角/后缀归一后名称一致 | 合并，`matchReason=NORMALIZED_NAME` |
| 字符串相似度 | 相似度 ≥ 0.92 自动合并；0.75–0.92 进人工裁决；< 0.75 不合并 | `STRING_SIMILARITY`；候选写入 `fusion_candidates`，人工 approve/reject 写入 `fusion_decisions` |

两个工程细节：`MAX_SIMILARITY_PAIRS = 5000` 限制两两比较的规模（防 O(n²) 爆掉）；合并结果记录在 `entity_aliases`（别名）与 `entity_merge_records`（合并记录，可追溯）。

> 注意：这里的"融合"是**实体级对齐**，不是"多源知识库合并"。项目里另一个 `fusion` 是同名不同义（双引擎结果融合，见 3.7），读代码时别混。

### 1.7 图模式：这个图里到底有什么

图不是自由生长的，只有 `projection.py` 能写，schema 固定为：

```mermaid
graph LR
  D["(:Document {node_key: docId:vN})"] -- CONTAINS --> C1["(:Clause 章)"]
  C1 -- CONTAINS --> C2["(:Clause 条)"]
  C2 -- CONTAINS --> C3["(:Clause 项)"]
  C2 -- "MENTIONS {count}" --> E["(:Entity)"]
  D2["(:Document 新版本)"] -- SUPERSEDES --> D["(:Document 旧版本)"]
```

- 每个节点都带 `tenant_id` 与 `node_key`，租户过滤写死在读写语句里；
- `SUPERSEDES` 只连文档版本节点，不展开旧版本条款（避免"当前条款"和"历史条款"混在一起）；
- 图是**视图**：条款正本在 `clauses` 表，图可以随时按 `document_id + version_no` 清理重建（重试解析就走这条路）。

本次实测：样例 PDF v1 投影后 `GET /v1/graph/documents/{id}/subgraph?depth=4` 返回 57 个节点、56 条边（含 20 条条款与实体节点）。

### 1.8 图检索：从实体找回条款

`relation.py` 的关系召回路径（注意它不写 Cypher，而是走 `GraphStore` 抽象）：

```text
查询词 → 匹配 Entity 节点 → 沿 MENTIONS 反向找回 Clause（主召回）
       → 条款自身编号/标题命中（直接命中）
       → 沿 CONTAINS 扩到父/子条款（较低权重）
```

这就是"图检索"在这个项目里的落点：**用图上的关系补足关键词检索召不回的条款**。图不可用时它返回空结果并把原因写进 `diagnostics`，不会让整个混合检索挂掉。

### 1.9 GraphRAG：本项目借鉴了什么、没做什么

GraphRAG（微软那套）的典型流程是：LLM 从文本抽实体关系建图 → 社区检测与摘要 → 查询时结合图与向量。本项目只保留了"图 + 检索"的骨架，**没有** LLM 抽取、没有社区摘要、没有生成式回答：

| GraphRAG 环节 | 本项目对应 | 状态 |
|---|---|---|
| 实体关系抽取 | `RuleExtractor`（规则） | 有，确定性、覆盖窄 |
| 图存储 | `GraphStore`（Neo4j / memory） | 有，Neo4j 未验证 |
| 多路召回 | BM25 + 向量 + 关系 | 有 |
| 结果融合 | RRF | 有 |
| 生成式回答 | — | 无（当前不接大模型） |
| 出处校验 | 三层引用校验 | 有（比多数 GraphRAG 实现更严） |

所以更准确的说法是：**这是一个"检索增强"系统，图在其中承担关系召回与溯源，生成环节仍由规则与人工承担**。对外不要表述成"GraphRAG 平台"。

---

## 2. 端到端链路：每一步的输入、输出、代码与表

```mermaid
flowchart TD
  U["上传 PDF/DOCX<br/>POST /v1/projects/{id}/documents"] --> S1["对象存储 + documents / document_versions<br/>jobs(ingestion.pipeline) 202"]
  S1 --> W["Worker 领取任务<br/>apps/worker/worker/main.py"]
  W --> P["解析 parse_document<br/>页码 + 行级 bbox / 段落序号"]
  P --> C["条款切分 split_clauses<br/>章/节/条/项 + 物化路径"]
  C --> X["规则抽取 RuleExtractor<br/>实体 + 候选三元组"]
  X --> Q{"质量闸门 evaluate_batch<br/>有 ERROR？"}
  Q -- 是 --> B["BLOCKED：只写批次与报告<br/>不写实体/三元组/图"]
  Q -- 否 --> F["融合 fuse<br/>强标识/名称/相似度 + 冲突标记"]
  F --> G["图谱投影 project_document<br/>Document-Clause-Entity"]
  G --> R1["混合检索<br/>BM25/向量/关系 → RRF"]
  R1 --> R2["双引擎筛查<br/>规则 + 模型（heuristic）"]
  R2 --> R3["引用校验 + 结果融合<br/>FusedFinding"]
  R3 --> R4["人工复核<br/>确认/误报/批量"]
  R4 --> R5["报告：快照 → 复核 → 审批 → 导出"]
```

| # | 环节 | 输入 | 输出 | 代码 | 关键表 |
|---|---|---|---|---|---|
| 1 | 上传 | multipart 文件 + `docType` + `title`（可选 `documentId` 表示新版本） | 202 + `jobId`；重复文件 200 且不建任务 | `apps/api/app/api/documents.py`、`packages/ingestion/compliance_ingestion/objectstore.py` | `documents`、`document_versions`、`jobs`、`audit_logs` |
| 2 | 解析 | 对象存储里的字节流 | `ParsedDocument`（全文 + `TextSpan` 列表：页码/bbox/段落/字符区间） | `packages/ingestion/compliance_ingestion/parsing.py` | 无（内存） |
| 3 | 条款切分 | `ParsedDocument` | 条款树节点（含 `clause_no`、正文、坐标、`path`） | `packages/ingestion/compliance_ingestion/clause_split.py` | `clauses` |
| 4 | 规则抽取 | 条款正文 + 偏移 | `EntityHit` + `CandidateTriple` | `packages/knowledge/compliance_knowledge/extraction.py` | 暂不落库（先过闸门） |
| 5 | 质量闸门 | 候选集 + 本体 | `ValidationReport`（ERROR/WARNING/issue 列表） | `packages/quality/compliance_quality/validation.py`、`batch.py` | `build_batches`、`validation_reports`、`validation_issues` |
| 6 | 融合 | 通过闸门的候选 | `FusionOutcome`（实体/三元组/冲突/待裁决） | `packages/quality/compliance_quality/fusion.py`、`store.py` | `fusion_candidates`、`fusion_decisions`、`entity_aliases`、`entity_merge_records` |
| 7 | 写正本派生层 | 融合结果 | 实体行、候选/融合三元组行 | `packages/ingestion/compliance_ingestion/pipeline.py` | `entities`、`extracted_triples` |
| 8 | 图谱投影 | 条款 + 实体 + 融合三元组 | 图节点与边（可重建） | `packages/knowledge/compliance_knowledge/projection.py` | 图存储（无表） |
| 9 | 混合检索 | 查询词 + 过滤条件 | 三路命中 + RRF 排序 | `packages/retrieval/compliance_retrieval/{bm25,vector,relation,rrf,service}.py` | `retrieval_runs`、`retrieval_hits` |
| 10 | 双引擎筛查 | 项目事实（`project_facts`）+ 规则版本 + provider | `findings`、`model_findings`、`fused_findings` | `packages/rules/compliance_rules/engine.py`、`packages/screening/compliance_screening/{runner,fusion}.py` | `screening_runs`、`findings`、`model_findings`、`fused_findings`、`citation_checks` |
| 11 | 人工复核 | 融合结论 + 证据 | 复核记录、状态流转 | `packages/operations/compliance_operations/review.py` | `review_records`、`review_batches`、`fused_findings.review_*` |
| 12 | 报告与导出 | 疑点快照 + 模板 + 复核结论 | 报告版本、审批记录、导出文件与指纹 | `packages/operations/compliance_operations/{reports,exporters,templates}.py` | `reports`、`report_versions`、`report_approvals`、`report_exports` |

本次实测（第 5 节实验 1 的命令）：上传样例 PDF 后 `clauses` 20 条、`entities` 39 条、`extracted_triples` 78 条（39 CANDIDATE + 39 FUSED）、`build_batches.status = PROJECTED`、`validation_reports.status = PASSED`。

> 容易踩的坑：`GET /v1/documents/{documentId}/clauses` 返回的是**条款树根节点**（样例里是 3 个章），不是 20 条。要数总数直接查 `clauses` 表或用子节点展开。

---

## 3. 关键设计逐个讲

### 3.1 条款是正本，图是视图

- **正本**：`clauses` 保存正文、层级、条款号、坐标。任何结论最终都回指到这张表。
- **派生**：`entities` / `extracted_triples` / 图节点都可以删除重建。`pipeline.py` 在重试解析时会先 `delete_for_version` 清掉该版本旧条款（外键级联删实体与三元组），再重放，所以反复解析不会产生重复数据。
- **为什么这样设计**：图数据库不擅长事务与复杂查询，PG/SQLite 擅长；把唯一真相放在关系库，图随时可重建，避免"图上改了但正本没改"。
- **怎么验证**：实验 1 里把同一份 PDF 重新上传（走 `documentId` 追加新版本）或对版本调用 `retry`，观察 `clauses` 数量不翻倍。

### 3.2 本体版本与兼容校验

- 本体发布是**不可变**的：`ontology_versions` 每次发布一个新版本号，实例与批次引用具体版本 ID。
- 兼容规则：只允许"新增可选字段 / 新增类型"；删除字段、改类型、可选改必填一律拒绝（`OntologyCompatibilityError`）。
- 接口行为（本次实测）：把 `ontology.yaml` 里 `Bid.bondAmount` 删掉、版本改成 `0.3.0` 再发布 → `409 ONTOLOGY_INCOMPATIBLE`，消息 `本体 audit@0.3.0 与已发布版本不兼容`。
- **为什么**：历史批次与报告引用旧本体，如果本体被原地改掉，"当时按什么规则判的"就说不清。

### 3.3 质量闸门的 ERROR / BLOCKED

流程在 `pipeline.py` 第 5 步（抽取之后、写库之前）：

1. 组装候选集（条款索引 + 实体候选 + 三元组候选）；
2. `evaluate_batch` 做三类校验：一致性（悬空条款引用、端点缺失、端点类型错误、自环、重复 ID、未知类型）、完整性（必填属性、业务键）、格式（日期/金额/枚举/编号正则）；
3. 任一条 `ERROR` → 整批 `BLOCKED`：只写 `build_batches` / `validation_reports` / `validation_issues`，**不写** `entities`、`extracted_triples`、图节点；
4. 只有 `WARNING` 时批次 `PASSED`，继续融合与投影。

本次实测：`POST /v1/projects/{id}/quality/precheck` 用内置 bad 样例 → `status=BLOCKED`、`errorCount=14`、`warningCount=1`、`issues=15`；同一份数据改成 good 样例 → `201`，`status=PROJECTED`。

`precheck` 是"预检"：只校验不落库；`build-batches` 才落库并投影。两者用同一个 `evaluate_batch`，避免"预检通过了、真跑又不过"。

### 3.4 实体融合：强标识 / 相似度 / 人工裁决

已在 1.6 讲过机制，这里补三个工程约束：

1. **可解释**：每个合并都记 `matchReason`（`STRONG_ID` / `NORMALIZED_NAME` / `STRING_SIMILARITY`），人工能复查依据；
2. **有阈值、有上限**：0.92 自动合并、0.75 进人工、5000 对相似度比较上限；
3. **冲突不静默**：同一 `(subject, predicate)` 出现不同 `object` 时标记冲突，进人工裁决，不自动选一边。

### 3.5 引用校验三层

代码在 `packages/retrieval/compliance_retrieval/citation.py`，`validate_evidence()` 依次做：

| 层 | 检查 | 失败码（示例） |
|---|---|---|
| 存在性 | `clause_id` + 版本能在正本中解析；条款属于当前项目 | `CLAUSE_NOT_FOUND`、`CLAUSE_REF_MISSING`、`CLAUSE_VERSION_MISMATCH`、`CLAUSE_OUT_OF_PROJECT` |
| 一致性 | 引文（`quote`）归一化后能在条款正文中匹配 | `QUOTE_MISSING`、`QUOTE_MISMATCH` |
| 坐标 | PDF：页码在文档范围内、bbox 在页面内；DOCX：段落序号存在且在范围内、不应带 bbox | `PAGE_OUT_OF_RANGE`、`BBOX_OUT_OF_PAGE`、`BBOX_UNEXPECTED_FOR_DOCX`、`DOCX_PARAGRAPH_MISSING` |

三项全通过才 `accepted=true`；任一失败，该证据被拒，融合结论的 `citationStatus` 记为 `REJECTED`（部分失败为 `PARTIAL`），报告里不能拿它当放行依据。

这套检查是项目的**差异点**：常见的 RAG 系统只给"来源 chunk"，不校验坐标与引文原文。验证方式见实验 5（跑 `tests/unit/test_citation_validation.py`，10 个用例覆盖伪造条款、版本不符、引文不一致、页码越界、bbox 越界、DOCX 段落缺失）。

### 3.6 RRF 三路召回

`packages/retrieval/compliance_retrieval/rrf.py`，公式就是标准 RRF：

```text
score(d) = Σ_channel  weight(channel) / (k + rank(d, channel))
```

参数：`k = 60`（`DEFAULT_RRF_K`），权重 BM25=1.0、向量=0.9、关系=0.8（`service.py`）；同一条款多路命中只保留一条，记录各通道排名；排序按融合分降序、条款 ID 升序（保证结果稳定可复现），再截断 `top_k`。

三路各自的边界：

- BM25：纯 Python 实现（`bm25.py`），没有倒排索引与分片，规模大了要换 OpenSearch；
- 向量：`embedding.py` 的 `local-hashing-tfidf-v1`，256 维、`is_model=False`，是"词元哈希 + IDF 加权"，**不是语义模型**；
- 关系：走图存储，图不可用时降级为空结果并写 `diagnostics`。

本次实测（同一查询、`topK=3`）：bm25 / vector / relation 单通道各 3 条命中，通道内候选各 9 条；hybrid 三通道均为 9 条候选后 RRF 截断为 3 条。

### 3.7 规则与模型双引擎的故障隔离

`packages/screening/compliance_screening/runner.py`：

| 情况 | 结果 |
|---|---|
| 两引擎都成功 | 正常融合，`status` 可为 `ALIGNED`（一致）/ `CONFLICT`（冲突待复核）/ `RULE_ONLY` / `MODEL_ONLY` |
| 只有一个失败 | 另一个的结果照常返回，运行状态 `DEGRADED`，结论标 `incomplete=true` |
| 两个都失败 | 抛 `DualScreeningFailed`，任务 `FAILED`，原因写进 `screening_runs` |

融合规则（`screening/fusion.py`）：按 `(项目, 环节, 对象, 疑点类型, 证据重叠)` 对齐；一致则提升置信度；风险等级差异或证据不重叠 → `CONFLICT`，并要求人工复核；单引擎结果按引擎基础置信度打折（`_single_engine_draft`）。

本次实测：`POST /v1/projects/{id}/screenings/dual` + Worker 后，`fused_findings` 7 条 = 1 条 `ALIGNED`（BID-2026-001）+ 6 条 `MODEL_ONLY`；`citationStatus` 为 `ACCEPTED` / `PARTIAL`。注意 `MODEL_ONLY` 里的"模型"其实是 `HeuristicModelProvider`（`is_model=false`）。

### 3.8 变更集 / 快照 / 回退

代码在 `packages/changes/compliance_changes/{diff,impact,changeset,service}.py`，语义是"差异是派生、变更集是事务边界、结论只读"：

1. **比对**：`clause_no` 精确对齐 + 正文相似度（`difflib`），产出 ADDED/MODIFIED/REPEALED/SPLIT/MERGED；拆分/合并标 `needsReview`；
2. **影响分析**：条款 → 实体/三元组 → 引用该条款的规则版本 → 受保护的 Finding；
3. **变更集**：`change_sets`（draft）→ 应用时写 `graph_snapshots`（受影响子图 + 条款效力状态 + SHA-256 digest）；
4. **应用**：写 `clause_validities`（ACTIVE/REPEALED）、更新图节点属性、写 `index_outbox`（PENDING）；任一步失败按快照恢复图再回滚保存点；
5. **回退**：按快照恢复图与效力状态，索引占位标 `REVERTED`，**历史 Finding 不变**（`findingsChanged=0`）。

本次实测：

| 操作 | 结果 |
|---|---|
| 比对 v1 → v2 | `added=1, modified=1, repealed=1, split=1, merged=1, total=5, needsReview=2` |
| 应用变更集（`force=true`） | `status=applied`，`clausesActivated=5, clausesRepealed=5, graphNodesUpdated=10, indexPlaceholders=10` |
| 回退 | `status=rolled_back`，`findingsChanged=0` |

### 3.9 租户隔离

四层防线，读代码时按这个顺序看：

1. **入口**：`apps/api/app/deps.py` 的 `require_tenant` 解析 `X-Tenant-Id`（`header` 模式）或令牌 claims（`token` 模式）；跨租户一律 404，不回显对象存在性。
2. **仓储**：`packages/core/compliance_core/repositories/base.py` 的 `TenantScopedRepository._scoped()` 只能产出带 `tenant_id` 条件的 `select`，业务方法在它上面叠条件。
3. **数据库**：迁移 `infra/migrations/versions/0008_tenant_rls.py` 对业务表启用 `ENABLE` + `FORCE ROW LEVEL SECURITY`，策略是 `tenant_id = current_setting('app.tenant_id', true)`；请求上下文由 `packages/security/compliance_security/rls.py` 注入。**注意：SQLite 上没有 RLS，只有仓储层隔离；PG 上的 RLS 尚未实机验证**。
4. **图**：节点必带 `tenant_id`，读写语句强制过滤；标签/关系类型走白名单正则（`graph/base.py`）。

---

## 4. 代码阅读路线

按顺序读，每步只回答一个问题。路径都是真实文件。

| 顺序 | 文件 | 看什么 | 带着什么问题 |
|---|---|---|---|
| 1 | [models/clause.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/core/compliance_core/models/clause.py) | `Clause` / `Entity` / `ExtractedTriple` 三张表 | 为什么条款要存 bbox 与 char_offset？派生数据指哪些？ |
| 2 | [parsing.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/ingestion/compliance_ingestion/parsing.py) | `ParsedDocument` 与 `TextSpan`、`locate()` | PDF 和 DOCX 的坐标差异怎么被抹平的？ |
| 3 | [clause_split.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/ingestion/compliance_ingestion/clause_split.py) | 四级正则与 `split_clauses` | "第X条之Y" 怎么处理？找不到层级标记怎么办？ |
| 4 | [pipeline.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/ingestion/compliance_ingestion/pipeline.py) | 1→7 步的顺序 | 为什么闸门在写库之前？重试为什么幂等？ |
| 5 | [ontology.yaml](file:///workspace/demo-krd1y48v/compliance-kg/domain-packs/audit/ontology/ontology.yaml) + [quality/ontology.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/quality/compliance_quality/ontology.py) | 本体结构与解析 | 本体怎么落库？版本兼容怎么判？ |
| 6 | [extraction.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/knowledge/compliance_knowledge/extraction.py) | `RuleExtractor.extract` | 抽取出来的实体怎么拿到偏移？为什么没有模型抽取？ |
| 7 | [quality/validation.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/quality/compliance_quality/validation.py) | `validate_candidates` 的 ERROR 来源 | 哪些问题必须是 ERROR，哪些只能是 WARNING？ |
| 8 | [quality/fusion.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/quality/compliance_quality/fusion.py) | 三步合并与阈值 | 相似度计算在哪里被限流？冲突怎么表达？ |
| 9 | [projection.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/knowledge/compliance_knowledge/projection.py) + [graph/base.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/core/compliance_core/graph/base.py) | 节点/边写法、`subgraph` | 重放时怎么清理旧数据？标签白名单防的是什么？ |
| 10 | [rules/dsl.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/rules/compliance_rules/dsl.py) + [operators.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/rules/compliance_rules/operators.py) + [bid-bond.yaml](file:///workspace/demo-krd1y48v/compliance-kg/domain-packs/audit/rule-templates/bid-bond.yaml) | 规则结构、五算子 | `path` 算子为什么要查图？字段白名单在哪校验？ |
| 11 | [rules/engine.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/rules/compliance_rules/engine.py) | 事实 → 规则 → Finding + 推理链 | 多规则命中同一对象时怎么仲裁？ |
| 12 | [retrieval/embedding.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/retrieval/compliance_retrieval/embedding.py) → [rrf.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/retrieval/compliance_retrieval/rrf.py) → [citation.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/retrieval/compliance_retrieval/citation.py) | Provider 协议、RRF、三层校验 | 为什么向量"不是模型"还要保留？ |
| 13 | [screening/runner.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/screening/compliance_screening/runner.py) + [fusion.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/screening/compliance_screening/fusion.py) | 双引擎编排与降级 | 单引擎失败为什么不算任务失败？ |
| 14 | [operations/review.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/operations/compliance_operations/review.py) + [reports.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/operations/compliance_operations/reports.py) | 复核状态映射、`ensure_exportable` | 为什么未审批不能导出？ |
| 15 | [changes/changeset.py](file:///workspace/demo-krd1y48v/compliance-kg/packages/changes/compliance_changes/changeset.py) | 快照捕获/恢复、apply/rollback | 图不是事务的，怎么保证一致？ |
| 16 | [deps.py](file:///workspace/demo-krd1y48v/compliance-kg/apps/api/app/deps.py) + [worker/main.py](file:///workspace/demo-krd1y48v/compliance-kg/apps/worker/worker/main.py) + [worker/handlers.py](file:///workspace/demo-krd1y48v/compliance-kg/apps/worker/worker/handlers.py) | 租户上下文、任务循环、处理器注册 | 任务状态机在哪保证？多 Worker 还差什么？ |

配套测试按需对照看：`tests/unit/{test_clause_split,test_extraction,test_quality_gate,test_retrieval,test_citation_validation,test_screening_fusion,test_rule_dsl}.py`、`tests/integration/{test_documents_api,test_quality_api,test_retrieval_api,test_changes_api,test_review_reports_api}.py`。

---

## 5. 动手实验

> 约定：所有命令在 `compliance-kg/` 目录下执行。用 SQLite + memory 图后端，不依赖 Docker。
> 变量：`TA` 是租户 ID，`PA` 是项目 ID，`DOC` 是文档 ID。为便于复制，先导出。

### 实验 0：把服务跑起来

```bash
cd compliance-kg
make install                      # 建 .venv 并装依赖（已装可跳过）
mkdir -p var
DATABASE_URL=sqlite:///./var/dev.db .venv/bin/alembic upgrade head

# 终端 1：API
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory \
  .venv/bin/uvicorn app.main:app --app-dir apps/api --port 8000

# 终端 2（可选）：前端
make web-install && make web-dev        # http://127.0.0.1:5173/
```

预期：`GET /healthz` 返回 `{"status":"ok"}`；`GET /readyz` 里 `graph.backend` 是 `memory` 且 `detail` 明确写着"内存桩实现…不能作为图库可用性证据"。

下面统一用：

```bash
API=http://127.0.0.1:8000
TA=$(curl -s -X POST $API/v1/tenants -H 'Content-Type: application/json' \
      -d '{"name":"学习用租户","slug":"learn-a"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
PA=$(curl -s -X POST $API/v1/projects -H 'Content-Type: application/json' \
      -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" \
      -d '{"name":"学习样例项目","code":"PRJ-2026-001"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
echo "$TA" "$PA"
```

> `AUTH_MODE` 默认是 `header`，所以本地带 `X-Tenant-Id` / `X-Actor-Id` 即可，角色按 ADMIN 处理。

### 实验 1：上传样例 PDF，看条款树与图谱

**目标**：把"文档 → 条款 → 实体 → 图"这条链跑通，并看清正本与派生的边界。

```bash
curl -s -X POST "$API/v1/projects/$PA/documents" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" \
  -F "file=@samples/工程采购管理办法-样例.pdf" \
  -F "docType=LAW" -F "title=工程采购管理办法（学习样例）" | tee var/upload.json

# 用 Worker 跑一次（--once 处理一个任务后退出）
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory \
  .venv/bin/python -m worker.main --once

DOC=$(python3 -c 'import json;print(json.load(open("var/upload.json"))["documentId"])')
VER=$(python3 -c 'import json;print(json.load(open("var/upload.json"))["versionId"])')
curl -s "$API/v1/documents/$DOC/clauses?versionId=$VER" -H "X-Tenant-Id: $TA" | head -c 400
curl -s "$API/v1/graph/documents/$DOC/subgraph?depth=4" -H "X-Tenant-Id: $TA" \
  | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["backend"], len(d["nodes"]), len(d["edges"]))'
```

**预期（本次实测）**：上传返回 `202` + `jobId`，`parseStatus=QUEUED`；Worker 日志出现 `job succeeded`；条款接口返回 **3 个章节点**（树根）；子图返回 `memory 57 56`。

**要观察的表**（`sqlite3 var/dev.db`）：

```sql
select count(*) from clauses;                 -- 20
select count(*) from entities;                -- 39
select triple_status, count(*) from extracted_triples group by 1;   -- CANDIDATE 39 / FUSED 39
select status from build_batches;             -- PROJECTED
select status from validation_reports;        -- PASSED
```

**页面**：`http://127.0.0.1:5173/documents`（条款树、正文、坐标）、`/graph`（SVG 图）。

### 实验 2：质量样例 bad / good，看整批拒入

**目标**：理解"闸门先于写图"，并看到 ERROR 的定位信息。

```bash
curl -s "$API/v1/quality/samples/bad" -H "X-Tenant-Id: $TA" -o var/bad.json
curl -s -X POST "$API/v1/projects/$PA/quality/precheck" \
  -H "X-Tenant-Id: $TA" -H "Content-Type: application/json" -d @var/bad.json \
  | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["status"], d["report"]["errorCount"], len(d["report"]["issues"]))'

curl -s -X POST "$API/v1/projects/$PA/build-batches" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" -H "Content-Type: application/json" -d @var/bad.json \
  | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["status"])'

curl -s "$API/v1/quality/samples/good" -H "X-Tenant-Id: $TA" -o var/good.json
curl -s -X POST "$API/v1/projects/$PA/build-batches" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" -H "Content-Type: application/json" -d @var/good.json \
  | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["status"])'
```

**预期（本次实测）**：precheck → `BLOCKED 14 15`；bad 建批次 → `201` + `BLOCKED`；good 建批次 → `201` + `PROJECTED`。

**要观察**：`validation_issues` 里每条 issue 的 `error_code` / `suggestion` / `locator`；`build_batches` 的 `status`；确认 bad 批次前后 `entities` 数量不变（没写图）。

**页面**：`http://127.0.0.1:5173/quality`（批次状态、问题清单、重跑）。

### 实验 3：改本体，制造不兼容

**目标**：理解"本体发布不可变 + 兼容校验"。

```bash
.venv/bin/python - <<'PY' > /tmp/onto.json
import yaml, json
d = yaml.safe_load(open('domain-packs/audit/ontology/ontology.yaml'))
d['ontologyVersion'] = '0.3.0'
for et in d['entityTypes']:
    if et['name'] == 'Bid':
        et['properties'] = [p for p in et['properties'] if p['name'] != 'bondAmount']
print(json.dumps({'domainPack':'audit','version':'0.3.0','definition':d}, ensure_ascii=False, default=str))
PY
curl -s -o /tmp/o.json -w '%{http_code}\n' -X POST "$API/v1/ontologies" \
  -H "X-Tenant-Id: $TA" -H "Content-Type: application/json" -d @/tmp/onto.json
python3 -c 'import json;d=json.load(open("/tmp/o.json"));print(d["error"]["code"])'
```

**预期（本次实测）**：`409` + `ONTOLOGY_INCOMPATIBLE`。

**变体**：把上面的删除改成"新增一个可选属性 + 版本号 0.3.0"，再用 `POST /v1/ontologies/from-domain-pack`（`{"domainPack":"audit"}`）登记领域包本体，观察成功路径；`GET /v1/ontologies` 能看到版本列表与 `checksum`。

**要观察的表**：`ontology_versions`（version/status/checksum/compatibility）、`ontology_entity_types`、`ontology_property_definitions`。

### 实验 4：加一条规则，跑筛查

**目标**：理解规则 DSL、字段白名单、Finding 与推理链。

```bash
# 领域包里的样例规则本身就是合法 DSL，先转成 JSON 再提交
.venv/bin/python -c "
import yaml,json
d=yaml.safe_load(open('domain-packs/audit/rule-templates/bid-bond.yaml'))
print(json.dumps(d,ensure_ascii=False,default=str))" > /tmp/rule.json

curl -s -X POST "$API/v1/rules/versions" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" -H "Content-Type: application/json" \
  -d @/tmp/rule.json | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["ruleId"], d["latestVersion"], d["status"])'

curl -s -X POST "$API/v1/projects/$PA/facts/sample" -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn"

JOB=$(curl -s -X POST "$API/v1/projects/$PA/screenings" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" -H "Content-Type: application/json" \
  -d '{"ruleIds":["AUDIT-BID-BOND-001"]}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["jobId"])')

DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory .venv/bin/python -m worker.main --once
curl -s "$API/v1/findings?projectId=$PA" -H "X-Tenant-Id: $TA" \
  | python3 -c 'import sys,json;[print(x["objectKey"],x["findingType"],x["riskLevel"]) for x in json.load(sys.stdin)]'
```

**预期（本次实测）**：规则创建返回 `AUDIT-BID-BOND-001 1.0.0 active`；样例事实导入 9 条；筛查后 Finding 1 条：`BID-2026-001 投标保证金超限 medium`。

**要观察**：`findings`（含 `rule_snapshot`、`rule_checksum`、`evidence`）、`inference_traces`（规则版本、事实、步骤、裁决 `SELECTED`/`SUPPRESSED`）、`project_facts`。

**改规则**：把 `/tmp/rule.json` 里的 `ruleId` 改成 `AUDIT-BID-BOND-002`、`version` 改成 `1.0.0`，`multiplier` 从 `0.02` 改成 `0.01` 再提交，重复筛查，观察同一对象是否出现两条命中、哪条被采纳。

**页面**：`/rules`（规则管理）、`/findings`（疑点与推理链）。

### 实验 5：构造引用不一致，看证据被拒

**目标**：理解三层校验为什么是"硬门槛"。

最省事的可复现方式是用单元测试（内置构造了伪造条款、版本不符、引文不一致、坐标越界等场景）：

```bash
.venv/bin/python -m pytest tests/unit/test_citation_validation.py -v
```

**预期（本次实测）**：`10 passed`。用例名直接对应失败类型：`test_fabricated_clause_is_rejected`、`test_version_mismatch_is_rejected`、`test_quote_mismatch_is_rejected`、`test_page_out_of_range_is_rejected`、`test_bbox_out_of_page_is_rejected`、`test_bbox_structure_invalid_is_rejected`、`test_docx_paragraph_index_is_validated`。

**进阶**：在实验 4 的双引擎筛查后，用 `sqlite3 var/dev.db` 把某条 `model_findings.evidence` 的 `quote` 改一个词，再 `select status, citation_status from fused_findings` 观察历史结论不会自动变化——引用校验发生在筛查时，**复核与报告读的是当时冻结的结论**。要复跑校验请重新发起筛查。

### 实验 6：三路检索与 RRF

**目标**：看清每个通道的召回差异，以及混合检索为什么要融合。

```bash
for m in bm25 vector relation hybrid; do
  printf '%-9s ' $m
  curl -s -X POST "$API/v1/projects/$PA/retrieval/search" \
    -H "X-Tenant-Id: $TA" -H "Content-Type: application/json" \
    -d "{\"query\":\"投标保证金不得超过控制价的百分之二\",\"mode\":\"$m\",\"topK\":3}" \
    | python3 -c 'import sys,json;d=json.load(sys.stdin);print(len(d["hits"]), d["diagnostics"]["channels"])'
done
```

**预期（本次实测）**：四种模式都返回 3 条；单通道 `channels` 各 9 条候选；hybrid 为 `{BM25:9, VECTOR:9, RELATION:9}`。混合结果里每条 hit 带 `channels` / `channelRanks` / `scores` / `rrfScore`，可以逐条对比。

**要观察**：`retrieval_runs`、`retrieval_hits`（每次检索留痕，便于对比）；页面 `/search`（三路/混合切换、过滤、高亮）。

**可以试的对照**：把查询换成和正文措辞完全不同的说法（例如"质保金上限"），观察 BM25 命中下降、向量通道是否还能拉回——这能直观看到"hash 向量不是语义模型"的局限。

### 实验 7：报告与导出的门禁

**目标**：理解"未复核/未审批禁止正式导出"。

```bash
RUN=$(curl -s "$API/v1/screening-runs?projectId=$PA" -H "X-Tenant-Id: $TA" \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)[0]["id"])')

RID=$(curl -s -X POST "$API/v1/projects/$PA/reports" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" -H "Content-Type: application/json" \
  -d "{\"templateId\":\"audit.finding-list\",\"screeningRunId\":\"$RUN\",\"title\":\"学习样例疑点清单\"}" \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# 未审批就导出 → 应被拒绝
curl -s -X POST "$API/v1/reports/$RID/export" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" -H "Content-Type: application/json" \
  -d '{"format":"docx"}'

# 提交复核 → 复核通过 → 审批通过 → 再导出
curl -s -X POST "$API/v1/reports/$RID/submit-review" -H "X-Tenant-Id: $TA" -H "Content-Type: application/json" -d '{}'
curl -s -X POST "$API/v1/reports/$RID/review"  -H "X-Tenant-Id: $TA" -H "Content-Type: application/json" -d '{"decision":"APPROVE"}'
curl -s -X POST "$API/v1/reports/$RID/approve" -H "X-Tenant-Id: $TA" -H "Content-Type: application/json" -d '{"decision":"APPROVE"}'
curl -s -X POST "$API/v1/reports/$RID/export"  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" \
  -H "Content-Type: application/json" -d '{"format":"pdf"}'
```

**预期（本次实测）**：

| 步骤 | 结果 |
|---|---|
| 未审批导出 | `409`，`{"error":{"code":"REPORT_NOT_APPROVED","message":"报告状态为 DRAFT，未完成复核与审批，禁止正式导出"}}` |
| 提交/复核/审批 | 三步均 `200` |
| docx 导出 | `status=SUCCEEDED`，`sizeBytes≈40 KB`，`fontMode="宋体（文档字体声明…）"`，`fontEmbedded=false` |
| pdf 导出 | `status=SUCCEEDED`，`sizeBytes≈7.6 KB`，`fontMode="cid:STSong-Light"`，`fontEmbedded=false` |

**要观察**：`reports`（状态机）、`report_versions`（每次生成一个版本 + `digest`）、`report_approvals`（复核/审批分别留痕）、`report_exports`（`sha256`、`watermark`、`fontMode`）。水印形如 `内部资料 · 租户 022e80c5 · 报告 bcc6f287 v1 · 2026-12-16T03:37:43+00:00`。

**已知缺陷（如实记录）**：PDF 用的是 `STSong-Light` CID 字体，**字体未嵌入**，跨平台可能出现缺字；这是已知问题，代码注释与导出记录里都显式标注 `fontEmbedded=false`，没有伪造成已嵌入。

### 实验 8：上传 v2、比对、应用与回退变更集

**目标**：理解"差异是派生、变更集是事务边界、结论只读"。

```bash
# 追加 v2
curl -s -X POST "$API/v1/projects/$PA/documents" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" \
  -F "file=@samples/工程采购管理办法-样例-v2.pdf" -F "docType=LAW" -F "documentId=$DOC" | tee var/upload2.json
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory .venv/bin/python -m worker.main --once
V2=$(python3 -c 'import json;print(json.load(open("var/upload2.json"))["versionId"])')

curl -s "$API/v1/documents/$DOC/versions/compare?fromVersionId=$VER&toVersionId=$V2" \
  -H "X-Tenant-Id: $TA" | python3 -c 'import sys,json;print(json.load(sys.stdin)["summary"])'

CS=$(curl -s -X POST "$API/v1/documents/$DOC/change-sets" \
  -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" -H "Content-Type: application/json" \
  -d "{\"fromVersionId\":\"$VER\",\"toVersionId\":\"$V2\",\"title\":\"学习样例变更集\"}" \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

curl -s -X POST "$API/v1/change-sets/$CS/apply" -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn" \
  -H "Content-Type: application/json" -d '{"force":true}'
curl -s -X POST "$API/v1/change-sets/$CS/rollback" -H "X-Tenant-Id: $TA" -H "X-Actor-Id: u-learn"
```

**预期（本次实测）**：summary `{"added":1,"modified":1,"repealed":1,"split":1,"merged":1,"total":5,"needsReview":2}`；apply `status=applied`，stats `{"clausesActivated":5,"clausesRepealed":5,"graphNodesUpdated":10,"indexPlaceholders":10}`；rollback `status=rolled_back`、`findingsChanged=0`。

**要观察**：`clause_diffs`（五类差异 + `needs_review`）、`change_sets` / `change_set_items`、`graph_snapshots`（含 digest）、`clause_validities`（ACTIVE/REPEALED）、`index_outbox`（PENDING → REVERTED）。页面：`/changes`。

---

## 6. 教学用替身：现在是什么、生产该换什么、换在哪

这一节是本指南最重要的部分之一：**跑得通 ≠ 生产可用**。下表每一行都给出真实的替换接口位置。

| 替身 | 现状 | 边界（会带来什么） | 生产建议 | 替换点 |
|---|---|---|---|---|
| 向量 | `local-hashing-tfidf-v1`，256 维，纯 Python（环境未装 numpy），`is_model=False` | 只有词面重合，同义改写召回不了；与 BM25 高度冗余；无 ANN，查询 `O(n·d)` | 真实 embedding（bge-m3 / multilingual-e5 等）+ pgvector HNSW 或 Qdrant | 实现 `EmbeddingProvider` 协议（`name` / `is_model` / `dimension` / `note` / `fit` / `embed`），见 `packages/retrieval/compliance_retrieval/embedding.py`；向量索引在 `vector.py` |
| 模型筛查 | `HeuristicModelProvider`（`provider=heuristic`，`is_model=False`）+ `NullModelProvider` | 结论是关键词/阈值启发式，不能对外称"AI 复核" | 内部 LLM 网关：JSON schema 约束输出 + 证据必填 + 过引用校验 | 实现 `ModelScreeningProvider.screen()`，见 `packages/screening/compliance_screening/providers.py`；provider 注册在 `apps/api/app/api/retrieval.py` 的 `PROVIDER_FACTORIES` |
| 身份认证 | `AUTH_MODE=header`（`X-Tenant-Id` + `X-Actor-Id`，角色按 ADMIN）；`token` 模式配合本地 Mock IdP（授权码 + PKCE，HS256） | 没有真实 IdP 的单点登录、没有 RS256/JWKS 验签（未安装 `cryptography`） | Keycloak / 企业 IdP；RS256 + JWKS 缓存与轮换 | `packages/security/compliance_security/{oidc,jwt}.py`；接口 `/v1/auth/{config,mock-login,authorize,token,me}`；配置项 `AUTH_MODE`、`OIDC_ISSUER`、`OIDC_JWKS_URI`、`OIDC_LOCAL_SECRET` 等（`packages/core/compliance_core/config.py`） |
| 图数据库 | `GRAPH_BACKEND=memory`：进程内 + 文件持久化（`var/memory-graph.json`），**不是图数据库** | 无事务、无并发保证、规模受限；接口与页面都会标 `memory` | Neo4j 5（适配层已写好）或其它 Cypher 兼容库 | `GRAPH_BACKEND=neo4j` + `NEO4J_URI/USER/PASSWORD`；实现见 `packages/core/compliance_core/graph/neo4j_store.py`，路由在 `graph/factory.py` |
| 关系库 | SQLite（WAL） | 单写者：本次第八阶段压测中 20 并发解析出现 8 个 `database is locked`（错误率 40%） | PostgreSQL 16（迁移已支持），并启用 RLS | `DATABASE_URL=postgresql+psycopg://…`；`packages/core/compliance_core/db.py`、`infra/migrations/` |
| 对象存储 | 本地文件系统（`var/objects`） | 单机、无副本、无预签名 URL | MinIO / S3 | `OBJECT_STORE_BACKEND=minio` + `MINIO_*`；适配器 `packages/ingestion/compliance_ingestion/objectstore.py` |
| BM25 | 纯 Python 实现 | 无倒排索引与分片 | OpenSearch（当前 `index_outbox` 只是占位） | `packages/retrieval/compliance_retrieval/bm25.py`，替换后由 `service.py` 的通道选择切换 |
| 规则执行 | 纯 Python 解释执行 | 规则数上千时未压测 | 保持自研（OPA/Drools 改造成本更高），补决策表与单测 | `packages/rules/compliance_rules/{dsl,operators,engine}.py` |

**关于 RLS 的额外说明**：迁移 `0008_tenant_rls.py` 生成了 `ENABLE`/`FORCE ROW LEVEL SECURITY` 与 `USING/WITH CHECK` 策略，但本环境没有 PostgreSQL，**只做了离线 DDL 断言**；SQLite 上 `apply_tenant_setting` 直接返回 False（有测试证明）。所以"租户隔离已验证"这句话目前只对仓储层与 API 层成立。

---

## 7. 术语表与学习顺序

### 7.1 术语表

| 术语 | 一句话解释 | 本项目对应 |
|---|---|---|
| 本体 Ontology | 领域里允许存在哪些类型、属性和关系 | `ontology.yaml`、`ontology_versions` |
| 实体 Entity | 文本中可指认的具体对象/值 | `entities`、`:Entity` |
| 三元组 Triple | 主谓宾结构的一条事实 | `extracted_triples` |
| 属性 Property | 实体自身的字段及约束 | `ontology_property_definitions`、`project_facts.attributes` |
| 业务键 Business Key | 判断"是否同一对象"的字段 | `businessKey`（如 `bidNo`） |
| 出处 Provenance | 结论来自哪份文件哪一段 | `clauses.page/bbox`、`evidence` JSON |
| 实体消歧 | 判断两个名字是否同一对象 | `fusion.py` 三步合并 |
| 图模式 Graph Schema | 图上允许的节点/边类型与属性 | `projection.py` 的固定写法 |
| 关系召回 | 用图上的边找相关条款 | `relation.py` |
| RRF | 多路结果按排名倒数求和融合 | `rrf.py`，k=60 |
| 质量闸门 | 写入前整批校验，有 ERROR 就拒 | `validation.py`、`build_batches` |
| 变更集 Change Set | 一组受影响的变更 + 快照，可整体应用/回退 | `change_sets`、`graph_snapshots` |
| 引用校验 Citation Check | 证据是否真实存在且坐标有效 | `citation.py`、`citation_checks` |
| FusedFinding | 双引擎结果融合后的结论 | `fused_findings` |
| GraphRAG | 图 + 检索增强生成的范式 | 本项目只有检索骨架，无生成 |

### 7.2 学习顺序建议

1. **先建立"正本 / 派生"直觉**：`models/clause.py` → `pipeline.py`。看懂这条，后面所有"为什么图能重建"都不再是问题。
2. **再学本体与校验**：`ontology.yaml` → `validation.py`。这是知识图谱里最像"数据库 schema"的部分，后端同学最容易上手。
3. **然后学抽取与融合**：`extraction.py` → `fusion.py`。注意这里没有模型，全靠规则与字符串对齐，正好用来理解"没有 LLM 时图谱怎么建"。
4. **接着学图**：`projection.py` → `graph/base.py` → `relation.py`。看过投影再读 Cypher，不会把图当黑盒。
5. **再学检索融合**：`bm25.py` / `vector.py` / `rrf.py` → `citation.py`。重点体会"召回"与"可引用"是两件事。
6. **最后学流程闭环**：`screening/runner.py` → `review.py` → `reports.py` → `changeset.py`。这部分是工程能力，和知识图谱理论关系不大，但对交付最关键。

### 7.3 三个常见误解（读这个项目时容易产生）

| 误解 | 事实 |
|---|---|
| "这个项目用了大模型" | 没有。抽取是规则，模型筛查是启发式，报告是模板渲染。所有相关字段都标了 `is_model=false`。 |
| "graph 后端是 Neo4j" | 本地默认 `memory` 桩；Neo4j 适配层已实现但**未连通验证**。`/readyz` 与页面都会标注真实状态。 |
| "有 RLS 就等于多租户安全已验证" | 目前只验证了仓储层与 API 层；PostgreSQL 上的 RLS 只有离线 DDL 断言。 |

---

## 8. 相关文档

- [架构说明](../architecture/overview.md)
- [接口清单](../api/rest.md)
- [规则 DSL 与引擎](../rules.md)
- [运维手册](../operations/runbook.md)
- [最终验收矩阵（20 个核心场景）](../acceptance/final.md)
- [同类开源项目对标与差距分析](../analysis/oss-benchmark.md)

> 本文的"本次实测"数据采集环境：Linux、Python 3.13、SQLite（WAL）+ `GRAPH_BACKEND=memory`、`AUTH_MODE=header`、单进程 uvicorn（验证时使用 8010 端口，命令与文中 8000 一致）、样例 PDF `samples/工程采购管理办法-样例.pdf` 与其 v2。ID 每次运行都会变化，数量级与状态值可复现。
