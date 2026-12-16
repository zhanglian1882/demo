# 第八阶段验收记录：安全、运维、性能与验收

- 验收日期：2026-12-16
- 执行环境：Linux 6.18.5 x86_64，5 vCPU，Python 3.13.5；SQLite `var/dev.db`（WAL）；
  memory 图后端；单进程 uvicorn + 单 Worker；**无 Docker / PostgreSQL / Neo4j / Java**；
  **未接公网 IdP**；未安装 `cryptography`（RS256/JWKS 未验证）。
- 测试基线：`180 passed, 6 skipped` → 本阶段 **212 passed, 6 skipped**
  （跳过均为 Neo4j 集成用例；新增 32 个用例）。
- 结论：认证授权、审计、日志、指标、告警、系统管理与验收矩阵均完成并有实际运行证据；
  **RLS 只做了 PostgreSQL 离线 DDL 校验**，**20 并发解析压测未达标**（SQLite 单写者），
  两项均已如实记录，不冒充已验证/已达标。

## 1. 交付范围

| 需求 | 实现 | 验收证据 |
|---|---|---|
| OIDC 授权码 + PKCE | `compliance_security.oidc.MockIdP`，校验 client/redirect/challenge/verifier、一次性授权码与 TTL | `tests/unit/test_security_units.py::test_pkce_authorization_code_flow`、`tests/integration/test_auth_rbac.py::test_pkce_authorization_code_end_to_end` |
| JWT 校验（JWKS/本地密钥） | HS256 本地密钥完整校验；RS256/JWKS 代码路径在缺 `cryptography` 时显式报错 | `test_jwt_roundtrip_and_verifier`、`test_jwt_rs256_without_jwks_is_explicit_error` |
| claims → 角色映射 | `roles` / `realm_access.roles` / `groups`，大小写与 `ROLE_` 前缀、别名归一 | `test_roles_from_claim_variants`、`test_normalize_role_aliases` |
| 权限点覆盖 | `view/review/report.generate/report.approve/report.export/rule.manage/system.manage/document.manage` | `test_role_permissions_boundaries`、`tests/integration/test_admin_api.py::test_roles_endpoint_lists_permissions` |
| operator/auditor 等角色 | ADMIN / AUDITOR / OPERATOR / VIEWER | 同上 + `/v1/admin/roles` |
| 前端登录态与 401/403 | `/login` 页（开发模式/令牌模式）、`Authorization` 自动附带、401 清理令牌跳登录、403 全局提示 | `npm run build` + 浏览器实测：header 模式 `/login`、`/admin`；token 模式用 `u-admin` 登录成功、头部显示 `u-admin / ADMIN`、`/admin` 三个页签可见 |
| 行级权限 | 迁移 `0008_tenant_rls`：39 张业务表 `ENABLE/FORCE RLS` + `tenant_isolation` 策略；请求注入 `SET LOCAL app.tenant_id` | `tests/integration/test_metrics_rls.py::test_rls_offline_postgresql_ddl`、`test_rls_helper_is_noop_on_sqlite` |
| 审计扩展 | 登录/令牌/用户/角色/规则/导出/下载写 `audit_logs`，`detail.traceId` 可串联 | `test_me_and_login_audit`、`test_user_crud_and_role_change_audit` |
| 结构化日志 traceId | `TraceMiddleware` + `compliance_core.logging` JSON Lines，响应头 `X-Trace-Id` | `test_metrics_endpoint_and_trace_id` |
| Prometheus 指标与 /metrics | `compliance_core.metrics` 自实现 counter/gauge/histogram；HTTP、队列、解析耗时、引用拒绝、图写入失败、导出失败、可用性 | `test_metrics_endpoint_and_trace_id`、实测 `/metrics` 输出 |
| 健康检查 | 复用 `/healthz`、`/readyz`（真实探测 DB/图库） | `GET /readyz` 200 |
| 告警规则 | `infra/monitoring/alerts.yml`（积压/错误率/图库不可用/导出失败等 9 条） | `test_alerts_file_has_required_rules` |
| 压测脚本 | `scripts/loadtest_task7.py`，自动引导数据，输出 p50/p95/p99、错误率、环境 | `test_loadtest_script_smoke`、真实运行见第 5 节 |
| 系统管理页 | `/admin`：用户、角色与权限、审计日志查询 | 浏览器实测：38 行审计记录、三个页签 |
| 20 场景验收矩阵 | `docs/acceptance/final.md` | 本文件与 final.md |

## 2. 认证与授权设计

### 2.1 两种认证模式

- `AUTH_MODE=header`（默认）：沿用 `X-Tenant-Id` + `X-Actor-Id`，角色固定 ADMIN。
  目的是保持既有 180 个用例与本地联调不受影响；**这是开发模式，不是生产形态**。
- `AUTH_MODE=token`：必须 `Authorization: Bearer <JWT>`，租户与操作人取自 claims；
  请求头租户与令牌租户不一致返回 `403 TENANT_MISMATCH`；缺失/非法/过期返回
  `401` + `WWW-Authenticate: Bearer`。

### 2.2 角色与权限

| 权限点 | ADMIN | AUDITOR | OPERATOR | VIEWER |
|---|---|---|---|---|
| view | ✓ | ✓ | ✓ | ✓ |
| review | ✓ | ✓ | ✓ | — |
| report.generate | ✓ | ✓ | ✓ | — |
| report.approve | ✓ | ✓ | — | — |
| report.export | ✓ | ✓ | ✓ | — |
| rule.manage | ✓ | — | — | — |
| system.manage | ✓ | — | — | — |
| document.manage | ✓ | — | ✓ | — |

越权统一 `403 FORBIDDEN`，`details.requiredPermission` 返回缺失权限点，前端据此提示。

### 2.3 Mock IdP 与真实 IdP 的边界

- Mock IdP 严格校验授权码流程与 PKCE，但**自动批准授权**，授权码保存在进程内存；
- 签发令牌为 HS256，claims 对齐 OIDC（`iss/sub/aud/exp/iat/tenant_id/roles`）；
- 生产应关闭 `MOCK_IDP_ENABLED`，配置 `OIDC_ISSUER` + `OIDC_JWKS_URI`，并安装
  `cryptography` 以启用 RS256 验签（本环境未验证）。

## 3. 行级安全（RLS）

`0008_tenant_rls` 对 39 张含 `tenant_id` 的业务表生成：

```sql
ALTER TABLE <t> ENABLE ROW LEVEL SECURITY;
ALTER TABLE <t> FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON <t>;
CREATE POLICY tenant_isolation ON <t>
  USING (tenant_id = current_setting('app.tenant_id', true))
  WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
```

- 策略文本由 `compliance_security.rls.tenant_policy_statements` 生成，迁移与离线校验共用；
- 请求在 `require_tenant` 解析出租户后执行 `SET LOCAL app.tenant_id = '<id>'`，
  事务结束自动失效；`tenant_id` 经白名单正则校验后才拼接（`SET LOCAL` 不支持绑定参数）；
- `tenants` 是租户注册表（引导数据），不启用 RLS，否则校验租户存在性时会被策略拦截。

**验证边界**：本环境没有 PostgreSQL，只做了离线 PG DDL 断言（策略数量、语句文本）；
SQLite 没有 RLS，`apply_tenant_setting` 明确返回 `False`。SQLite 下跨租户仍由仓储层
保证（已有 `test_api_tenant_isolation.py` 等用例）。**未在真实 PG 上验证策略生效。**

## 4. 审计、日志与指标

- 审计动作新增：`auth.login.succeeded/failed`、`auth.token.issued/rejected`、
  `auth.user.created/updated`、`auth.role.changed`；规则变更沿用
  `rule.version.created` / `rule.status.changed`；导出沿用 `report.exported` /
  `report.export.downloaded`；图谱投影失败新增 `graph.write.failed`。
- 每个请求生成或透传 `X-Trace-Id`，JSON 日志字段：`ts/level/logger/message/traceId/
  method/path/status/durationMs`；登录审计 `detail.traceId` 与响应头一致。
- `/metrics` 指标：

| 指标 | 类型 | 来源 |
|---|---|---|
| `http_requests_total{method,route,status}` | counter | 请求中间件 |
| `http_request_duration_seconds` | histogram | 请求中间件 |
| `http_request_errors_total{method,status}` | counter | 4xx/5xx |
| `job_queue_depth{status}` | gauge | `jobs` 聚合 |
| `job_failures_total` | gauge | `jobs` 聚合 |
| `parse_duration_seconds` | histogram | `document_versions.parse_duration_ms` |
| `citation_rejected_total` | gauge | `citation_checks.accepted=false` |
| `graph_write_failures_total` | gauge | `audit_logs: graph.write.failed` |
| `report_export_failures_total` | gauge | `report_exports.status=FAILED` |
| `database_available` / `graph_available` | gauge | 抓取时真实探测 |

- 告警规则：任务积压、5xx 错误率、P95 延迟、图库不可用、数据库不可用、
  图写入失败、任务失败激增、导出失败、引用拒绝激增。

## 5. 压测（真实运行）

命令：

```bash
python scripts/loadtest_task7.py --base-url http://127.0.0.1:8000 \
  --review-requests 100 --review-concurrency 100 \
  --parse-requests 20 --parse-concurrency 20 \
  --timeout 240 --job-timeout 400 --json-out var/loadtest-task7.json
```

环境：Linux 6.18.5，5 vCPU，Python 3.13.5，单 uvicorn 进程，SQLite WAL（busy_timeout=15s），
memory 图后端，单 Worker。

| 负载 | 并发 | 请求/完成 | 错误率 | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| 复核列表查询 | 100 | 100/100 | 0% | 495.7 ms | 589.6 ms | 594.2 ms |
| 解析提交（上传 DOCX） | 20 | 20/20 | **40%**（8×HTTP 500） | 15,322.9 ms | 120,661.0 ms | 120,687.7 ms |
| 解析任务端到端 | — | 12/12 | 0% | 120,946.5 ms | 121,439.0 ms | 121,447.6 ms |

结论：**复核查询达到 100 并发目标**；**解析 20 并发未达标**。瓶颈是 SQLite 单写者：
并发上传在“读事务升级为写事务”时返回 `database is locked`（8/20 为 500），
写锁排队把成功请求的 p95 拉到约 120s。Worker 已加入锁冲突重试，不会因此退出；
12 个入队任务全部成功。生产正本为 PostgreSQL 16，但本环境无 PG，
**未在 PG 上复测，不能据此宣称达标**。

## 6. 测试

```bash
.venv/bin/python -m pytest -q
# 212 passed, 6 skipped
```

新增用例：

- `tests/unit/test_security_units.py`（14）：角色映射、权限边界、JWT 正/负例、PKCE、RLS 语句与注入防护；
- `tests/integration/test_auth_rbac.py`（9）：401/403、角色越权、跨租户、PKCE 端到端、登录审计；
- `tests/integration/test_admin_api.py`（4）：用户 CRUD、角色变更审计、跨租户隔离、系统信息；
- `tests/integration/test_metrics_rls.py`（6）：指标端点、traceId、告警文件、PG 离线 RLS DDL、SQLite 列变更、RLS no-op；
- `tests/integration/test_loadtest_smoke.py`（1）：真实 uvicorn + 压测脚本冒烟。

跳过：`tests/integration/test_neo4j_graph.py` 6 个用例（无 Docker/Java/Neo4j）。

## 7. 已知限制（第八阶段）

1. RS256/JWKS 验签未验证（缺 `cryptography`）；真实 IdP 接入前需补测。
2. RLS 仅离线 DDL 校验，未在 PostgreSQL 实机验证策略生效；SQLite 只验证仓储隔离。
3. Mock IdP 授权码为进程内存状态，不适用于多副本/生产。
4. 审计日志无哈希链，防篡改仍靠数据库权限与应用约束。
5. 系统管理页是最小实现（用户/角色/审计查询），无用户删除、无分页控件、无批量导入。
6. 压测未达标项为 SQLite 并发写，非业务逻辑失败；需在 PostgreSQL 环境复测。
