# 架构说明（第一至第三阶段）

## 1. 形态与边界

首版是**模块化单体 + 异步 Worker**，不是微服务：

```text
Vue3 控制台 (5173)
     │  /v1 代理
     ▼
FastAPI 单体 (8000) ──▶ PostgreSQL 16（业务正本）
     │                       tenants / users / projects / jobs / audit_logs
     ├──▶ Neo4j 5（图视图，可选，可重建）
     └──▶ （Redis / MinIO / OpenSearch 仅 Compose 就绪，未接入业务）

Worker（独立进程）──▶ 轮询 jobs 表 ──▶ handler 注册表 ──▶ 图存储 / 后续解析与筛查能力
```

设计原则的落地方式：

| 原则 | 本阶段落地 |
|---|---|
| 一个正本，多个视图 | 只有 PostgreSQL 存业务正本；Neo4j 中节点带 `tenant_id`，可随时清理重建，不承载唯一正文 |
| 先单体，后拆分 | API 与 Worker 共用 `compliance_core`，接口按服务边界组织（routers / repositories / domain_pack / graph） |
| 核心不写死领域名词 | `packages/core` 中不含"招标/投标/电力"等词；领域内容全部在 `domain-packs/audit` |
| 先配置，后代码 | 领域包通过 manifest + JSON Schema 契约接入；新增领域只需新增目录与 manifest，不改核心代码 |

## 2. 代码分层

```text
apps/api/app/
├── main.py           应用装配（CORS、路由、lifespan 资源）
├── deps.py           请求级会话、租户上下文（X-Tenant-Id）、图存储
├── errors.py         ApiError + 统一错误体 {error:{code,message}}
├── schemas.py        Pydantic v2（camelCase 对外，snake_case 对内）
└── api/              tenants / projects / jobs / graph / domain_packs / health

apps/worker/worker/
├── main.py           轮询、领取、状态迁移、审计留痕
└── handlers.py       处理器注册表（system.noop、graph.smoke）

packages/core/compliance_core/
├── models/           ORM 正本模型（SQLAlchemy 2.0 typed mapping）
├── repositories/     租户隔离仓储 + Worker 队列
├── job_state.py      状态机（唯一允许的迁移表）
├── domain_pack/      manifest Schema、loader、lock、CLI
└── graph/            GraphStore 协议 + Neo4j 实现 + memory 桩
```

依赖方向：`apps → compliance_core`，两个 app 之间不互相 import；`compliance_core` 不依赖 FastAPI。

## 3. 正本数据模型

```text
Tenant 1 ── n User
Tenant 1 ── n Project 1 ── n Job
Tenant 1 ── n AuditLog
```

- 所有业务表都带 `tenant_id`（`users`、`projects`、`jobs`、`audit_logs`），外键 `ON DELETE CASCADE`。
- 主键用 UUID 字符串（36），便于跨 PG / 测试库一致。
- 时间统一 `timestamptz` + UTC，应用侧 `datetime.now(timezone.utc)`。
- `jobs.payload/result` 为 JSON，是"可重试、可追溯"的最小依据；`attempts` 记录领取次数。

任务状态机（`compliance_core/job_state.py`）：

```text
QUEUED ──▶ RUNNING ──▶ SUCCEEDED
   │           ├─────▶ FAILED
   └───────────┴─────▶ CANCELLED
终态：SUCCEEDED / FAILED / CANCELLED（不可再迁移）
```

状态机是唯一判定入口：API 取消任务、Worker 置终态都必须过 `ensure_transition`，避免状态散落。
`Job.cancel()` 对终态任务显式抛错（API 返回 409），而状态机对"同状态"保持幂等，两者语义不同是有意设计。

## 4. 租户隔离策略

1. 入口：`require_tenant` 依赖解析 `X-Tenant-Id`，校验租户存在且 `ACTIVE`；缺失 400、不存在 404、停用 403。
2. 仓储：所有业务查询继承 `TenantScopedRepository`，`_scoped()` 只能产出已带 `tenant_id` 条件的 `select`，业务方法在其上叠加条件。
3. 出口：跨租户访问统一返回 404 通用文案，不返回 403，也不回显对方 ID，避免泄露对象存在性。
4. 图库：节点属性固定写 `tenant_id`，读取语句强制 `{tenant_id: $tenant_id}`；标签走白名单正则，值全部参数化。
5. 待加固：PostgreSQL RLS、OpenSearch 路由、MinIO 前缀、队列命名空间属于后续任务的统一隔离加固。

## 5. 领域包契约

`DomainPack` 配置模型字段（与设计文档 Task 1 一致）：

| 字段 | 含义 | 约束 |
|---|---|---|
| `packId` | 领域包标识 | `^[a-z][a-z0-9-]{1,63}$` |
| `version` | 语义化版本 | `MAJOR.MINOR.PATCH` |
| `ontologyRef` | 本体文件 | 包内相对路径 |
| `ruleTemplateRefs` | 规则模板列表 | 非空 |
| `promptRefs` | 提示词列表 | 非空 |
| `screeningFlowRef` | 筛查流程 | 包内相对路径 |
| `reportTemplateRefs` | 报告模板列表 | 非空 |

校验链路：`manifest.yaml` → JSON Schema（`additionalProperties: false`）→ Pydantic 模型 → 引用文件存在性/非空/越界检查 → sha256 版本锁。

版本锁 `manifest.lock.json` = `sha256(规范化 manifest + 每个引用文件 sha256)`。
运行期 `load_domain_pack(verify_lock=True)` 会拒绝：锁缺失、内容被改动、版本号与锁不一致。
这是"结论引用的规则/模板不可被静默替换"的第一道闸门，后续任务会把锁定版本号写入任务记录与结论。

## 6. 图存储适配

- `GraphStore` 协议：`ping()` / `upsert_node()` / `list_nodes()` / `close()`。
- `Neo4jGraphStore`：`MERGE (n:Label {tenant_id, node_key}) SET n += $props`，标签白名单 + 参数化值；
  连接失败不抛出到 UI 崩溃，而是返回 `GraphHealth(available=False, detail=真实错误)`。
- `MemoryGraphStore`：**不是图数据库**，仅用于无 Docker 环境跑通"API → 图存储 → 前端"链路；
  接口与页面都显式标注 `memory`，且进程内存储，多进程（API/Worker）之间不共享。
- 生产默认 `GRAPH_BACKEND=neo4j`；本阶段不做开放式图查询，只提供最小读写。

## 7. 文档接入与图谱投影（第二阶段）

```text
POST /v1/projects/{id}/documents
  └─ sha256 去重（tenant_id + sha256 唯一） → 对象存储 put → document_versions(v1..vN)
       └─ jobs(ingestion.pipeline) 202
            └─ Worker: parse → split → extract → persist → project
```

### 7.1 数据模型

| 表 | 作用 | 关键约束 |
|---|---|---|
| `documents` | 一份资料（跨版本稳定身份） | `tenant_id + project_id` 索引 |
| `document_versions` | 每次内容变化一个版本 | `unique(tenant_id, sha256)` 去重；`unique(document_id, version_no)`；`supersedes_version_id` 版本链 |
| `clauses` | 条款正本（章/节/条/项） | `parent_id` 自关联、`path` 物化路径、`page`+`bbox` 原文坐标、`char_start/char_end` |
| `entities` | 规则抽取的实体 | 偏移相对条款正文，`extractor` 记录来源 |
| `extracted_triples` | 候选/融合三元组 | `triple_status` 区分 `CANDIDATE`/`FUSED`，`evidence` 存页码+bbox+引文 |

设计取向：**条款是正本，实体/三元组/图都是派生**。重试解析会先删除该版本条款（外键级联删除实体与三元组），
再重放，因此同一版本可以反复解析而不产生重复数据。

### 7.2 坐标与溯源

- PDF：`page`（1 起）+ 行级 `bbox`，由 `ParsedDocument.locate(start, end)` 把字符区间映射回行盒并求并集。
- DOCX：`page=1`、`bbox=null`、`span.paragraph` 记录段落序号；解析 warnings 中明确说明"仅定位到段落"。
- 条款 `content` 为 `strip()` 后文本，`char_start` 指向原文起点；抽取器用 `abs_offset`（含前导空白补偿）
  计算绝对偏移，保证实体 offset 能回指到文档全文。

### 7.3 图谱 schema

```text
(:Document {tenant_id, node_key="{docId}:v{n}", document_id, version_no, title, page_count, clause_count})
(:Clause   {tenant_id, node_key=clauseId, document_id, version_no, clause_no, level, path, page, excerpt})
(:Entity   {tenant_id, node_key="{docId}:v{n}:{type}:{normalized}", document_id, version_no, entity_type, value})

(Document)-[:CONTAINS]->(Clause 顶级)
(Clause)-[:CONTAINS]->(Clause 子级)
(Clause)-[:MENTIONS {count}]->(Entity)
(Document vN)-[:SUPERSEDES]->(Document vN-1)
```

重放前按 `document_id + version_no` 清理（`delete_version_projection`），历史版本节点保留，
因此版本链在图上可见，而子图查询遇到 `SUPERSEDES` 只展示旧版本节点、不展开其条款。

`memory` 桩后端可把数据落到 `var/memory-graph.json` 并检测 mtime 重载，目的是让 API 与 Worker
两个进程在无 Docker 环境看到同一份图；它有并发与规模限制，**不是图数据库**。

## 8. 第三阶段新增组件

第三阶段在原有分层上增加“规则域”，仍然保持“正本 + 派生视图”：

```text
规则 DSL（YAML/JSON）──校验/冲突预检──▶ rule_definitions / rule_versions（PostgreSQL 正本，内容不可变）
                                                   │
project_facts（PostgreSQL 正本）───────────────────┤
                                                   ▼
                                       compliance_rules.RuleEngine
                                                   │  Finding（冻结 ruleVersionId + snapshot + checksum）
                                                   │  InferenceTrace（规则版本、事实、步骤、条款坐标）
                                                   ▼
                                     /v1/rules /v1/findings /v1/.../screenings
```

关键取舍：

- 规则版本内容不可变，状态（draft/active/disabled）单独切换；历史 Finding 引用旧版本，不随新版本改写。
- 同一对象同一疑点类型多条命中按 `priority` 裁决，采纳与抑制都写推理链，避免“只看到结论看不到竞争规则”。
- 法律依据坐标只从本租户条款库反查；查不到时明确标记 `resolved=false`，不编造页码或 bbox。
- 规则字段白名单放在领域包本体（`ontology.yaml#ruleFields`），核心代码不写死审计字段。

## 9. 第四阶段新增组件：动态更新

第四阶段增加“动态更新域”，核心是“差异是派生、变更集是事务边界、Finding 是只读正本”：

```text
DocumentVersion v1 / v2 ──▶ clause_diffs（五类差异，拆分/合并 needs_review）
                                   │
                                   ▼
                        impact：Clause → Entity/Triple → RuleVersion.legalBasis
                                   → Finding（protected）→ index_outbox
                                   │
                                   ▼
                 change_sets(draft) ──▶ graph_snapshots（受影响子图 + 条款效力状态）
                                   │
                         apply ────┼───▶ clause_validities（ACTIVE/REPEALED）
                                   │     GraphStore 节点属性（validity_status/change_set_id）
                                   │     index_outbox（PENDING）
                                   │
                         rollback ─┘───▶ 按快照恢复图与效力，索引 REVERTED，Finding 不变
```

关键取舍：

- **比对确定性与可解释**：`clause_no` 精确对齐 + `difflib` 正文相似度；拆分/合并/跨编号锚定必须人工确认。
- **快照是回退依据**：保存两个版本的 Document/Clause/Entity 子图、边和条款效力状态，带 SHA-256 digest。
- **图库非事务**：应用在数据库保存点内执行；任一步失败先按快照“删除并重建”图节点，再回滚保存点。
- **历史结论只读**：`Finding`/`InferenceTrace` 不参与变更集写入，影响清单只标记“引用旧版本”。
- **索引占位而非假成功**：OpenSearch 未接入时写 `index_outbox`，回退标记 REVERTED，不声称索引已更新。

## 10. 第五阶段新增组件：本体、质量闸门与融合

```text
Clause 正本 + 规则抽取（rule:v1）
   │  ① 组装候选集：条款索引 + 实体候选 + 三元组候选
   ▼
compliance_quality.evaluate_batch
   ├─ 本体约束：EntityType / PropertyDefinition / RelationType / ConstraintDefinition
   ├─ 一致性：悬空条款引用、端点缺失、错误端点类型、自环、重复 ID、未知类型
   ├─ 完整性：必填属性 / 业务键 / 端点缺失
   ├─ 格式：日期、金额、枚举、编号（正则）
   ▼
ValidationReport（ERROR 整批拒入）──┬─ BLOCKED：只保留条款正本 + 批次 + 报告，不写实体/三元组/图
                                   └─ PASSED
                                        │  ② 融合：名称规范化 → 强标识归并 → 字符串相似候选
                                        │           → 三元组去重 → 冲突标记（同 s/p 不同 o）
                                        ▼
                              fusion_candidates（PENDING，人工裁决）
                              entity_aliases / entity_merge_records（自动归并）
                                        │  ③ 写实体/三元组 + 文档投影 + ProjectEntity 批次投影
                                        ▼
                              build_batches=PROJECTED（图谱可用 build_batch_id 追溯）
```

关键取舍：

- **闸门先于写图**：批次通过前不写 `entities` / `extracted_triples` / 图节点，避免脏数据进入派生层。
- **本体是契约正本**：本体版本冻结完整定义（实体/属性/关系/约束），批次与报告引用具体版本；
  发布时只允许“新增可选字段/新增类型”，删除字段、改类型、可选改必填一律拒绝。
- **融合过程可解释**：自动归并记录依据（STRONG_ID / NORMALIZED_NAME / STRING_SIMILARITY），
  低置信候选与三元组冲突进入人工裁决，不静默覆盖。
- **图谱是派生视图**：批次投影节点带 `build_batch_id`；`memory` 桩与 Neo4j 共用 GraphStore 协议。
- **无模型依赖**：名称规范化与字符串相似度完全确定性；`EmbeddingProvider` 只是接口占位。

## 11. 第六阶段新增组件：混合检索、双引擎筛查与融合

```text
Clause 正本（含 page/bbox/paragraph_index）
   │
   ├─ ① 检索：compliance_retrieval
   │     BM25（纯 Python）──┐
   │     Vector（hash/TF-IDF）┼─ RRF 去重 + 截断 ─→ retrieval_hits
   │     Relation（图谱 MENTIONS/CONTAINS）┘
   │
Project Facts + Clauses
   │
   ├─ ② 双引擎：compliance_screening.run_dual_screening
   │     规则引擎（session 主线程） ──┐
   │     模型 provider（线程池并行） ─┴─ 故障隔离 ─→ screening_runs(engines/status)
   │
   ├─ ③ 引用校验：CitationValidator
   │     existence（clause_id + version，租户/项目）
   │     consistency（quote ⊂ 条款正文）
   │     coordinate（PDF page/bbox、DOCX paragraph）
   │       └─ accepted=false → 证据拒绝，不能作为放行依据
   │
   └─ ④ 融合：fuse_findings
         对齐键（环节/对象类型/对象键/疑点类型）+ 引用条款交集
         → ALIGNED（置信度提升）/ CONFLICT（人工复核）/ RULE_ONLY / MODEL_ONLY
         → fused_findings + model_findings + citation_checks
```

关键取舍：

- **检索可替换**：BM25 是纯 Python 实现，接口与 OpenSearch 对齐；向量通过 `EmbeddingProvider`
  协议替换，默认实现明确标注 `is_model=false`（hash/TF-IDF，不是 BGE）。
- **关系召回可降级**：图谱异常只影响 RELATION 通道，混合检索仍有 BM25/向量结果，并在
  diagnostics 记录错误。
- **故障隔离优先于一致性**：单引擎失败仍返回另一侧结论，运行状态 `DEGRADED`、融合结论
  `incomplete=true`；只有双引擎都失败才让任务 `FAILED`。
- **引用是放行门槛**：引用校验逐条落 `citation_checks`；失败证据不参与“一致结论”的判定，
  并把融合结论推到 `CONFLICT` + 人工复核。
- **模型是桩而非假模型**：启发式 provider 的 note 明确写出“不是大模型”，Null provider 用于
  验证不可用路径；测试 fixture 覆盖“带证据的模型 Finding”。

## 12. 第七阶段新增组件：人工复核、报告与运营闭环

```text
fused_findings（含 review_decision）
   │
   ├─ ① 复核：compliance_operations.review
   │     列表筛选（项目/环节/风险/复核状态/关键词）
   │     详情：条款正本 + 坐标 + 规则快照 + 推理链 + citation_checks
   │     动作：CONFIRM / FALSE_POSITIVE / SUPPLEMENT / REOPEN
   │       └─ review_records（操作人/时间/意见/from→to）+ review_batches
   │
   ├─ ② 报告：compliance_operations.templates + reports
   │     domain-packs/audit/report-templates/*.yaml（声明式变量与章节）
   │     generate → reports(DRAFT) + report_versions(模板快照/Findings 快照/正文/sha256)
   │     transition → PENDING_REVIEW → REVIEWED → APPROVED（report_approvals）
   │
   ├─ ③ 导出：compliance_operations.exporters
   │     docx(python-docx) / xlsx(openpyxl) / pdf(reportlab)
   │     水印 + SHA-256 + fontMode/fontEmbedded → report_exports
   │       └─ 未审批或疑点未复核 → 409；PDF 字体不可用 → UNAVAILABLE + 503
   │
   └─ ④ 统计：compliance_operations.stats
         规则命中 / 误报率 / 分布 / 高发主体 / 引擎一致性 / 误报回流规则
```

关键取舍：

- **报告是快照而非实时视图**：生成时冻结模板、Findings、复核结论与指纹；
  复核结论变化后必须重新生成版本，旧版本可对比、可审计、不可篡改。
- **两级放行门槛**：报告状态必须 `APPROVED`，且模板策略要求快照内疑点全部复核；
  两道门槛任一不满足都拒绝导出，避免“报告批了但疑点没看”。
- **导出必须可追溯**：每次导出都写 `report_exports`（格式、大小、水印、sha256、
  字体模式、操作人），下载接口校验租户与路径边界。
- **字体诚实标注**：PDF 优先嵌入 TTF；本机只有 CFF/TTC 时回退 CID 字体，并在导出记录
  写 `fontMode=cid:STSong-Light`、`fontEmbedded=false`，不宣称已嵌入。
- **统计口径显式返回**：`definitions` 随响应返回，避免“误报率”“一致性”口径漂移；
  规则命中去重后按 `ruleFindingIds` 归属到规则，实现误报回流。

## 13. 与后续任务的衔接点

| 后续任务 | 本阶段已预留的接口 |
|---|---|
| Task 2 文档接入与条款库 | `jobs` 的 `job_type` 约定 `<domain>.<action>`；`Project` 已绑定 `domain_pack_id` |
| Task 3 本体与抽取 | `DomainPack.ontologyRef` 与文件摘要；`knowledge.extraction.Extractor` 协议（模型抽取可插拔） |
| Task 4 规则引擎与动态更新 | Step 1–5 全部完成：DSL、五算子、版本/窗口/优先级/冲突、推理链、条款比对/影响/变更集/快照回退 |
| Task 5 筛查融合 | 已完成：混合检索 + 双引擎（规则/模型）+ 引用校验 + FusedFinding；真实向量模型待接入 |
| Task 6 报告与复核 | 已完成：复核工作台、报告模板/快照/版本对比、双级审批、三格式导出与运营统计；PDF 字体嵌入待本地 TTF |
| Task 7 安全运维 | 已完成：OIDC+PKCE（Mock IdP）、RBAC 权限点、审计扩展、traceId、Prometheus 指标与告警、压测脚本、20 场景验收矩阵；RLS 仅离线 DDL 校验，20 并发解析受 SQLite 单写者限制未达标 |

## 14. 第八阶段：安全与可观测性架构

### 14.1 认证与授权链路

```
请求 → TraceMiddleware（traceId）
     → require_tenant（Bearer → TokenVerifier → claims → 角色/权限；header 模式降级 ADMIN）
     → apply_tenant_setting（PostgreSQL RLS 上下文）
     → require_permission("review" | "report.approve" | ...)
     → 业务处理器（仓储层仍强制 tenant_id 过滤）
```

- **双模式**：`AUTH_MODE=header` 保持开发/测试零改动；`AUTH_MODE=token` 启用真实令牌流。
- **防御纵深**：令牌租户与请求头租户冲突直接 403；仓储层始终附加 `tenant_id`；
  PostgreSQL 再加 RLS（`FORCE`，应用账号也不能绕过）。
- **权限点即契约**：前后端共用同一组字符串；前端按 `permissions` 隐藏入口，
  后端仍是唯一裁决方。

### 14.2 审计与日志

- 审计与业务写操作同事务提交，`detail.traceId` 与响应头 `X-Trace-Id` 一致；
- 登录发生在租户上下文建立之前，因此登录接口先校验租户再 `SET LOCAL app.tenant_id`
  写审计；租户不存在时只写结构化日志（无法归属租户）；
- 结构化日志为 JSON Lines，字段固定，可直接接入 Loki/ELK。

### 14.3 指标与告警

- 进程内指标（HTTP）与数据库聚合指标（队列、解析耗时、引用拒绝、图写入失败、
  导出失败）在 `/metrics` 抓取时合并输出，跨进程也能看到真实值；
- 解析耗时写入 `document_versions.parse_duration_ms`，避免“Worker 内存指标 API 看不到”；
- 告警规则独立于应用代码（`infra/monitoring/alerts.yml`），阈值可按部署环境调整。

### 14.4 压测方法

`scripts/loadtest_task7.py` 以“真实 HTTP + 自动引导数据”的方式压测：复核查询走
列表接口，解析负载并发生成内容不同的 DOCX 上传并等待任务终态；输出环境、并发、
p50/p95/p99 与错误率。SQLite 单写者导致 20 并发解析未达标，瓶颈与数据写入验收文档。
