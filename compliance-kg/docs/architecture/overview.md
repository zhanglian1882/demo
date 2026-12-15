# 架构说明（第一阶段）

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

## 7. 与后续任务的衔接点

| 后续任务 | 本阶段已预留的接口 |
|---|---|
| Task 2 文档接入与条款库 | `jobs` 的 `job_type` 约定 `<domain>.<action>`；`Project` 已绑定 `domain_pack_id` |
| Task 3 本体与抽取 | `DomainPack.ontologyRef` 与文件摘要；`graph` 适配层 |
| Task 4 规则引擎 | `ruleTemplateRefs` 登记；`Job` 状态机与审计留痕 |
| Task 5 筛查融合 | `screeningFlowRef` 流程定义（阶段与 jobType 映射已写） |
| Task 6 报告 | `reportTemplateRefs` 模板与变量声明 |
| Task 7 安全运维 | 租户隔离测试基线；需补 RLS、密钥、备份、监控 |
