# 第一阶段验收记录（Task 1：项目骨架与领域包契约）

日期：2026-12-15
环境：Linux / Python 3.13.5 / Node 22.23.4；**无 Docker、无 Java、无可用 PostgreSQL 与 Neo4j 服务**

本记录只写实际执行到的结果。未执行的项直接标注"未验证"，不做成功推断。

## 1. 交付物清单

| 交付物 | 路径 | 状态 |
|---|---|---|
| FastAPI 单体 | `apps/api/`（`app/api/{tenants,projects,jobs,graph,domain_packs,health}.py`） | 已实现并实跑 |
| 异步 Worker | `apps/worker/`（`worker/{main,handlers}.py`） | 已实现并实跑 |
| Vue3 控制台 | `apps/web/`（项目列表页 + 图谱冒烟页） | 已实现、已构建、浏览器验证 |
| 核心包 | `packages/core/compliance_core/`（models / repositories / domain_pack / graph / job_state） | 已实现 |
| 领域包 | `domain-packs/audit/`（manifest + 7 个引用文件 + 版本锁） | 已实现、校验通过 |
| Compose | `infra/compose/docker-compose.yml`（PG16 / Neo4j5 / Redis / MinIO / OpenSearch） | 配置就绪，**未启动** |
| 迁移 | `infra/migrations/versions/0001_initial.py` | PG 离线 DDL 生成通过；SQLite 实际执行通过 |
| 测试 | `tests/unit/`（2 文件）、`tests/integration/`（4 文件） | 59 passed / 4 skipped |
| 文档 | `README.md`、`docs/{architecture,api,operations,acceptance}/` | 已完成 |

## 2. 测试执行

```text
$ .venv/bin/python -m pytest -q
59 passed, 4 skipped, 2 warnings in 3.34s
```

跳过明细（全部为 Neo4j 集成用例，原因一致）：

```text
SKIPPED tests/integration/test_neo4j_graph.py:59: 未检测到 NEO4J_TEST_URI：本次执行环境无 Docker、
        无 Java，无法启动 Neo4j 5 实例；该用例需要真实图库，故跳过（不代表图库读写已验证）
SKIPPED tests/integration/test_neo4j_graph.py:66: （同上）
SKIPPED tests/integration/test_neo4j_graph.py:83: （同上）
SKIPPED tests/integration/test_neo4j_graph.py:95: （同上）
```

用例分布：

| 文件 | 覆盖点 | 结果 |
|---|---|---|
| `tests/unit/test_job_state.py` | 5 个状态取值、合法/非法迁移、终态、同状态幂等 | 通过 |
| `tests/unit/test_domain_pack.py` | manifest 必填字段、版本/包名格式、未知字段、空列表、绝对路径、`..` 回溯、文件缺失/为空、锁缺失、锁稳定性、内容篡改、版本号篡改、digest 变化 | 通过 |
| `tests/integration/test_api_tenant_isolation.py` | 双租户项目/任务隔离、跨租户 404 且不回显 ID、缺租户头 400、未知租户 404、编号冲突 409、跨租户同编号允许 | 通过 |
| `tests/integration/test_api_jobs.py` | 202 + jobId、非法 jobType 422、Worker 执行到 SUCCEEDED、未注册类型 FAILED、取消与 409、按项目/状态过滤、审计日志 | 通过 |
| `tests/integration/test_migrations.py` | PG 方言离线 DDL（5 表 + CHECK + 唯一约束）、SQLite 升级/降级、jobs 列集合、索引 | 通过 |
| `tests/integration/test_neo4j_graph.py` | 连通性、写入读回、按租户隔离、非法标签 | **跳过（无图库）** |

测试数据库说明：因环境无 Docker，测试用 SQLite 执行同一套 ORM 与仓储代码；租户隔离逻辑位于应用层，
与数据库类型无关。生产正本仍为 PostgreSQL 16。

## 3. 迁移验证

```text
$ DATABASE_URL=postgresql+psycopg://compliance:compliance@127.0.0.1:5432/compliance_kg \
  alembic upgrade head --sql > /tmp/schema_pg.sql
INFO  [alembic.runtime.migration] Generating static SQL
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial, 第一阶段正本模型...
$ wc -l /tmp/schema_pg.sql  → 103 行
$ grep -E "CREATE TABLE|CHECK|UNIQUE" /tmp/schema_pg.sql
CREATE TABLE alembic_version (
CREATE TABLE tenants ( UNIQUE (slug)
CREATE TABLE users ( CONSTRAINT uq_users_tenant_email UNIQUE (tenant_id, email),
CREATE TABLE projects (
CREATE TABLE jobs ( CONSTRAINT ck_jobs_status_valid CHECK (status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')),
CREATE TABLE audit_logs (
```

```text
$ DATABASE_URL=sqlite:///./var/dev.db alembic upgrade head
INFO  [alembic.runtime.migration] Context impl SQLiteImpl.
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial, ...
$ ls -l var/dev.db → 90112 字节
```

结论：迁移脚本在 PG 方言下可生成完整 DDL，并在真实数据库（SQLite）上完成升级；**未在 PostgreSQL 实例上执行过**。

## 4. 接口实跑证据（SELECT 片段）

服务：`DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory uvicorn app.main:app --port 8000`

| 验证点 | 请求 | 实际响应 |
|---|---|---|
| 存活 | `GET /healthz` | `200` |
| 就绪 | `GET /readyz` | `200`，`database.available=true`、`graph.backend=memory` |
| 创建租户 A/B | `POST /v1/tenants` | `201`，返回两个不同 UUID |
| 租户隔离（列表） | `GET /v1/projects` + A/B 各自 header | A 仅见 `PRJ-A-001`，B 仅见 `PRJ-B-001` |
| 跨租户项目详情 | `GET /v1/projects/{A项目}` + B header | `404 {"error":{"code":"PROJECT_NOT_FOUND","message":"项目不存在"}}` |
| 创建任务 | `POST /v1/projects/{A项目}/jobs` | `HTTP 202`，body `{"jobId":"cc66c127-...","status":"QUEUED",...}` |
| 任务详情（执行前） | `GET /v1/jobs/{jobId}` + A header | `status=QUEUED`、`attempts=0`、`startedAt=null` |
| 跨租户任务详情 | 同 URL + B header | `404 {"error":{"code":"JOB_NOT_FOUND",...}}` |
| 缺租户头 | `GET /v1/projects`（无 header） | `400 {"error":{"code":"TENANT_CONTEXT_REQUIRED",...}}` |
| 图库健康 | `GET /v1/graph/health` | `{"backend":"memory","available":true,"detail":"内存桩实现..."}` |
| 图节点写入 | `POST /v1/graph/nodes`（A header） | `201`，回显 `tenantId/label/key/properties` |
| 图节点按租户读取 | `GET /v1/graph/nodes?label=AuditClause` | A 返回 1 个节点，B 返回 `[]` |
| 非法图标签 | `POST /v1/graph/nodes` label=`Bad) Detach` | `400 {"error":{"code":"INVALID_GRAPH_INPUT",...}}` |
| 领域包列表 | `GET /v1/domain-packs` | `audit@0.1.0`，`digest=f5104722...`，`locked=true`，7 个文件 |
| 领域包校验 | `POST /v1/domain-packs/audit/validate` | `{"valid":true,"fileCount":7,"locked":true,...}` |

## 5. Worker 实跑证据

```text
$ DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory python -m worker.main --once
2026-12-15 15:26:57 INFO worker worker started database=sqlite:///./var/dev.db graph=memory poll_interval=2.0
2026-12-15 15:26:57 INFO worker job started job_id=cc66c127-... tenant_id=ab075df3-...
2026-12-15 15:26:57 INFO worker job succeeded job_id=cc66c127-... tenant_id=ab075df3-...
2026-12-15 15:26:57 INFO worker worker stopped, processed=1

$ curl -s /v1/jobs/cc66c127-... -H "X-Tenant-Id: $TA"
status=SUCCEEDED, attempts=1, startedAt=07:26:57.887, finishedAt=07:26:57.901,
result={"handled":"noop","echo":{"note":"阶段一冒烟"}}

$ sqlite3 var/dev.db "select action, object_type from audit_logs order by created_at;"
tenant.created|Tenant
tenant.created|Tenant
project.created|Project
project.created|Project
job.created|Job
job.started|Job
job.finished|Job
```

## 6. 图库真实失败路径（Neo4j 未启动）

以 `GRAPH_BACKEND=neo4j` 启动第二个实例（:8001）实测：

```text
$ curl -s /v1/graph/health
{"backend":"neo4j","available":false,
 "detail":"bolt://127.0.0.1:7687 不可用：ServiceUnavailable: Couldn't connect to 127.0.0.1:7687 ... (reason [Errno 111] Connection refused)"}

$ curl -o /dev/null -w '%{http_code}' /readyz                              → 503
$ curl -X POST /v1/graph/nodes ...                                        → 503
  {"error":{"code":"GRAPH_UNAVAILABLE","message":"图库写入失败: ServiceUnavailable: ..."}}
```

即：图库不可用时接口如实报错，不会降级为"假成功"。

## 7. 前端实跑证据

```text
$ cd apps/web && npm run build
$ vue-tsc --noEmit && vite build
✓ 1615 modules transformed. ✓ built in 4.86s
（提示单个 chunk > 500 kB，属 Element Plus 整包引入，本阶段未做按需拆包）

$ npm run dev → VITE v5.4.21 ready，http://localhost:5173/
$ curl -s http://127.0.0.1:5173/v1/tenants   # 代理到 8000，返回两个租户
```

浏览器实测（桌面 Chrome，同机）：

| 页面 | 验证点 | 结果 |
|---|---|---|
| `/` 项目列表 | 标题、项目表格出现"某风电场工程审计 / PRJ-A-001"、"最近任务"区域显示 `system.noop / SUCCEEDED`、无错误提示 | 通过 |
| `/graph` 图谱冒烟 | 图库连通性显示 `memory / 可用=是`；黄色横幅提示"不是 Neo4j"；节点表含 `clause-001`；输入 `clause-002` 点击"写入图库"后表格出现 `clause-002`（共 2 个） | 通过 |

## 8. 与验收矩阵的对应（第一阶段可判定项）

| 验收项 | 本阶段判定 | 证据 |
|---|---|---|
| 领域包可替换（不改核心代码） | 部分通过 | 领域包由 manifest 驱动，核心包无领域名词；但仅验证了 1 个领域包 |
| 租户隔离 | 应用层通过 | 11 个隔离用例 + curl 实测；RLS 未实现，属 Task 7 |
| 任务状态机与审计 | 通过 | 状态机单测 + Worker 实跑 + `audit_logs` 落库 |
| 条款正本 / 图谱可重建 / 双引擎 / 引用可信 / 动态更新 / 性能 | 不适用 | 属 Task 2–7，本阶段未实现 |

## 9. 明确未验证（禁止当作已完成）

1. PostgreSQL 16 实例上的迁移执行、连接池、外键级联行为。
2. Neo4j 5 真实读写、约束与索引、并发写入、真实图查询性能。
3. Redis / MinIO / OpenSearch 的业务接入与健康检查实际结果（Compose 未启动）。
4. 多 Worker 并发抢占、任务超时回收、重试退避、幂等键。
5. 生产形态下的 CORS、认证、限流、审计防篡改。
6. 任何模型服务与提示词效果（本阶段明确不调用模型）。
