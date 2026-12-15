# compliance-kg · 通用合规知识图谱与审计筛查平台（第一阶段）

第一阶段（Task 1「项目骨架与领域包契约」）+ 第二阶段（Task 2「文档接入到图谱投影的最小闭环」）
的可运行实现：模块化单体 API + 异步 Worker + Vue3 控制台，落地多租户正本模型、统一任务状态机、
领域包契约与版本锁定、文档上传 → 解析 → 条款树 → 规则抽取 → 图谱投影 → 页面查看。

> 本目录是新增内容，不与仓库根目录其他目录（`miniapp/`、`web/`、`backend/`、`docs/`）产生任何耦合。
> 本阶段**不接入模型服务、不调用任何公网大模型**。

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
├── samples/                 # 自拟样例（PDF + DOCX）与生成脚本
├── domain-packs/audit/      # 首个领域包（审计）
│   ├── manifest.yaml + manifest.lock.json
│   ├── ontology/ rule-templates/ prompts/ screening-flow/ report-templates/
├── infra/
│   ├── compose/             # PostgreSQL16 / Neo4j5 / Redis / MinIO / OpenSearch
│   └── migrations/          # Alembic 迁移（0001_initial、0002_documents_clauses）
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

## 7. 相关文档

- [架构说明](docs/architecture/overview.md)
- [接口清单](docs/api/rest.md)
- [运维手册](docs/operations/runbook.md)
- [第一阶段验收记录](docs/acceptance/stage1.md)
- [第二阶段验收记录](docs/acceptance/stage2.md)
