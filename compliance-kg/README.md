# compliance-kg · 通用合规知识图谱与审计筛查平台（第一至第七阶段）

第一阶段（Task 1「项目骨架与领域包契约」）+ 第二阶段（Task 2「文档接入到图谱投影的最小闭环」）+
第三阶段（Task 4 前 4 步「规则 DSL 与规则引擎」）+
第四阶段（Task 4 Step 5 / 动态更新流程「条款比对、影响分析、变更集、快照与回退」）+
第五阶段（Task 3「本体、抽取、融合与质量闸门」）+
第六阶段（Task 5「混合检索、双引擎筛查、引用校验与结果融合」）+
第七阶段（Task 6「人工复核、报告、审批导出与运营闭环」）的可运行实现：
模块化单体 API + 异步 Worker + Vue3 控制台，落地多租户正本模型、统一任务状态机、领域包契约与版本锁定、
文档上传 → 解析 → 条款树 → 规则抽取 → **质量闸门 → 融合** → 图谱投影 → 页面查看、
规则 DSL → 校验/冲突预检 → 规则版本 → 规则筛查 → Finding + 推理链 → 页面查看，
版本比对 → 影响分析 → 变更集 → 图谱快照 → 应用/整体回退 → 页面查看，
本体版本兼容 → 批次校验（一致性/完整性/格式）→ 整批拒入 → 修复重跑 → 实体归并/冲突裁决 → 页面查看，
混合检索（BM25/向量/关系）→ 双引擎筛查 → 引用校验 → FusedFinding → 页面查看，
以及复核工作台 → 报告模板/版本快照 → 复核审批 → Word/Excel/PDF 导出 → 运营统计与误报回流。

> 本目录是新增内容，不与仓库根目录其他目录（`miniapp/`、`web/`、`backend/`、`docs/`）产生任何耦合。
> 本阶段**不接入模型服务、不调用任何公网大模型**；所有结论以本地实际运行的 SQLite + memory 图桩为准。

## 1. 目录结构

```text
compliance-kg/
├── apps/
│   ├── api/                 # FastAPI 模块化单体（端口 8000）
│   │   └── app/{main.py, deps.py, errors.py, schemas.py, api/*.py}
│   ├── worker/              # 异步任务执行器（轮询任务表）
│   │   └── worker/{main.py, handlers.py}
│   └── web/                 # Vue3 + TS + Element Plus 控制台（端口 5173）
├── packages/core/           # 核心包 compliance_core
│   └── compliance_core/
│       ├── models/          # 租户、用户、项目、任务、审计日志、文档/版本/条款/实体/三元组
│       ├── repositories/    # 租户隔离仓储 + Worker 队列
│       ├── domain_pack/     # manifest Schema、加载、校验、版本锁、CLI
│       ├── graph/           # 图存储适配（neo4j / memory 桩）
│       ├── config.py        # 环境变量配置（API 与 Worker 共用）
│       ├── db.py            # 引擎/会话/健康检查
│       ├── enums.py         # JobStatus 等统一枚举
│       └── job_state.py     # 任务状态机
├── packages/ingestion/      # compliance_ingestion：对象存储、PDF/DOCX 解析、条款切分、流水线
├── packages/knowledge/      # compliance_knowledge：规则抽取、融合、图谱投影与子图
├── packages/rules/          # compliance_rules：规则 DSL、五算子、校验/冲突预检、规则引擎
├── packages/changes/        # compliance_changes：条款比对、影响分析、变更集、快照与回退
├── packages/quality/        # compliance_quality：本体契约、质量闸门、融合、人工裁决
├── packages/retrieval/      # compliance_retrieval：BM25/向量/关系召回、RRF、引用校验
├── packages/screening/      # compliance_screening：模型 provider、双引擎容错、结果融合
├── packages/operations/     # compliance_operations：复核、报告、导出、运营统计
├── samples/                 # 自拟样例（v1/v2 PDF/DOCX + 项目事实 + quality/bad/good 候选集）
├── domain-packs/audit/      # 首个领域包（审计）
│   ├── manifest.yaml + manifest.lock.json
│   ├── ontology/ rule-templates/ prompts/ screening-flow/ report-templates/
├── infra/
│   ├── compose/             # PostgreSQL16 / Neo4j5 / Redis / MinIO / OpenSearch
│   └── migrations/          # Alembic 迁移（0001_initial ~ 0007_review_reports）
├── tests/{unit,integration}/ # 单元 + 集成测试
└── docs/{architecture,api,operations,acceptance}/
```

## 2. 快速启动

前置：Python 3.11+、Node 18+；需要 PostgreSQL 16 与 Neo4j 5 时用 Docker Compose 启动。

```bash
cd compliance-kg

# 1) 安装后端依赖（含 dev）
make install                      # 等价于 python -m venv .venv && pip install -e ".[dev]"

# 2) 启动依赖服务（PostgreSQL 16 / Neo4j 5 / Redis / MinIO / OpenSearch）
cp infra/compose/.env.example infra/compose/.env       # 可选，覆盖端口与密码
make compose-up

# 3) 建表（业务正本）
cp .env.example .env              # 按需修改 DATABASE_URL / NEO4J_*
set -a && . ./.env && set +a
make migrate

# 4) 启动 API 与 Worker（两个终端）
make api                          # http://127.0.0.1:8000/docs
make worker

# 5) 启动前端控制台
make web-install
make web-dev                      # http://127.0.0.1:5173/
```

领域包版本锁（修改 manifest 或被引用文件后必须重算）：

```bash
make validate-pack    # 校验 Schema + 引用文件
make lock-pack        # 写入 domain-packs/audit/manifest.lock.json
```

无 Docker 的本地快速验证（仅 SQLite + 内存图桩，**不能**当作 PG/Neo4j 已验证）：

```bash
mkdir -p var
DATABASE_URL=sqlite:///./var/dev.db .venv/bin/alembic upgrade head
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory make api
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory .venv/bin/python -m worker.main --once
```

## 3. 本阶段实测结果（2026-12-15，本次执行环境）

| 项 | 命令/方式 | 结果 |
|---|---|---|
| 后端依赖安装 | `pip install -e ".[dev]"` | 通过（Python 3.13.5、FastAPI 0.141.1、SQLAlchemy 2.0.51、Pydantic 2.13.4） |
| 单元 + 集成测试 | `pytest` | **59 passed, 4 skipped**（4 个跳过均为 Neo4j 集成用例，原因见下） |
| 迁移（PostgreSQL 方言 DDL） | `alembic upgrade head --sql` | 通过，生成 103 行 DDL，含 5 张表、状态 CHECK、唯一约束 |
| 迁移（实际执行） | `alembic upgrade head`（SQLite）+ 降级 | 通过（建表/回滚在 `tests/integration/test_migrations.py` 中断言） |
| API 实跑 | uvicorn（SQLite 正本 + memory 图桩） | 通过：`/healthz` 200、`/readyz` 200 |
| 租户隔离 | curl 双租户流程 | 通过：列表互不可见、跨租户详情 404、缺租户头 400 |
| 任务异步 | 创建任务 202 → worker 执行 → SUCCEEDED | 通过，审计日志 `job.created/started/finished` 落库 |
| Worker | `python -m worker.main --once` | 通过，处理 1 个任务，状态 QUEUED→RUNNING→SUCCEEDED |
| 前端构建 | `npm run build`（vue-tsc + vite） | 通过 |
| 前端实跑 | Vite dev server + 浏览器访问 | 通过：项目列表页展示真实项目与任务，图谱冒烟页写入并读回节点 |
| **PostgreSQL 16 服务** | `docker compose up` | **未运行**：本环境无 `docker` 命令，PG 只做了离线 DDL 与 SQLite 等价执行 |
| **Neo4j 5 服务** | `GRAPH_BACKEND=neo4j` 实跑 | **不可用**：`bolt://127.0.0.1:7687 Connection refused`；`/readyz` 返回 503，写节点返回 503 `GRAPH_UNAVAILABLE` |
| Redis / MinIO / OpenSearch | 仅 Compose 配置 | **未启动、未接入业务** |

第二阶段（文档 → 图谱闭环）实测：

| 项 | 命令/方式 | 结果 |
|---|---|---|
| 测试总数 | `pytest` | **87 passed, 6 skipped**（跳过均为 Neo4j 集成用例） |
| 迁移 0002 | `alembic upgrade head`（SQLite 实跑）+ PG 离线 DDL | 通过，新增 5 张表；PG 离线 DDL 共 239 行 |
| 样例 PDF 解析 | `samples/工程采购管理办法-样例.pdf`（2 页） | 通过：pymupdf、2 页、行级 bbox 覆盖两页 |
| 样例 DOCX 解析 | `samples/工程采购管理办法-样例.docx` | 通过：python-docx、20 条条款、定位到段落（无 bbox，已写入 warning） |
| 条款切分 | 章/节/条/项 四级 | 通过：20 条条款，父子关系与物化路径正确 |
| 上传与异步解析 | `POST /v1/projects/{id}/documents` → worker | 通过：202 + jobId，解析后 `parseStatus=SUCCEEDED` |
| 重复检测 | 同文件二次上传 | 通过：`200 duplicate=true`，不新建版本、不建任务 |
| 版本链 | DOCX 追加为 v2 | 通过：`versionNo=2`、`supersedesVersionId=v1`，图中出现 `SUPERSEDES` |
| 规则抽取 | `rule:v1` | 通过：20 条款 → 39 实体 / 39 候选三元组 / 39 融合三元组（DOCX 版） |
| 图谱投影 | memory 桩（文件持久化） | 通过：60 节点 / 60 关系，含 Document/Clause/Entity 与 CONTAINS/MENTIONS/SUPERSEDES |
| 子图接口 | `GET /v1/graph/documents/{id}/subgraph?depth=4` | 通过：58 节点 / 57 关系（当前版本 20 条款 + 36 实体 + 2 文档版本） |
| 前端页面 | 文档与条款 / 图谱视图 | 通过：浏览器实测条款树、条款正文与坐标、实体表、SVG 图可视化 |
| **Neo4j 图投影** | `GRAPH_BACKEND=neo4j` | **未验证**：服务未启动；`memory` 桩带文件持久化，仅用于本地链路 |

结论：PostgreSQL / Neo4j 的**代码与配置就绪但服务未启动**，图库读写只验证了适配层与失败路径；
`memory` 图桩后端返回的 `backend: "memory"` 与前端黄色横幅都在提示"这不是 Neo4j"。

## 4. 验证步骤

```bash
# 全部测试（Neo4j 用例自动跳过并打印原因）
make test

# 有 Neo4j 服务后运行图库读写集成测试
NEO4J_TEST_URI=bolt://127.0.0.1:7687 NEO4J_TEST_PASSWORD=compliance-kg \
  .venv/bin/python -m pytest tests/integration/test_neo4j_graph.py -v

# 迁移产出的 PostgreSQL DDL
make migrate-offline && head -40 var/schema.sql
```

接口冒烟（服务启动后）：

```bash
API=http://127.0.0.1:8000
TA=$(curl -s -X POST $API/v1/tenants -H 'Content-Type: application/json' \
      -d '{"name":"甲公司审计部","slug":"tenant-a"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
TB=$(curl -s -X POST $API/v1/tenants -H 'Content-Type: application/json' \
      -d '{"name":"乙公司审计部","slug":"tenant-b"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

PA=$(curl -s -X POST $API/v1/projects -H 'Content-Type: application/json' -H "X-Tenant-Id: $TA" \
      -d '{"name":"某风电场工程审计","code":"PRJ-A-001"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

curl -s $API/v1/projects -H "X-Tenant-Id: $TA"          # 只返回 A 的项目
curl -s -o /dev/null -w '%{http_code}\n' $API/v1/projects/$PA -H "X-Tenant-Id: $TB"   # 404
curl -s -i -X POST $API/v1/projects/$PA/jobs -H 'Content-Type: application/json' -H "X-Tenant-Id: $TA" \
     -d '{"jobType":"system.noop","payload":{}}' | head -1                             # 202
curl -s $API/v1/domain-packs | head -c 300                                             # manifest + digest + locked
curl -s $API/v1/graph/health                                                           # 图库真实状态
```

## 5. 当前完成与未完成边界

**已完成**

1. `apps/api`、`apps/worker`、`apps/web`、`packages/core`、`domain-packs/audit`、`infra/compose`、`tests`、`docs` 骨架。
2. 正本模型与迁移：`tenants`、`users`、`projects`、`jobs`、`audit_logs`；任务状态枚举 `QUEUED/RUNNING/SUCCEEDED/FAILED/CANCELLED` 与状态机。
3. 租户隔离：仓储层强制 `tenant_id` 过滤，跨租户一律 404；用例覆盖列表、详情、任务、图节点。
4. 领域包契约：`packId`、`version`、`ontologyRef`、`ruleTemplateRefs`、`promptRefs`、`screeningFlowRef`、`reportTemplateRefs`；JSON Schema 校验、引用文件校验、路径越界防护、sha256 版本锁与篡改检测。
5. 基础 API：创建租户、创建项目、按租户查询项目、创建任务（202 + 任务 ID）、查询/取消任务、图库健康与最小读写、领域包查看与校验。
6. 图存储适配：Neo4j 5 参数化 Cypher + 标签白名单 + 按租户过滤；失败时明确 503 并给出原因。
7. 控制台：项目列表（含最近任务状态轮询）+ 图谱冒烟页（连通性、写节点、按租户读节点）。
8. 测试与文档：租户隔离、manifest 校验、迁移、Neo4j 集成（无服务跳过）、启动与验收说明。

**未完成 / 明确不承诺**

1. **PostgreSQL 未在真实实例上运行过迁移**：本环境无 Docker；已用离线 PG DDL + SQLite 实际执行作为替代证据。
2. **Neo4j 未连通**：图库读写集成测试跳过；`memory` 后端只用于无 Docker 的链路冒烟。
3. 未实现 PostgreSQL 行级安全（RLS），跨租户防护当前依赖应用层仓储 + 测试；属于 Task 7 加固项。
4. 未接入 OIDC/RBAC/ABAC：租户与操作人由 `X-Tenant-Id` / `X-Actor-Id` 请求头声明。
5. 未实现幂等键、重试退避、`FOR UPDATE SKIP LOCKED` 多 Worker 抢占；Worker 为单实例轮询。
6. 未接入 Redis / MinIO / OpenSearch 业务能力（仅 Compose 配置与健康检查）；未做文档解析、条款库、抽取、规则引擎、筛查、复核、报告（Task 2–6）。
7. 未调用任何模型服务；`prompts/` 仅是版本化登记的提示词模板。
8. 领域包只做了"加载 + 校验 + 锁定"，未实现多版本共存与灰度切换。

## 6. 第二阶段：文档 → 图谱闭环

### 6.1 已实现的链路

```text
上传 PDF/DOCX
   │  ① SHA-256 指纹 + 同租户重复检测（重复→200，不建版本、不建任务）
   ▼
对象存储（默认本地文件系统，可切 MinIO）→ documents / document_versions（版本链）
   │  ② 建 ingestion.pipeline 任务（202 + jobId）
   ▼
Worker：读对象 → 解析（PyMuPDF 页码+bbox / python-docx 段落序号）
   │  ③ 条款切分：章 / 节 / 条 / 项，保留 clause_no、正文、页码、bbox、物化路径
   │  ④ 规则抽取 rule:v1：法规名、条款编号、主体、金额、日期、义务、禁止 → 候选三元组 → 融合三元组
   │  ⑤ 图谱投影：Document -CONTAINS→ Clause -MENTIONS→ Entity；新版本 -SUPERSEDES→ 旧版本
   ▼
页面：文档列表/解析状态 → 条款树 → 条款详情（原文 + 坐标 + 实体 + 三元组）→ 图谱视图
```

设计上的两个关键取舍：

- **条款是正本，图是视图**：`clauses` 表保存条款正文与坐标，Neo4j 里的节点可随时按 `document_id + version_no`
  清理重建（重试解析即走这条路），不会出现"图上改了但正本没改"。
- **版本链独立于解析**：`document_versions.supersedes_version_id` 在入库时就确定，图上的 `SUPERSEDES`
  只是把它投影出来；子图遍历遇到 `SUPERSEDES` 只展示旧版本节点本身，不展开旧版本条款，
  避免"当前版本"与历史条款混在一起。

### 6.2 新增接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/projects/{projectId}/documents` | 上传 PDF/DOCX（multipart：`file`、`docType`、`title`、`documentId`），202 + jobId；重复文件 200 |
| GET | `/v1/documents?projectId` | 文档列表（含当前版本解析状态） |
| GET | `/v1/documents/{documentId}` | 文档详情 + 版本链 |
| GET | `/v1/documents/{documentId}/clauses` | 条款树（`versionId` 可选） |
| GET | `/v1/clauses/{clauseId}` | 条款详情：正文、页码、bbox、实体、候选/融合三元组 |
| POST | `/v1/documents/{documentId}/versions/{versionId}/retry` | 异常队列重试（202） |
| GET | `/v1/graph/documents/{documentId}/subgraph?depth=4` | 按文档取子图 |
| GET | `/v1/graph/clauses/{clauseId}/subgraph?depth=2` | 按条款取子图 |

### 6.3 本地无 Docker 的端到端演示

```bash
# 0) 迁移（示例用 SQLite 充当正本；生产请用 PostgreSQL）
mkdir -p var
DATABASE_URL=sqlite:///./var/dev.db .venv/bin/alembic upgrade head

# 1) 启动 API（memory 图桩会把数据落到 var/memory-graph.json，便于 API 与 Worker 共享）
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory make api

# 2) 造数据：租户 + 项目
API=http://127.0.0.1:8000
TA=$(curl -s -X POST $API/v1/tenants -H 'Content-Type: application/json'      -d '{"name":"甲公司审计部","slug":"tenant-a"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
PA=$(curl -s -X POST $API/v1/projects -H 'Content-Type: application/json' -H "X-Tenant-Id: $TA"      -d '{"name":"某风电场工程审计","code":"PRJ-A-001"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# 3) 上传样例并跑一次 Worker
curl -s -X POST $API/v1/projects/$PA/documents -H "X-Tenant-Id: $TA"      -F "file=@samples/工程采购管理办法-样例.pdf" -F "docType=REGULATION"
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory .venv/bin/python -m worker.main --once

# 4) 校验
curl -s $API/v1/documents -H "X-Tenant-Id: $TA"
curl -s $API/v1/documents/<documentId>/clauses -H "X-Tenant-Id: $TA"
curl -s "$API/v1/graph/documents/<documentId>/subgraph?depth=4" -H "X-Tenant-Id: $TA"
```

样例文件可用 `python samples/build_samples.py` 重新生成（内容为自拟虚构，非真实法规）。

### 6.4 已知限制（第二阶段）

1. **Neo4j 未连通**：图投影只在 `memory` 桩上验证；桩带 JSON 文件持久化与 mtime 重载，是为了让
   API/Worker 两个进程看到同一份图，**不是图数据库**，并发与规模均不适用。
2. **DOCX 无精确坐标**：仅能定位到段落序号（`page=1`、`bbox=null`），解析结果里会写 warning；
   PDF 才有行级 bbox。
3. **规则抽取是基线**：主体识别仍可能误判（例如未以"本/该"开头但含"公司"的短语），
   金额与日期只识别显式写法；未做指代消解、跨条款实体对齐。模型抽取只留了 `Extractor` 协议与
   `NullModelExtractor`（调用即报错），本阶段不接任何模型。
4. **未做 OCR**：扫描版 PDF 解析会失败并进入异常队列（`PDF 未提取到文本`）。
5. **重复检测按租户全局**：同一份文件无法同时挂到两个项目；跨项目复用需要新的"引用"语义（未实现）。
6. **子图查询是受限 BFS**：按深度逐层展开、最多 300 节点，未做图算法查询与分页。

## 7. 第三阶段：规则 DSL 与规则引擎

### 7.1 链路

```text
规则模板（domain-packs/audit/rule-templates/*.yaml，6 条）
   │  ① JSON Schema + 算子/字段白名单 + 静态检查
   │  ② 样例事实试跑（samples/project-facts.sample.json）
   │  ③ 冲突预检（同对象 + 同疑点类型 + 条件重叠 → 提示优先级）
   ▼
POST /v1/rules/versions（201；内容不可变，同 ruleId+version 重复 409）
   ▼
POST /v1/projects/{id}/facts（或 /facts/sample 导入内置样例 9 条对象事实）
   ▼
POST /v1/projects/{id}/screenings → 202 + jobId → Worker `rule.screening`
   │  ④ 按租户读取规则版本 + 项目事实；禁用/草稿/过期/条件不匹配 → 跳过并记录原因
   │  ⑤ 五个白名单算子执行；命中形成候选
   │  ⑥ 同 (对象, 疑点类型) 多规则命中 → priority 降序裁决，其余 SUPPRESSED 留痕
   │  ⑦ 写 Finding（冻结 ruleVersionId + ruleSnapshot + checksum + 条款坐标）
   │     与 InferenceTrace（规则版本、事实快照、判断步骤、条款出处与坐标）
   ▼
页面：规则管理 / 规则筛查与疑点（详情 + 推理链）
```

### 7.2 规则 DSL 与算子

字段与设计文档一致：`ruleId`、`version`、`name`、`domainPack`、`applicableCondition`、
`judgementLogic`、`conclusion`、`legalBasis`、`priority`、`effectiveFrom`、`effectiveTo`、`status`。
只允许五个算子，参数只接受“字段路径 + 字面量 + 系数”，不执行表达式或脚本：

| 算子 | 参数（白名单） | 命中条件 |
|---|---|---|
| `numeric_compare` | left、right、multiplier、comparison、tolerance、onMissing | 数值比较不满足（如保证金 > 控制价 × 2%） |
| `time_compare` | left、right、comparison、toleranceDays、onMissing | 时间比较不满足（如资质到期日早于开标日、签约超 30 日） |
| `consistency` | left、right、tolerance、toleranceRate、onMissing | 两值差异超过绝对/相对容差（如发票与合同金额不一致） |
| `existence` | field、required、expected、onMissing | 必填字段缺失或期望值不匹配（如中标人资质证书编号缺失） |
| `path` | relation、toType、toKey、maxHops(1-3)、onMissing | 图上门路径未找到（按租户过滤，BFS 最多 3 跳） |

字段白名单来自 `domain-packs/audit/ontology/ontology.yaml` 的 `ruleFields`；
数值支持千分位、百分号、万元/亿元，日期支持 ISO 与 `YYYY年M月D日`。

### 7.3 校验与冲突预检

`POST /v1/rules/{ruleId}/validate` 返回：

- `errors`：Schema、算子/参数白名单、字段白名单、生效窗口、版本号等错误；
- `warnings`：描述模板未知占位符、条款引用格式等提示；
- `conflicts`：与已有 active 规则对象类型/疑点类型相同且阶段、项目类型重叠时给出提示，
  **不阻断创建**，由人工确认优先级；
- `dryRun`：对内置样例事实（或请求传入的 `sampleFacts`）试跑，输出对象数、适用数、命中数、
  每个对象的判断步骤。

### 7.4 版本、优先级与历史冻结

- 规则内容不可变：`POST /v1/rules/versions` 只新增版本；同 `ruleId+version` 返回 409；
- `POST /v1/rules/{ruleId}/versions/{version}/status` 只切换 `draft/active/disabled`；
- 筛查默认取每个 `ruleId` 的最新版本，只有 `active` 且命中生效窗口才执行；
- `Finding` 保存命中的 `ruleVersionId`、完整 `ruleSnapshot` 与 `ruleChecksum`，
  后续新建版本/禁用规则**不会改写历史结论**；
- 同一对象同一疑点类型多条命中时按 `priority` 数值降序裁决（数值大者优先），
  未采纳的规则仍写 `InferenceTrace(decision=SUPPRESSED, suppressedByTraceId=...)`。

### 7.5 新增接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/rules/versions` | 创建规则版本（201；重复 409；校验失败 422 + details） |
| POST | `/v1/rules/{ruleId}/validate` | 校验 + 样例试跑 + 冲突预检（不落库） |
| GET | `/v1/rules` | 规则列表（最新版本、优先级、疑点类型、版本数、状态） |
| GET | `/v1/rules/{ruleId}` | 规则详情与全部版本 |
| POST | `/v1/rules/{ruleId}/versions/{version}/status` | 启用/禁用（不修改内容） |
| POST | `/v1/projects/{projectId}/facts` | 导入项目事实（按 objectType+objectKey upsert，可整体替换） |
| POST | `/v1/projects/{projectId}/facts/sample` | 导入内置样例事实（9 条，整体替换） |
| GET | `/v1/projects/{projectId}/facts` | 查询项目事实 |
| POST | `/v1/projects/{projectId}/screenings` | 发起规则筛查（202 + jobId） |
| GET | `/v1/findings?projectId&jobId&riskLevel&status` | 疑点列表 |
| GET | `/v1/findings/{findingId}` | 疑点详情 + 冻结规则版本 + 条款依据 + 全部竞争推理链 |
| GET | `/v1/findings/{findingId}/trace` | 推理链（SELECTED / SUPPRESSED、步骤、条款坐标） |

### 7.6 本地端到端演示

```bash
# 0) 迁移（SQLite 本地演示；生产用 PostgreSQL）
DATABASE_URL=sqlite:///./var/dev.db .venv/bin/alembic upgrade head

# 1) 启动 API 与前端
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory make api
cd apps/web && npm run dev            # http://127.0.0.1:5173/rules 与 /findings

# 2) 创建租户/项目后，导入 6 条规则（YAML → JSON 后 POST /v1/rules/versions）
#    或直接使用页面「规则管理 → 新建规则版本 → 填充示例」
# 3) 页面「筛查与疑点 → 导入内置样例事实 → 发起规则筛查」，
#    或命令行：
curl -X POST $API/v1/projects/$PA/facts/sample -H "X-Tenant-Id: $TA"
curl -X POST $API/v1/projects/$PA/screenings -H "X-Tenant-Id: $TA" -H 'Content-Type: application/json' -d '{}'
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory .venv/bin/python -m worker.main --max-jobs 2

# 4) 查询
curl -s "$API/v1/findings?projectId=$PA" -H "X-Tenant-Id: $TA"
curl -s $API/v1/findings/<findingId>/trace -H "X-Tenant-Id: $TA"
```

### 7.7 本阶段实测结果（2026-12-15，本次执行环境）

| 项 | 命令/方式 | 结果 |
|---|---|---|
| 全量测试 | `.venv/bin/python -m pytest -q` | **114 passed, 6 skipped**（6 个跳过均为 Neo4j 集成用例） |
| 迁移 0003 | SQLite 实际 `alembic upgrade head` | 通过，新增 5 张表；PG 离线 DDL 共 399 行 |
| 规则模板校验 | 6 条 `rule-templates/*.yaml` + 样例事实 | 6 条全部 valid，每条各命中 1 个样例对象 |
| 首次筛查 | 6 条规则 + 9 条事实 + 样例 PDF | `evaluatedRules=6`、`hits=6`、`findings=6`、`suppressed=0`、`traces=6` |
| 法律依据坐标 | `GET /v1/findings/{id}/trace` | `工程采购管理办法#第五条` → `page=2`、`bbox=[56.0,155.54,361.08,169.91]`；外部法规标注未定位 |
| 冲突预检 | 新建 1.5% 内控规则 | 返回与 `AUDIT-BID-BOND-001` 的冲突提示，仍允许创建 |
| 优先级裁决 | 内控规则 priority=200，保证金 1.1.0 priority=100 | BID-2026-001 采纳内控规则；保证金规则 trace `SUPPRESSED`、`suppressedByTraceId` 指向采纳链、末步 `priority_arbitration` |
| 历史冻结 | 创建 1.1.0 后查旧 Finding | 仍为 `1.0.0` + 原 checksum，`ruleSnapshot.version=1.0.0` |
| 禁用/过期 | 禁用内控规则 + 创建过期规则后再筛查 | `skippedRules` 返回 `RULE_DISABLED`、`RULE_EXPIRED`，其余规则正常执行 |
| 跨租户 | 乙租户查甲的规则/疑点/推理链 | 列表 `[]`；详情与 trace 均 `404` |
| 前端页面 | 浏览器实测 `/rules`、`/findings` | 通过：规则版本与不可变 JSON、疑点详情、条款页码/bbox、SELECTED 推理步骤均可见 |
| PostgreSQL / Neo4j 服务 | 真实实例 | **仍未启动**：本环境无 Docker；PG 只有离线 DDL + SQLite 等价执行，Neo4j 用例跳过 |

### 7.8 已知限制（第三阶段）

1. **规则编辑页只解析 JSON**：后端同时支持 YAML/JSON，但前端未引入 YAML 解析库，
   YAML 需通过 API/CLI 提交；页面提供「填充示例」。
2. **条款比对、影响分析、变更集、快照与整体回退已在第四阶段实现**，见第 8 节。
3. **规则执行是单进程 Worker**：无 `FOR UPDATE SKIP LOCKED`、无重试退避与分布式锁；
   重复发起筛查会产生新的 Finding（历史记录保留，不做覆盖）。
4. **路径算子未接入样例规则**：实现与测试已覆盖（含租户隔离），但 6 条领域包规则只用到前四个算子。
5. **法律依据定位依赖本租户条款库**：仅能解析已上传并解析成功的文档条款；
   外部法规未入库时如实标记“未定位”，不会伪造坐标。
6. **未实现复核、报告、模型筛查**（Task 5/6）；`Finding.status` 目前固定 `OPEN`。

## 8. 第四阶段：条款比对、影响分析、变更集、快照与回退

对应设计文档 Task 4 Step 5 与「动态更新流程」第 2–9 步。新增包 `packages/changes/compliance_changes/`，
新增表（迁移 `0004_changes_snapshots`）：`clause_diffs`、`change_sets`、`change_set_items`、
`graph_snapshots`、`clause_validities`、`index_outbox`。

### 8.1 版本比对（五类差异）

`GET /v1/documents/{id}/versions/compare?fromVersionId=&toVersionId=`

1. 同 `clause_no` 先配对，正文相似度 ≥ 0.985 视为未变化（不输出）；
2. 剩余旧条款被某个已配对的新条款正文覆盖 → `MERGED`（如 v2 第十一条合并原第十一条+第十二条）；
3. 剩余新条款被某个已配对的旧条款正文覆盖 → `SPLIT`（如 v2 第七条拆出第七条之一）；
4. 剩余新旧条款按正文相似度 ≥ 0.70 跨编号锚定 → `MODIFIED`（编号变化，标记需人工确认）；
5. 仍未锚定 → 旧条款 `REPEALED`、新条款 `ADDED`。

拆分/合并与跨编号锚定一律 `needsReview=true`，进入人工确认队列。
比对基于 `difflib.SequenceMatcher`，完全确定性、可复现，不调用任何模型。
样例 v1/v2 实测输出：新增 1、修改 1、废止 1、拆分 1、合并 1，待确认 2。

### 8.2 影响分析

`GET /v1/documents/{id}/impact-preview?fromVersionId=&toVersionId=`

沿「变更条款 → Entity/ExtractedTriple → RuleVersion.legalBasis.clauseRefs（标题#条款号）→
历史 Finding（规则版本或证据条款命中）→ 索引占位」遍历，输出影响清单：
对象、类型、数量、是否受保护。历史 Finding 标记 `protected=true`、`referencesOldVersion=true`、只读，
应用/回退都不会修改 Finding 或 InferenceTrace。

### 8.3 变更集、应用与回退

| 接口 | 说明 |
|---|---|
| `POST /v1/documents/{id}/change-sets` | 创建 draft：差异 + 影响清单 + 图谱快照一次落库 |
| `GET /v1/change-sets` | 按文档/项目/状态查询 |
| `GET /v1/change-sets/{id}` | 详情（差异、影响项、快照、索引占位） |
| `POST /v1/change-sets/{id}/apply` | 应用：条款效力 + 图谱投影属性 + 索引占位；失败整体回滚；幂等 |
| `POST /v1/change-sets/{id}/rollback` | 按快照恢复图谱与条款效力，索引置 REVERTED，写审计；幂等 |
| `GET /v1/change-sets/{id}/snapshots` | 快照列表（digest、节点/关系/条款状态数） |
| `GET /v1/clause-diffs?changeSetId=&needsReview=&reviewStatus=` | 差异 / 人工确认队列 |
| `POST /v1/clause-diffs/{id}/review` | 人工锚定确认或驳回（CONFIRMED / REJECTED） |

- 快照内容：受影响子图（两个版本的 Document/Clause/Entity 节点与关系）+ 条款效力状态（含默认 ACTIVE）；
  记录 SHA-256 digest。
- 应用：为差异涉及的旧条款写 `REPEALED`、新条款写 `ACTIVE`；同步更新图节点 `validity_status`、
  `change_set_id`；按条款写 `index_outbox`（UPSERT/DELETE，OPEN 状态 PENDING）。
- 整体回滚：保存点内完成数据库写入；任一步异常会先按快照恢复图库（删除并重建快照内节点），
  再回滚保存点，变更集保持 draft。
- 回退：删除本变更集写入的效力行，按快照恢复显式状态，索引占位标记 REVERTED，快照标记 restored。
- 存在待确认差异时应用返回 `409 NEEDS_REVIEW`；可确认后应用，或显式 `force=true`；人工驳回的差异不参与应用。

### 8.4 前端

新增 `/changes`「版本变更」页：文档/版本选择、差异高亮（旧版本红色删除线、新版本绿色下划线）、
影响清单、变更集创建、人工确认队列、应用/回退、快照与索引占位记录。

### 8.5 本阶段实测结果（2026-12-15，本次执行环境）

| 项 | 命令/方式 | 结果 |
|---|---|---|
| 全量测试 | `.venv/bin/python -m pytest -q` | **123 passed, 6 skipped**（6 个跳过仍为 Neo4j 集成用例，无 Docker/Java） |
| 迁移 0004 | SQLite `alembic upgrade head` + PG 离线 DDL | 通过，新增 6 张表；离线 DDL 可生成 |
| 样例 v2 | `python samples/build_samples.py` | 生成 PDF/DOCX v2；解析出 13 条条款 |
| 版本比对 | `GET /v1/documents/{id}/versions/compare` | 新增/修改/废止/拆分/合并各 1 条，待确认 2 条 |
| 影响分析 | `GET .../impact-preview` | 条款 10、实体 32、三元组 64、规则 2、历史 Finding 2（均受保护）、索引重建 5/删除 5 |
| 变更集 | `POST .../change-sets` | draft，快照 119 节点 / 119 关系，digest 64 位 |
| 待确认拦截 | 未确认直接 apply | `409 NEEDS_REVIEW`，返回 2 条待确认差异 |
| 人工确认 | `POST /v1/clause-diffs/{id}/review` | 拆分/合并两条 confirmed；重复确认 409 |
| 应用 | `POST .../apply` | `clausesActivated=5`、`clausesRepealed=5`、索引占位 10；二次调用返回 `alreadyApplied=true` |
| 回退 | `POST .../rollback` | `indexesReverted=10`、`findingsChanged=0`；二次调用返回 `alreadyRolledBack=true` |
| 失败整体回滚 | 测试中注入索引写入异常 | 返回 500 `CHANGE_SET_APPLY_FAILED`；变更集仍 draft、效力/索引为空、图节点属性已恢复 |
| 历史结论冻结 | 应用/回退前后查 Finding | 规则版本与 checksum 不变，状态仍 OPEN |
| 跨租户 | 乙租户查甲的比对/变更集/差异 | 比对 404、列表 `[]`、详情/应用 404 |
| 前端 | 浏览器 `/changes` | 通过：五类差异标签与对比高亮、影响清单、变更集应用/回退、快照表均可见 |

### 8.6 已知限制（第四阶段）

1. **PostgreSQL / Neo4j 仍未在真实实例上运行**：结论来自 SQLite + memory 图桩；Neo4j 用例跳过。
2. **拆分层级只做条款级（ARTICLE）**：章/节差异不输出；跨章移动会表现为废止+新增。
3. **相似度阈值是启发式**：拆分/合并依赖正文覆盖率，复杂改写仍需人工确认。
4. **索引为占位**：`index_outbox` 只登记 PENDING，未接入 OpenSearch 消费者。
5. **变更集应用同步执行**：未走 202 任务队列；应用范围小、事务与快照回滚更直接。
6. **未实现报告、复核、模型筛查**（Task 5/6）。

## 9. 第五阶段：本体、质量闸门与融合

对应设计文档 Task 3 Step 1/3/4/6，位置在**规则抽取之后、写实体/三元组与图谱之前**。
新增包 `packages/quality/compliance_quality/`，迁移 `0005_quality_fusion`。

### 9.1 本体约束最小实现

`domain-packs/audit/ontology/ontology.yaml`（`ontologyVersion: 0.2.0`）现在包含：

- `entityTypes`：项目对象（Project/Tender/Bid/Award/Contract/Acceptance/Payment/Invoice/Subject）
  与文档提及实体（CLAUSE/REGULATION/SUBJECT/AMOUNT/DATE/OBLIGATION/PROHIBITION 等，`profile: document`）；
- 每个实体类型的 `properties`：`dataType`（STRING/INTEGER/DECIMAL/AMOUNT/DATE/DATETIME/ENUM/CODE/BOOLEAN）、
  `required`、`enumValues`、`pattern`、`minValue/maxValue`；
- `relationTypes`：`source` / `target` / `cardinality`（ONE_TO_ONE / ONE_TO_MANY / MANY_TO_ONE / MANY_TO_MANY）；
- `constraints`：RANGE / PATTERN / ENUM 由属性校验执行，EXPRESSION 仅登记。

本体版本写入 `ontology_versions` 及 `ontology_entity_types`、`ontology_property_definitions`、
`ontology_relation_types`、`ontology_constraint_definitions`。发布时与上一已发布版本对比：

| 变更 | 结论 |
|---|---|
| 新增实体/关系/可选字段、删除枚举值以外的新增枚举 | 通过 |
| 删除实体/关系/字段、修改字段类型、可选改必填、删除枚举值、改业务键或关系端点 | 拒绝（409 `ONTOLOGY_INCOMPATIBLE`） |

### 9.2 质量闸门与批次

`POST /v1/projects/{id}/build-batches` 与解析流水线共用 `evaluate_batch`：

1. **一致性**：悬空条款引用、关系端点不存在、关系端点类型错误、自环、重复 ID、
   未知实体/关系类型、基数冲突（WARNING）；
2. **完整性**：必填属性缺失、业务键缺失、三元组端点缺失；
3. **格式**：日期真实性（`2024-02-30` 拒绝）、金额数值与下限、枚举值、编号正则。

每条问题输出 `errorCode`、`candidateIndex`、`candidateKind`、实体/谓词、字段、定位
（`documentId/versionId/clauseId/clauseNo/page/bbox`）与修复建议。任何 ERROR 都让批次 `BLOCKED`：
不写 `entities`、`extracted_triples` 与图；修复后 `POST /v1/build-batches/{id}/rerun` 可在同一批次上重跑，
报告 `attempt` 递增，通过后投影为 `PROJECTED`。

解析流水线（`ingestion.pipeline`）接入闸门后：失败时版本 `parseStatus=BLOCKED`、任务 `FAILED`，
错误信息以 `QUALITY_GATE_BLOCKED` 开头并带批次/报告 ID；条款正本与质量报告保留，便于定位后重跑。

### 9.3 融合与人工裁决

- 名称规范化：NFKC 全半角、casefold、去空白、去标点；
- 强标识归并：同类型 + 业务键 / 统一社会信用代码 / 规范化名称（并查集，记录归并依据）；
- 字符串相似度（`difflib`）：≥0.92 自动归并，0.75~0.92 进入 `PENDING` 人工裁决；
  `EmbeddingProvider` 为后续向量候选的注入接口（本阶段不实现）；
- 三元组去重：同一 `(subject, predicate, object)` 合并证据、置信度取最大；
- 冲突检测：同主体同谓词不同客体**不覆盖**，两条都保留并标记 `conflict=true`，
  同时生成 `TRIPLE_CONFLICT` 候选进入人工裁决；
- 批准实体合并写入 `entity_aliases`（source=MANUAL）与 `entity_merge_records`；驳回只落裁决记录。

### 9.4 新增接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/ontologies/from-domain-pack`、`/v1/ontologies` | 登记/发布本体（兼容检查） |
| GET | `/v1/ontologies`、`/v1/ontologies/{id}` | 版本列表与详情 |
| GET | `/v1/quality/samples/{bad|good}` | 内置问题/通过样例 |
| POST | `/v1/projects/{id}/quality/precheck` | 质量预检（不落库、不写图） |
| POST | `/v1/projects/{id}/build-batches` | 创建批次（校验 + 融合 + 通过后投影） |
| GET | `/v1/projects/{id}/build-batches`、`/v1/build-batches/{id}` | 批次列表与详情 |
| GET | `/v1/build-batches/{id}/report` | 最新质量报告（逐条问题与定位） |
| POST | `/v1/build-batches/{id}/rerun` | 修复后重跑（BLOCKED/FAILED） |
| GET | `/v1/projects/{id}/fusion/candidates` | 融合候选（实体合并 / 三元组冲突） |
| POST | `/v1/fusion-candidates/{id}/approve`、`/reject` | 人工裁决 |
| GET | `/v1/projects/{id}/fusion/merges` | 实体合并记录与别名查询 |

### 9.5 前端

- `/quality`「质量闸门」：候选集 JSON 预检/提交、内置 bad/good 样例、批次列表、
  报告按一致性/完整性/格式分组、逐条定位（条款/候选索引/字段）与修复建议、修复后重跑；
- `/fusion`「融合裁决」：候选列表（类型/相似度/依据/状态）、左右对比弹窗、批准/驳回、
  实体合并记录与别名表。

### 9.6 样例与实测结果（2026-12-15，本次执行环境）

样例：`samples/quality/candidates.bad.json`（故意注入悬空引用、错误端点、缺字段、
错误日期/金额/枚举、重复 ID、自环、未知关系与冲突）、`samples/quality/candidates.good.json`
（含同 USCC 异名、同名词规范化、重复三元组与同主体不同客体冲突）。

| 项 | 命令/方式 | 结果 |
|---|---|---|
| 全量测试 | `.venv/bin/python -m pytest -q` | **141 passed, 6 skipped**（跳过均为 Neo4j 集成用例，无 Docker/Java） |
| 迁移 0005 | SQLite `alembic upgrade head` + PG 离线 DDL | 通过，新增 11 张表 |
| 问题样例预检 | `POST /quality/precheck`（bad） | `BLOCKED`，14 个 ERROR / 1 个 WARNING，三类错误齐全 |
| 问题样例批次 | `POST /build-batches`（bad） | `BLOCKED`，15 条问题（含 `DANGLING_CLAUSE_REF` 定位到「第九十九条」），未写图 |
| 通过样例批次 | `POST /build-batches`（good） | `PROJECTED`；实体 11→9、三元组 7→5（去重 2）、冲突 1 组 2 条、待裁决 3 条 |
| 人工裁决 | approve / reject | 批准 1 条 → 合并记录 + 别名；驳回 1 条冲突；合并记录 2、别名 3 |
| 修复后重跑 | 同一批次 rerun（bad → good） | `BLOCKED → PROJECTED`，报告 attempt=[1,2] |
| 本体发布 | 新增可选字段 0.2.1 / 删除字段 0.2.2 | 0.2.1 `201 compatible=true`；0.2.2 `409 ONTOLOGY_INCOMPATIBLE`（`PROPERTY_REMOVED`） |
| 解析流水线 | 上传样例 PDF → Worker | 20 条款；批次 `PROJECTED`，59 实体/59 融合、39 三元组/39 融合；报告 `PASSED` |
| 流水线阻断 | 测试注入悬空实体 | 版本 `BLOCKED`、任务 `FAILED`（`QUALITY_GATE_BLOCKED`）、无 Document/ProjectEntity 图节点 |
| 跨租户 | 乙租户查甲的批次/报告/候选/裁决 | 列表 404、详情 404、裁决 404 |
| 前端构建 | `npm run build`（vue-tsc + vite） | 通过 |
| PostgreSQL / Neo4j 服务 | 真实实例 | **仍未启动**：本环境无 Docker；PG 只有离线 DDL + SQLite 等价执行，Neo4j 用例跳过 |

### 9.7 已知限制（第五阶段）

1. **未接入模型抽取与向量**：`EmbeddingProvider` 只是接口；相似度是字符串 `difflib`，
   相似编号（如 BID-2024-001/BID-2024-002）也会进入低置信队列，需要人工驳回。
2. **融合在批次内进行**：跨批次的实体对齐未做全局主数据；人工裁决更新别名/合并记录，
   不回溯修改已投影的图节点，重新构建批次后生效。
3. **约束表达式只登记不执行**：`EXPRESSION`（如支付不超过合同）仍由规则引擎覆盖；
   RANGE/PATTERN/ENUM 由属性校验执行。
4. **PostgreSQL / Neo4j 未在真实实例验证**：图投影只在 memory 桩上跑通。
5. **质量报告按批次全量保存**：未做问题级忽略/白名单；重跑会新增一份报告而不是覆盖历史。

## 10. 第六阶段：混合检索、模型筛查与结果融合

本阶段在「解析 → 条款 → 规则 → 图谱 → 质量闸门 → 规则筛查」之上补齐检索与双引擎能力。
**不接公网大模型**：向量是本地确定性 hash/TF-IDF（`is_model=false`，不是 BGE），
模型筛查默认是本地启发式 provider（`provider=heuristic`），另有 `NullModelProvider` 模拟服务不可用。

### 10.1 检索

- 新增包 `compliance_retrieval`：
  - `tokenize`：NFKC/小写/空白归一 + 中文单字与相邻二元组 + 拉丁词元；
  - `BM25Index`：纯 Python BM25（k1=1.5、b=0.75），可替换为 OpenSearch；
  - `EmbeddingProvider` 协议 + `HashingTfidfEmbeddingProvider`（256 维、blake2b 哈希、语料 IDF、
    L2 归一），`VectorIndex` 做余弦召回；
  - `RelationRecall`：从图谱 Entity/Clause 节点命中和 `MENTIONS` / `CONTAINS` 边扩展条款；
  - `reciprocal_rank_fusion`：RRF（k=60）按条款去重、保留各通道排名/分数、稳定排序并截断。
- 三路共用 `RetrievalFilters`：租户（仓储强制）、项目、文档/版本/条款类型、条款效力
  （`ACTIVE` 默认排除已废止，`REPEALED` 仅已废止，`ALL` 不过滤）。
- 检索运行与命中落 `retrieval_runs` / `retrieval_hits` 作为审计；`diagnostics` 明确记录
  embedding provider、`isModel=false`、各通道命中数和关系召回图后端。

### 10.2 引用校验

`CitationValidator` 对每条 clause 证据做三项校验，任一失败即 `accepted=false`：

1. **存在性**：`clause_id + version_no` 能在当前租户/项目正本中取到；外部法规等无法解析的
   引用记为 `CLAUSE_NOT_FOUND`，版本不一致记 `CLAUSE_VERSION_MISMATCH`；
2. **引文一致性**：`quote` / `contentPreview` 归一化后必须是条款正文子串，否则 `QUOTE_MISMATCH`；
3. **坐标有效性**：
   - PDF：页码在 `1..page_count`（`PAGE_OUT_OF_RANGE`），bbox 结构合法（`BBOX_INVALID`）
     且落在真实页面尺寸内（`BBOX_OUT_OF_PAGE`，页面尺寸由对象存储 + PyMuPDF 读取）；
   - DOCX：段落序号必填（`DOCX_PARAGRAPH_MISSING`）、在 `1..paragraph_count` 内
     （`DOCX_PARAGRAPH_OUT_OF_RANGE`）且与条款锚定段落一致（`DOCX_PARAGRAPH_MISMATCH`）；
     不应提供 bbox（`BBOX_UNEXPECTED_FOR_DOCX`）。
- 解析流水线新增 `document_versions.paragraph_count` 与 `clauses.paragraph_index`，
  让 DOCX 引用也能定位到段落。

### 10.3 双引擎与融合

- 新增包 `compliance_screening`：
  - `ModelScreeningProvider` 协议；`HeuristicModelProvider`（关键词定位 + 阈值比较，
    `provider=heuristic`、`is_model=false`、`note` 明确不是大模型）；`NullModelProvider` 抛
    `ModelProviderUnavailable`；provider 注册表支持测试注入 fixture；
  - `run_dual_screening`：规则引擎在主线程使用数据库会话，模型 provider 在线程池并行执行；
    任一方异常只记录该引擎 `FAILED`，另一方结果继续；
  - 状态：双成功 `COMPLETED`；单引擎失败 `DEGRADED`（结论标 `incomplete`）；双失败 `FAILED`
    并让任务失败；
  - `fuse_findings`：按（环节、对象类型、对象键、疑点类型）对齐，用引用条款交集判断证据重叠；
    一致且证据重叠 → `ALIGNED` 并提升置信度；风险等级差异或证据不重叠 → `CONFLICT` 且
    `requires_review=true`（`HIGH`：引用被拒绝或风险差 ≥2；`MEDIUM`：风险差 1 或证据不重叠）；
    单引擎 → `RULE_ONLY` / `MODEL_ONLY`，`incomplete=true`；
  - 落库：`screening_runs`（引擎状态/统计）、`model_findings`（原始证据 + 引用状态）、
    `fused_findings`（融合结论 + 引擎状态 + 引用摘要 + 冲突）、`citation_checks`（逐条校验）。

### 10.4 API 与前端

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/projects/{id}/retrieval/search` | `mode=bm25/vector/relation/hybrid`，202 无、同步 200 |
| GET | `/v1/projects/{id}/retrieval/runs` | 检索审计记录 |
| POST | `/v1/projects/{id}/screenings/dual` | 双引擎筛查，`202 + jobId` |
| GET | `/v1/screening-runs?projectId=`、`/v1/screening-runs/{id}` | 运行列表/详情（引擎状态、模型结论、融合结论） |
| GET | `/v1/projects/{id}/fused-findings`、`/v1/fused-findings/{id}` | 融合结论列表/详情 |
| GET | `/v1/screening-runs/{id}/citation-report`、`/v1/fused-findings/{id}/citation-report` | 引用校验报告 |

前端新增 `/search`「混合检索」与 `/screening`「双引擎筛查」：模式切换、效力/文档过滤、
片段高亮、通道与 RRF 分数、引擎状态卡、融合结论表、引用校验标记与详情抽屉。

### 10.5 实测结果（2026-12-15，本次执行环境）

| 项 | 命令/方式 | 结果 |
|---|---|---|
| 全量测试 | `.venv/bin/python -m pytest -q` | **171 passed, 6 skipped**（跳过均为 Neo4j 集成用例，无 Docker/Java） |
| 迁移 0006 | SQLite `alembic upgrade head` + PG 离线 DDL | 通过，新增 6 张表 + 2 个定位列 |
| 三路召回 | 样例 PDF 20 条款，查询「投标保证金不得超过控制价」 | BM25/向量/关系各命中 5 条，Top1 均为「第五条」 |
| 混合检索 | `mode=hybrid` | Top1 同时命中 BM25+VECTOR+RELATION，RRF=0.0442623 |
| 双引擎（启发式） | `provider=heuristic` | `COMPLETED`；规则 6 条、模型 7 条、融合 7 条、引用校验 17 条 |
| 融合分级 | 同上 | `ALIGNED` 5（发票/资质/保证金/合同等）、`CONFLICT` 1（投标有效期，规则引用外部法规被拒）、`MODEL_ONLY` 1（保证金比例接近上限） |
| 引用报告 | `GET /screening-runs/{id}/citation-report` | `PARTIAL`，12/17 通过；外部法规引用 `CLAUSE_NOT_FOUND` 被拒绝 |
| 模型故障隔离 | `provider=null` | 任务 `SUCCEEDED`、运行 `DEGRADED`、模型 `FAILED`、融合全部 `RULE_ONLY` 且 `incomplete=true` |
| 规则故障隔离 | 测试注入 `_run_rule_engine` 异常 | 任务 `SUCCEEDED`、运行 `DEGRADED`、规则 `FAILED`、融合全部 `MODEL_ONLY` |
| 双引擎失败 | 规则异常 + `provider=null` | 任务 `FAILED`、运行 `FAILED`，错误信息包含「双引擎均失败」 |
| 跨租户 | 乙租户访问甲的检索/运行/融合结论 | 检索 404、运行 404、融合列表/详情 404 |
| 前端构建 | `npm run build`（vue-tsc + vite） | 通过 |
| **真实向量模型 / 公网大模型** | — | **未接入**：环境无模型服务，向量为 hash/TF-IDF，模型为本地启发式或 Null 桩 |
| **PostgreSQL / Neo4j 服务** | 真实实例 | **仍未启动**：无 Docker；PG 仅离线 DDL + SQLite 等价执行，Neo4j 用例跳过 |

### 10.6 已知限制（第六阶段）

1. **向量不是语义模型**：hash/TF-IDF 只做词元级相似度，不能替代 BGE；`EmbeddingProvider`
   已留接口，替换时需重建索引。
2. **关系召回依赖图谱质量**：只在 memory 桩验证；图谱为空时该路返回空并在 diagnostics 提示，
   混合检索仍可由 BM25/向量兜底。
3. **模型 provider 是启发式**：阈值和关键词与规则模板部分重合，模型侧结论不代表真实模型能力；
   测试通过 fixture provider 覆盖「带证据的模型 Finding」。
4. **引用校验的页面尺寸**依赖对象存储 + PyMuPDF；对象缺失时 bbox 校验会拒绝（`PAGE_SIZE_UNKNOWN`），
   这是有意保守。
5. **融合只在一次筛查运行内对齐**：跨运行/跨版本未做全局归并；冲突只落 `PENDING`，
   人工复核与报告闭环从第七阶段开始提供。

## 11. 第七阶段：人工复核、报告与运营闭环

### 11.1 能力范围

- **复核工作台**：按项目、环节、风险、复核状态、融合状态与关键词筛选融合结论；
  详情聚合条款正本（正文 + 页码/bbox 或 DOCX 段落索引）、规则依据与规则快照、
  模型依据（本地启发式，非大模型）、推理链步骤、引用校验明细与复核历史。
  支持确认、误报、补充说明、重新打开，以及一次操作多条疑点的批量复核；
  每条记录带操作人、时间、意见与 `fromStatus → toStatus`，写入 `audit_logs`。
- **报告模板**：`domain-packs/audit/report-templates/` 下声明式模板：
  `finding-report.yaml`（疑点清单）、`audit-working-paper.yaml`（审计底稿）、
  `risk-list.yaml`（风险清单）。变量绑定项目、筛查运行、规则版本、Findings、
  复核结论与条款出处；模板加载时校验章节、变量与表格列。
- **报告与快照**：生成草稿即冻结模板快照、Findings 快照、渲染正文与 SHA-256；
  重新生成追加版本并回到 `DRAFT`；支持版本对比（新增/移除/结论变化）与报告台账。
- **复核与审批**：`DRAFT → PENDING_REVIEW → REVIEWED → APPROVED`，任一环节可驳回；
  未审批报告禁止导出；模板策略要求疑点全部复核，否则即使报告已审批也拒绝正式导出。
- **导出**：Word（python-docx）、Excel（openpyxl）、PDF（reportlab）；
  三个格式均带水印、生成记录与 SHA-256 指纹，导出记录可按项目/报告/格式查询并下载。
- **运营统计**：规则命中、误报数与误报率、疑点分布（环节/类型/风险）、高发主体、
  模型与规则一致性、引用校验通过率；误报按 `ruleFindingIds` 回流到规则维度。
- **前端**：新增 `/review`、`/reports`、`/operations` 三个页面。

### 11.2 数据模型与迁移

`0007_review_reports` 新增 6 张表：`review_batches`、`review_records`、`reports`、
`report_versions`、`report_approvals`、`report_exports`；`fused_findings` 增加
`review_decision / review_note / reviewed_by / reviewed_at / review_batch_id` 5 列，
并把第六阶段的 `APPROVED/REJECTED` 映射为 `CONFIRMED/FALSE_POSITIVE`。

### 11.3 实测结果（2026-12-15，本次执行环境）

| 项 | 命令/方式 | 结果 |
|---|---|---|
| 全量测试 | `.venv/bin/python -m pytest -q` | **180 passed, 6 skipped**（跳过均为 Neo4j 集成用例，无 Docker/Java） |
| 迁移 0007 | SQLite `alembic upgrade head` + PG 离线 DDL | 通过，新增 6 张表 + 5 个复核列 |
| 复核列表/详情 | 样例项目 7 条融合结论 | 1 条 `PENDING`；详情含条款正本 1 条（第六条 / 第 2 页）、规则依据 1 条、推理链 1 条、引用校验 2 条 |
| 复核流转 | 确认 + 误报 + 批量确认 2 条 | `PENDING → CONFIRMED`、`→ FALSE_POSITIVE`，批量 2/2 成功，历史逐条可查 |
| 报告生成 | 三个模板各生成草稿 | 均 `DRAFT`、`v1`、7 条疑点，模板快照与 `sha256` 落库 |
| 未审批导出 | `POST /reports/{id}/export` | `409 REPORT_NOT_APPROVED` |
| 快照过期导出 | 审批后但版本生成于复核前 | `409 REPORT_FINDINGS_NOT_REVIEWED` |
| 版本对比 | v1 → v2 | 新增 0、移除 0、结论变化 4，`contentChanged=true` |
| Word 导出 | `format=docx` | 成功，40,168 字节，水印在页眉，SHA-256 与下载内容一致 |
| Excel 导出 | `format=xlsx` | 成功，7,392 字节，页眉水印，SHA-256 校验一致 |
| PDF 导出 | `format=pdf` | 成功，7,986 字节；`fontMode=cid:STSong-Light`、`fontEmbedded=false`；PyMuPDF 提取中文正常，首页渲染截图确认无乱码 |
| 运营统计 | `GET /projects/{id}/operations/stats?runId=...` | 疑点 7、规则命中 6、已复核 4（确认 3 / 误报 1）、误报率 25%、一致性 71.43%、引用通过率 28.57% |
| 误报回流 | 误报关联 `AUDIT-CONTRACT-SIGN-004` | 该规则命中 1、误报 1，`falsePositiveRate=1.0` |
| 跨租户 | 乙租户访问甲的复核/报告/统计/导出 | 全部 404 |
| 前端构建 | `npm run build`（vue-tsc + vite） | 通过；浏览器实测 `/review`、`/reports`、`/operations` 正常渲染 |
| **公网大模型** | — | **未接入**：模型依据来自本地启发式 provider |
| **PDF 字体嵌入** | 本机 Noto CJK 为 CFF/TTC | **未嵌入**：reportlab 使用 `STSong-Light` CID 字体，文本层中文可检索，显示依赖阅读器字体替换（已在导出记录中标注） |

### 11.4 已知限制（第七阶段）

1. **PDF 中文字体未嵌入**：本机只有 CFF 轮廓的 Noto CJK（TTC），reportlab 的 `TTFont`
   不支持 CFF；因此回退到 `UnicodeCIDFont('STSong-Light')`，并在导出记录写
   `fontMode=cid:STSong-Light`、`fontEmbedded=false`。如提供可嵌入 TTF，可通过
   `PDF_CJK_FONT` 环境变量指定并自动切换。
2. **报告正文为结构化预览**：`report_versions.content` 保存章节/字段/表格行，
   导出器据此渲染；复杂版式（分页、页眉页脚模板）仍需按客户模板扩展。
3. **统计默认单次运行**：避免同一项目多次筛查重复计数；跨运行趋势未做聚合。
4. **复核对象是融合结论**：单独规则筛查产生、未进入融合的 Finding 不进入复核工作台。
5. **报告内容不随复核自动更新**：复核结论变化后需重新生成版本，旧版本保持冻结，
   这是审计可追溯性的要求。

## 12. 第八阶段：安全、运维、性能与验收

### 12.1 能力范围

- **OIDC + RBAC**：授权码 + PKCE（issuer/client/redirect 可配）；JWT 校验支持
  HS256 本地测试密钥与 RS256/JWKS（需可选包 `cryptography`，本环境未安装，
  JWKS 路径未验证）；claims 中的 `roles` / `realm_access.roles` / `groups`
  映射为 ADMIN / AUDITOR / OPERATOR / VIEWER。
- **权限点**：`view`、`review`、`report.generate`、`report.approve`、`report.export`、
  `rule.manage`、`system.manage`、`document.manage`；越权统一 `403 FORBIDDEN`。
- **双认证模式**：`AUTH_MODE=header`（默认，开发/测试：`X-Tenant-Id` + `X-Actor-Id`，
  按 ADMIN 处理，保证既有联调与测试不受影响）与 `AUTH_MODE=token`（必须 Bearer 令牌，
  租户与操作人来自 claims）。缺少/非法/过期令牌统一 `401` 并带 `WWW-Authenticate`。
- **本地 Mock IdP**：`/v1/auth/authorize`（含 302 形状）、`/v1/auth/token`、
  `/v1/auth/mock-login`、`/v1/auth/config`、`/v1/auth/me`；无公网 IdP 时用于端到端验收，
  生产应置 `MOCK_IDP_ENABLED=false`。
- **行级安全**：迁移 `0008_tenant_rls` 对 39 张含 `tenant_id` 的业务表启用
  `ENABLE/FORCE ROW LEVEL SECURITY`，策略为
  `tenant_id = current_setting('app.tenant_id', true)`；请求解析出租户后执行
  `SET LOCAL app.tenant_id`（PostgreSQL）。`tenants` 是租户注册表，不启用 RLS（引导数据）。
- **审计扩展**：登录成功/失败、令牌签发/拒绝、用户创建/更新、角色变更、导出与下载、
  规则版本创建/状态变更统一写 `audit_logs`；审计日志查询支持动作/操作人/对象/时间过滤。
- **结构化日志**：每个请求生成或透传 `X-Trace-Id`，JSON Lines 日志带 `traceId`，
  审计 `detail.traceId` 同步记录，可串联日志与审计。
- **可观测性**：`/metrics` 输出 Prometheus 文本指标：HTTP 请求数/延迟/错误、
  任务队列深度、解析耗时直方图、引用校验拒绝数、图谱写入失败、导出失败、
  数据库/图库可用性；告警规则见 `infra/monitoring/alerts.yml`。
- **系统管理**：`/v1/admin/users`、`/v1/admin/roles`、`/v1/admin/audit-logs`、
  `/v1/system/info`，前端新增 `/login` 与 `/admin` 页面。

### 12.2 迁移与配置

`0008_tenant_rls`：

- `document_versions.parse_duration_ms`（解析耗时，供 `/metrics` 聚合）；
- PostgreSQL：39 张业务表 `ENABLE/FORCE ROW LEVEL SECURITY` + `tenant_isolation` 策略；
- SQLite：没有 RLS，只执行列变更；隔离仍由仓储层保证（不宣称 RLS 已验证）。

关键环境变量（完整见 `.env.example`）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `AUTH_MODE` | `header` | `header`（开发）或 `token`（OIDC + RBAC） |
| `OIDC_ISSUER` | `http://127.0.0.1:8000/v1/auth` | 令牌 issuer |
| `OIDC_CLIENT_ID` / `OIDC_REDIRECT_URI` | `compliance-kg-web` / `http://127.0.0.1:5173/auth/callback` | 授权码流程注册值 |
| `OIDC_AUDIENCE` | `compliance-kg-api` | 令牌 audience |
| `OIDC_LOCAL_SECRET` | 本地测试密钥 | HS256 验签密钥（生产必须替换） |
| `OIDC_JWKS_URI` | 空 | 配置后启用 RS256/JWKS（需 `cryptography`） |
| `MOCK_IDP_ENABLED` | `true` | 本地 Mock IdP 开关（生产关闭） |
| `METRICS_ENABLED` | `true` | `/metrics` 指标采集开关 |
| `LOG_FORMAT` | `json` | `json` / `text` |

### 12.3 压测结果（2026-12-16，本次执行环境）

- 环境：Linux 6.18.5 x86_64，5 vCPU，Python 3.13.5；单进程 uvicorn；
  SQLite（WAL，busy_timeout=15s）；memory 图后端；单 Worker；无 Docker/PostgreSQL/Neo4j。
- 脚本：`scripts/loadtest_task7.py`（自动引导租户/项目，并发生成内容不同的 DOCX 上传）。
- 命令：

```bash
python scripts/loadtest_task7.py --base-url http://127.0.0.1:8000 \
  --review-requests 100 --review-concurrency 100 \
  --parse-requests 20 --parse-concurrency 20 \
  --timeout 240 --job-timeout 400 --json-out var/loadtest-task7.json
```

| 负载 | 并发 | 完成/请求 | 错误率 | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| 复核列表查询 `GET /v1/projects/{id}/review/items` | 100 | 100/100 | 0% | 495.7 ms | 589.6 ms | 594.2 ms |
| 解析提交 `POST /v1/projects/{id}/documents` | 20 | 20/20（12 成功入队，8 个 HTTP 500） | **40%** | 15,322.9 ms | 120,661.0 ms | 120,687.7 ms |
| 解析任务端到端（入队→终态） | — | 12/12 成功 | 0% | 120,946.5 ms | 121,439.0 ms | 121,447.6 ms |

结论：**复核查询达到 100 并发目标；解析 20 并发未达标**。瓶颈是 SQLite 单写者：
并发上传在“读事务升级为写事务”时返回 `database is locked`（8/20 为 500），
且写锁排队导致成功请求的 p95 拉长到约 120s。Worker 侧已加入锁冲突重试（不会因
`database is locked` 退出），12 个入队任务全部成功。生产正本为 PostgreSQL 16，
具备并发写能力，但本环境无 Docker/PostgreSQL，**未在 PG 上复测，不能据此宣称达标**。

### 12.4 已知限制（第八阶段）

1. **RS256/JWKS 未验证**：环境未安装 `cryptography`，仅验证了 HS256 与
   “未配置 JWKS 时明确报错”；接入真实 IdP 前需安装可选依赖并补测。
2. **RLS 仅离线 DDL 校验**：无 PostgreSQL，无法验证策略在真实 PG 上生效；
   SQLite 下 `apply_tenant_setting` 明确返回 False，隔离由仓储层保证。
3. **Mock IdP 为进程内存状态**：授权码不跨进程/不持久化，仅用于本地验收。
4. **审计日志无哈希链**：只增不改靠应用层约束，防篡改留待后续。
5. **指标为进程内 + 数据库聚合**：多副本 API 需要 Prometheus 侧按实例聚合；
   解析耗时直方图来自数据库中的 `parse_duration_ms`。
6. **压测瓶颈**：SQLite 并发写是本次唯一未达标项，结论与数据均已如实记录。

## 13. 相关文档

- [架构说明](docs/architecture/overview.md)
- [接口清单](docs/api/rest.md)
- [规则 DSL 与引擎](docs/rules.md)
- [运维手册](docs/operations/runbook.md)
- [第一阶段验收记录](docs/acceptance/stage1.md)
- [第二阶段验收记录](docs/acceptance/stage2.md)
- [第三阶段验收记录](docs/acceptance/stage3.md)
- [第四阶段验收记录](docs/acceptance/stage4.md)
- [第五阶段验收记录](docs/acceptance/stage5.md)
- [第六阶段验收记录](docs/acceptance/stage6.md)
- [第七阶段验收记录](docs/acceptance/stage7.md)
- [第八阶段验收记录](docs/acceptance/stage8.md)
- [最终验收矩阵（20 个核心场景）](docs/acceptance/final.md)
- [同类开源项目对标与差距分析（P0/P1/P2 路线图）](docs/analysis/oss-benchmark.md)
- [知识图谱入门指南（概念 → 链路 → 代码阅读 → 动手实验）](docs/learning/knowledge-graph-guide.md)
