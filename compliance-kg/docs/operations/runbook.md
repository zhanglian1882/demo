# 运维手册（第一阶段）

## 1. 依赖服务

`infra/compose/docker-compose.yml` 定义 5 个服务，本阶段只有前两个进入业务路径：

| 服务 | 镜像 | 端口 | 本阶段用途 |
|---|---|---|---|
| postgres | `postgres:16-alpine` | 5432 | 业务正本（已接入） |
| neo4j | `neo4j:5-community` | 7474 / 7687 | 图视图（已接入最小读写） |
| redis | `redis:7-alpine` | 6379 | 仅健康检查，未接入 |
| minio | `minio/minio:latest` | 9000 / 9001 | 仅健康检查，未接入 |
| opensearch | `opensearchproject/opensearch:2.15.0` | 9200 / 9600 | 仅健康检查，未接入 |

```bash
cp infra/compose/.env.example infra/compose/.env
docker compose -f infra/compose/docker-compose.yml up -d
docker compose -f infra/compose/docker-compose.yml ps        # 查看健康状态
```

端口/密码通过 `infra/compose/.env` 覆盖；应用侧对应读取 `DATABASE_URL`、`NEO4J_*`。

> 本次执行环境没有 `docker` 命令（`docker: command not found`），以上 Compose 未实际启动，
> 因此 PostgreSQL / Neo4j / Redis / MinIO / OpenSearch 均为**配置就绪、服务未运行**。

## 2. 应用启动顺序

1. `postgres` 健康 → `alembic upgrade head`（建表）
2. `neo4j` 健康 → 启动 API（`/readyz` 才会整体返回 200）
3. 启动 Worker（与 API 同库；图存储配置需一致）
4. 启动 Web（`VITE` 开发服务器代理 `/v1` 到 8000）

```bash
# 建表
set -a && . ./.env && set +a
make migrate

# API
make api            # uvicorn app.main:app --app-dir apps/api --host 0.0.0.0 --port 8000

# Worker
make worker         # python -m worker.main --poll-interval 2.0
```

Worker 参数：

| 参数 | 说明 |
|---|---|
| `--once` | 最多处理一个任务后退出（CI / 自测） |
| `--max-jobs N` | 处理 N 个任务后退出 |
| `--poll-interval S` | 空闲轮询间隔（秒） |
| `--log-level` | 日志级别，默认 INFO |

## 3. 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://compliance:compliance@127.0.0.1:5432/compliance_kg` | 正本连接串；测试/演示可临时用 `sqlite:///./var/dev.db` |
| `GRAPH_BACKEND` | `neo4j` | `neo4j` 或 `memory`（内存桩，非图库） |
| `NEO4J_URI` / `NEO4J_USER` / `NEO4J_PASSWORD` / `NEO4J_DATABASE` | `bolt://127.0.0.1:7687` / `neo4j` / `compliance-kg` / `neo4j` | 图库连接 |
| `NEO4J_TIMEOUT` | `5.0` | 连接超时（秒） |
| `DOMAIN_PACK_ROOT` | `<repo>/domain-packs` | 领域包根目录 |
| `CORS_ORIGINS` | `http://127.0.0.1:5173,http://localhost:5173` | 允许的前端来源 |
| `WORKER_POLL_INTERVAL` | `2.0` | Worker 轮询间隔 |
| `OBJECT_STORE_BACKEND` | `local` | `local`（本地文件系统）或 `minio` |
| `LOCAL_STORAGE_ROOT` | `<repo>/var/objects` | 本地对象存储根目录，按 `{tenantId}/{documentId}/v{n}/` 分目录 |
| `MINIO_ENDPOINT` / `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` / `MINIO_BUCKET` / `MINIO_SECURE` | 见 `.env.example` | MinIO 连接（需 `pip install -e ".[minio]"`） |
| `MAX_UPLOAD_BYTES` | `52428800` | 单文件上传上限 |
| `MEMORY_GRAPH_PATH` | `<repo>/var/memory-graph.json` | 仅 `GRAPH_BACKEND=memory` 时生效；桩数据落盘，供 API/Worker 跨进程共享 |
| `EXPORT_ROOT` | `<repo>/var/exports` | 报告导出文件根目录，按 `{tenantId}/{reportId}/` 分目录；下载接口只允许读取该目录 |
| `PDF_CJK_FONT` | 空 | 可选的 CJK TTF 路径；设置后 PDF 优先嵌入该字体。未设置且本机只有 CFF/TTC 时回退 `STSong-Light` CID 字体，并在导出记录标注 `fontEmbedded=false` |

配置集中在 `packages/core/compliance_core/config.py`，API 与 Worker 共用，避免两处漂移。

## 4. 领域包变更流程

```bash
# 1) 修改 manifest.yaml 或引用文件后先校验
make validate-pack
# 2) 重新生成版本锁（务必提交 manifest.lock.json）
make lock-pack
# 3) 重启 API 后确认线上加载的 digest
curl -s http://127.0.0.1:8000/v1/domain-packs | head -c 300
```

若忘记刷新锁，API 会返回 `500 DOMAIN_PACK_INVALID` 并说明"内容与版本锁不一致"——这是预期行为，
防止规则/提示词被静默替换。

## 5. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| `/readyz` 503，graph 不可用，`Connection refused` | Neo4j 未启动 | `docker compose up -d neo4j`，或临时 `GRAPH_BACKEND=memory` 仅做链路冒烟 |
| `/v1/graph/nodes` 503 `GRAPH_UNAVAILABLE` | 同上；message 内含真实异常 | 先看 `/v1/graph/health` 的 `detail` |
| `401/400` 不应出现但 `400 TENANT_CONTEXT_REQUIRED` 出现 | 请求缺少 `X-Tenant-Id` | 前端通过租户下拉框选择；curl 需显式带 header |
| 访问项目/任务 404 但 ID 正确 | 当前租户不是对象所属租户 | 切换租户；跨租户返回 404 是设计行为 |
| `make migrate` 报连接失败 | PostgreSQL 未起或 `.env` 未加载 | 先 `compose ps` 确认 healthy，再 `set -a && . ./.env && set +a` |
| Worker 不处理任务 | Worker 未启动 / jobType 未注册 | 看 Worker 日志；未注册类型会被置为 `FAILED` 并写明原因 |
| 前端页面空白并报跨域 | 直接访问 8000 而非 5173 | 走 `npm run dev`（Vite 代理 `/v1`），或把前端地址加入 `CORS_ORIGINS` |
| 文档一直 `QUEUED` | Worker 未启动 | 启动 `make worker`；仓库型任务可用 `--once` 单步验证 |
| 文档 `FAILED`，错误含 `ParseError` | 文件损坏 / 扫描件无文本 / 类型不支持 | 看 `errorMessage`；扫描件需 OCR（未实现）；修复后可点「重试解析」 |
| `409 DOCUMENT_NOT_PARSED` | 该版本还没解析成功 | 先跑 Worker，或查看版本的 `errorMessage` |
| `404 GRAPH_PROJECTION_MISSING` | 图库里没有该文档的投影 | 解析成功后 Worker 才会投影；若刚换过图后端（如从 memory 切 Neo4j），需要重新解析一次 |
| 图页面节点比预期少 | 子图深度不足 | 条款树有"章/节/条/项"多层，默认深度 4 才能展开到实体；可用 `?depth=4` |
| memory 桩数据串了/不一致 | 桩文件被多个进程读写 | 删掉 `var/memory-graph.json` 后重新解析；生产请用 Neo4j |

## 6. 日志与排查

- API：`var/api.log`（本地运行时重定向）；Worker：标准输出，含 `job_id`、`tenant_id`、`job_type`。
- 任务留痕：`audit_logs` 表按 `tenant_id + created_at` 建索引，可用 SQL 直接核对：

```sql
SELECT action, object_type, tenant_id, created_at
FROM audit_logs ORDER BY created_at DESC LIMIT 20;
```

- 卡住的任务：`SELECT id, job_type, status, attempts FROM jobs WHERE status IN ('QUEUED','RUNNING');`
  单实例 Worker 下可将长时间 `RUNNING` 的任务人工改回 `QUEUED` 重试（本阶段无自动超时回收）。

## 7. 已知限制（运维侧）

1. 无 Docker 的环境下只能用 SQLite + `memory` 图后端做链路冒烟，**不是部署形态**。
2. Worker 为单实例轮询，多 Worker 需要 `SELECT ... FOR UPDATE SKIP LOCKED`（未实现）。
3. 无自动重试/退避、无任务超时回收、无幂等键。
4. 无监控指标与告警（Task 7）；当前只有 `/healthz`、`/readyz` 与结构化日志。
5. 无备份/恢复脚本；`pgdata`、`neo4jdata` 为 Compose 命名卷。
6. 第二阶段的对象存储默认是本地目录，多副本部署需要改成 MinIO（实现已提供，但未在真实 MinIO 上验证）。
7. `memory` 图桩的文件持久化只适合单机开发；多进程并发写同一文件没有锁保护。
8. 文档解析是同步长任务（Worker 内一次跑完），超大文件会长时间占用 Worker；暂无任务超时与心跳。
