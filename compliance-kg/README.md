# compliance-kg · 通用合规知识图谱与审计筛查平台（第一阶段）

第一阶段（设计文档 Task 1「项目骨架与领域包契约」）的可运行骨架：模块化单体 API + 异步 Worker +
Vue3 控制台，落地多租户正本模型、统一任务状态机、领域包 manifest 契约与版本锁定、图存储最小读写。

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
│       ├── models/          # 租户、用户、项目、任务、审计日志
│       ├── repositories/    # 租户隔离仓储 + Worker 队列
│       ├── domain_pack/     # manifest Schema、加载、校验、版本锁、CLI
│       ├── graph/           # 图存储适配（neo4j / memory 桩）
│       ├── config.py        # 环境变量配置（API 与 Worker 共用）
│       ├── db.py            # 引擎/会话/健康检查
│       ├── enums.py         # JobStatus 等统一枚举
│       └── job_state.py     # 任务状态机
├── domain-packs/audit/      # 首个领域包（审计）
│   ├── manifest.yaml + manifest.lock.json
│   ├── ontology/ rule-templates/ prompts/ screening-flow/ report-templates/
├── infra/
│   ├── compose/             # PostgreSQL16 / Neo4j5 / Redis / MinIO / OpenSearch
│   └── migrations/          # Alembic 迁移（0001_initial）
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

## 6. 相关文档

- [架构说明](docs/architecture/overview.md)
- [接口清单](docs/api/rest.md)
- [运维手册](docs/operations/runbook.md)
- [第一阶段验收记录](docs/acceptance/stage1.md)
