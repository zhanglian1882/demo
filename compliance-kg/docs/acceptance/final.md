# 最终验收矩阵：20 个核心场景

- 验收日期：2026-12-16
- 环境：Linux 6.18.5，5 vCPU，Python 3.13.5；SQLite（WAL）`var/dev.db`；memory 图后端；
  `AUTH_MODE=header`（默认）与 `token`（测试内注入）；**无 Docker / PostgreSQL / Neo4j**；
  未接公网 IdP、未接公网大模型。
- 全量测试：`.venv/bin/python -m pytest -q` → **212 passed, 6 skipped**
  （跳过均为 Neo4j 集成用例：`tests/integration/test_neo4j_graph.py`，无 Docker/Java）。
- 结论口径：**PASS** = 有自动化测试或本次实际运行证据；**FAIL** = 实测未达标；
  **未验证** = 环境不具备，无法给出结论（不冒充通过）。

## 1. 矩阵

| # | 场景 | 证据（测试 / 命令 / 文件） | 结论 |
|---|---|---|---|
| 1 | 上传 → 解析 → 条款 → 图谱写入 | `tests/integration/test_documents_api.py::test_upload_parse_clauses_graph_end_to_end`；`GET /v1/documents/{id}/clauses` | PASS |
| 2 | 重复上传去重 + 版本链（supersedes 边） | `test_duplicate_upload_is_deduplicated`、`test_new_version_chain_and_supersedes_edge` | PASS |
| 3 | 规则 DSL 校验、字段白名单、冲突预检 | `tests/unit/test_rule_dsl.py`（11 个用例）、`tests/integration/test_rules_api.py` | PASS |
| 4 | 规则筛查、优先级仲裁、版本冻结、窗口/草稿跳过 | `tests/integration/test_screening.py`（3 个用例）、`tests/unit/test_screening_fusion.py` | PASS |
| 5 | 条款比对与影响分析（新增/修改/废止/拆分/合并） | `tests/unit/test_clause_diff.py`（7 个用例） | PASS |
| 6 | 变更集应用、快照与回滚 | `test_version_compare_impact_changeset_apply_rollback_and_freeze`、`test_apply_failure_rolls_back_whole_change_set` | PASS |
| 7 | 质量闸门整批拒入（不写图）与修复后重跑 | `tests/integration/test_quality_api.py::test_bad_batch_is_blocked_and_does_not_write_graph`、`test_precheck_does_not_persist_and_rerun_after_fix` | PASS |
| 8 | 融合归并、强标识合并、重复三元组去重、冲突裁决 | `test_good_batch_fuses_dedupes_and_supports_decisions`、`tests/unit/test_quality_gate.py` | PASS |
| 9 | 三路检索（BM25/向量/关系）+ RRF + 租户/效力过滤 | `tests/unit/test_retrieval.py`、`tests/integration/test_retrieval_api.py::test_three_channels_hybrid_rrf_and_filters` | PASS |
| 10 | 引用校验拒绝伪造条款、错误坐标、引文不一致 | `tests/unit/test_citation_validation.py`、`test_fixture_provider_bad_evidence_is_rejected` | PASS |
| 11 | 双引擎筛查与结果融合（一致/冲突/单引擎） | `test_dual_screening_fuses_and_reports_citations`、`tests/unit/test_screening_fusion.py` | PASS |
| 12 | 引擎故障隔离（模型失败/规则失败/双失败） | `test_model_failure_is_isolated_and_marked_incomplete`、`test_rule_failure_is_isolated_and_model_results_return`、`test_both_engines_failing_marks_job_failed` | PASS |
| 13 | 人工复核流转、批量复核、留痕 | `tests/integration/test_review_reports_api.py::test_review_report_export_end_to_end`；`docs/acceptance/stage7.md` | PASS |
| 14 | 报告生成、复核、审批；未复核/未审批禁止导出 | 同上；`409 REPORT_NOT_APPROVED` / `REPORT_FINDINGS_NOT_REVIEWED` | PASS |
| 15 | Word/Excel/PDF 三格式导出（水印、指纹、下载） | 同上；`report_exports.sha256` 与下载内容比对 | PASS |
| 16 | 报告版本对比、运营统计、误报回流 | `test_review_report_export_end_to_end`；`docs/acceptance/stage7.md` 第 11.3 节 | PASS |
| 17 | 租户隔离：仓储层 + API 跨租户 404 | `tests/integration/test_api_tenant_isolation.py`（11 个用例）、`test_admin_api.py::test_admin_resources_are_tenant_isolated`、`test_auth_rbac.py::test_tenant_mismatch_and_cross_tenant_isolation` | PASS（仓储/API） |
| 17b | 租户隔离：PostgreSQL RLS 策略实际生效 | `test_rls_offline_postgresql_ddl` 仅校验离线 DDL；`test_rls_helper_is_noop_on_sqlite` 证明 SQLite 不适用 | **未验证**（无 PostgreSQL） |
| 18 | OIDC 授权码 + PKCE、JWT 校验、claims→角色、RBAC 403 | `tests/unit/test_security_units.py`、`tests/integration/test_auth_rbac.py`（9 个用例）；浏览器 token 模式实测 `u-admin` 登录、`/admin` 可见 | PASS |
| 18b | RS256/JWKS 验签 | `test_jwt_rs256_without_jwks_is_explicit_error` 证明缺依赖时明确报错；未安装 `cryptography`，无 JWKS 端点 | **未验证** |
| 19 | 审计日志（登录/角色/规则/导出）、traceId 链路、指标、告警规则 | `test_me_and_login_audit`、`test_user_crud_and_role_change_audit`、`test_metrics_endpoint_and_trace_id`、`test_alerts_file_has_required_rules` | PASS |
| 20 | 压测：100 并发复核查询 + 20 并发解析 | `scripts/loadtest_task7.py` 实跑（见下方第 2 节），`tests/integration/test_loadtest_smoke.py` | **复核 PASS / 解析 FAIL** |
| 20b | 图数据库真实读写与跨租户隔离 | `tests/integration/test_neo4j_graph.py` 6 个用例全部跳过 | **未验证**（无 Neo4j） |

## 2. 压测实测数据

环境：Linux 6.18.5，5 vCPU，Python 3.13.5；单进程 uvicorn；SQLite WAL（busy_timeout=15s）；
memory 图后端；单 Worker。命令：

```bash
python scripts/loadtest_task7.py --base-url http://127.0.0.1:8000 \
  --review-requests 100 --review-concurrency 100 \
  --parse-requests 20 --parse-concurrency 20 \
  --timeout 240 --job-timeout 400 --json-out var/loadtest-task7.json
```

| 负载 | 并发 | 请求/完成 | 错误率 | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| 复核列表查询 | 100 | 100/100 | 0% | 495.7 ms | 589.6 ms | 594.2 ms |
| 解析提交 | 20 | 20/20 | 40%（8×500） | 15,322.9 ms | 120,661.0 ms | 120,687.7 ms |
| 解析端到端（入队→终态） | — | 12/12 | 0% | 120,946.5 ms | 121,439.0 ms | 121,447.6 ms |

判定：复核查询 **PASS**；解析并发 **FAIL（未达标）**。瓶颈与证据：

- `/metrics` 中 `http_requests_total{route="/v1/projects/{project_id}/documents",status="500"} 8`；
- API 日志与 SQLite 返回 `database is locked`（并发上传的读事务升级为写事务）；
- Worker 已对锁冲突重试：12 个入队任务全部 `SUCCEEDED`，`job_failures_total 0`；
- 生产正本为 PostgreSQL 16，但本环境无 PG，**未复测、不宣称在 PG 上达标**。

## 3. 未验证项清单（如实记录）

1. **PostgreSQL RLS 实机生效**：只有离线 DDL 断言（39 张表、策略文本、`current_setting`）。
2. **Neo4j 图库真实读写/隔离**：6 个集成用例因无 `NEO4J_TEST_URI` 跳过。
3. **RS256/JWKS 验签**：未安装 `cryptography`，仅有 HS256 与“未配置 JWKS 明确报错”的验证。
4. **真实 IdP 联调**：未接公网 IdP，使用本地 Mock IdP（已标注）。
5. **PostgreSQL 并发压测**：SQLite 单写者导致解析并发达标不了，PG 复测待补。
6. **对象存储 MinIO / OpenSearch 真实索引**：沿用前序阶段边界，未在真实服务上验证。

## 4. 证据文件索引

| 类别 | 文件 |
|---|---|
| 安全实现 | `packages/security/compliance_security/{roles,jwt,oidc,auth,rls,audit}.py` |
| API 鉴权与运维 | `apps/api/app/{deps,middleware,main}.py`、`apps/api/app/api/{auth,admin,system}.py` |
| 迁移 | `infra/migrations/versions/0008_tenant_rls.py` |
| 指标与告警 | `packages/core/compliance_core/{metrics,logging}.py`、`infra/monitoring/{alerts,prometheus}.yml` |
| 压测 | `scripts/loadtest_task7.py`、运行结果 `var/loadtest-task7.json`（不入库） |
| 前端 | `apps/web/src/views/{LoginView,AdminView}.vue`、`apps/web/src/{api,state,router}.ts`、`App.vue` |
| 阶段记录 | `docs/acceptance/stage8.md`、`docs/acceptance/stage1.md` ~ `stage7.md` |
