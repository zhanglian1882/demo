# 第三阶段验收记录（规则 DSL 与规则引擎）

日期：2026-12-15
环境：Linux / Python 3.13.5 / Node 22.23.4；**无 Docker、无 Java、无可用 PostgreSQL 与 Neo4j 服务**
范围：设计文档 Task 4 的 Step 1–4（DSL Schema、五算子、版本/窗口/优先级/冲突、推理链）。
条款比对、影响分析、变更集、快照与整体回退（Step 5）**不在本阶段范围**。
本记录只写实际执行到的结果，未执行项直接标注“未验证”。

## 1. 交付物

| 交付物 | 路径 | 状态 |
|---|---|---|
| 规则/事实/疑点/推理链模型与迁移 | `packages/core/compliance_core/models/rule.py`、`infra/migrations/versions/0003_rules_findings.py` | 已实现；SQLite 实跑 + PG 离线 DDL 通过 |
| 规则仓储 | `packages/core/compliance_core/repositories/rules.py` | 已实现，全部租户隔离 |
| DSL 与 Schema | `packages/rules/compliance_rules/{dsl.py,rule.schema.json}` | 已实现 |
| 五个白名单算子 | `packages/rules/compliance_rules/operators.py` | 已实现；均有单元测试 |
| 校验/试跑/冲突预检 | `packages/rules/compliance_rules/validation.py` | 已实现 |
| 规则引擎 | `packages/rules/compliance_rules/engine.py` | 已实现；Finding + InferenceTrace |
| 规则 API | `apps/api/app/api/rules.py` | 创建版本/校验/列表/详情/启停 |
| 项目事实 API | `apps/api/app/api/facts.py` | 导入/内置样例/查询/清空 |
| 筛查与疑点 API | `apps/api/app/api/findings.py` | 202 筛查任务、Finding 列表/详情/trace |
| Worker 处理器 | `apps/worker/worker/handlers.py` | `rule.screening` 已注册 |
| 领域包规则 | `domain-packs/audit/rule-templates/*.yaml` | 6 条：保证金、有效期、资质、签约时限、发票一致性、资质存在性 |
| 样例事实 | `samples/project-facts.sample.json` | 9 个对象（Bid×3、Contract×2、Invoice×2、Award×2） |
| 前端 | `apps/web/src/views/{RulesView,FindingsView}.vue` | 构建通过；浏览器实测通过 |
| 文档 | `README.md`、`docs/rules.md`、`docs/api/rest.md`、本文件 | 已更新 |

## 2. 测试执行

```text
$ .venv/bin/python -m pytest -q
114 passed, 6 skipped, 2 warnings in 14.37s
```

跳过明细：`tests/integration/test_neo4j_graph.py` 的 6 个用例，原因统一为：

```text
未检测到 NEO4J_TEST_URI：本次执行环境无 Docker、无 Java，无法启动 Neo4j 5 实例；
该用例需要真实图库，故跳过（不代表图库读写已验证）
```

本阶段新增 27 个用例：

| 文件 | 覆盖点 |
|---|---|
| `tests/unit/test_rule_dsl.py`（11） | 6 条领域包规则有效且命中样例；非法算子/参数/字段/对象类型/版本/生效窗口；试跑步骤；冲突预检（重叠命中、疑点类型不同不报）；模板占位符 warning |
| `tests/unit/test_rule_operators.py`（10） | numeric（含 missing/skip）、time（资质到期、签约 30 日容差）、consistency（绝对/相对容差）、existence（缺失/期望值）、path（找到/缺失/跨租户隔离）、数值格式解析 |
| `tests/integration/test_rules_api.py`（5） | 201 建版本、409 重复、422 非法不落库、校验接口、列表/详情、启停、租户隔离 |
| `tests/integration/test_screening.py`（3） | 6 规则端到端 6 条 Finding、条款页码/bbox、优先级裁决与抑制痕、历史版本冻结、新版本生效、禁用/过期/草稿/条件不匹配跳过、跨租户 404 |

## 3. 迁移验证

```text
$ DATABASE_URL=sqlite:////tmp/stage3.db alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade 0002_documents_clauses -> 0003_rules_findings

$ sqlite3 /tmp/stage3.db ".tables"
alembic_version  audit_logs  clauses  document_versions  documents  entities
extracted_triples  findings  inference_traces  jobs  project_facts
projects  rule_definitions  rule_versions  tenants  users

$ DATABASE_URL=postgresql+psycopg://... alembic upgrade head --sql | wc -l
399
```

新增表：`rule_definitions`、`rule_versions`、`project_facts`、`findings`、`inference_traces`；
含 `ck_rule_versions_status`、`ck_findings_status`、`ck_traces_decision` 三个 CHECK 约束。
**未在真实 PostgreSQL 实例上执行过 0003 迁移**（环境无 Docker）。

## 4. 端到端实跑证据

服务：`DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory`（对象存储 local）。
演示租户：甲（`demo-a`）/乙（`demo-b`）；项目：`某风电场工程审计（演示）`。

| 步骤 | 请求/动作 | 实际结果 |
|---|---|---|
| 上传样例 PDF | `POST /v1/projects/{id}/documents` | 202，`duplicate=false`，返回 documentId/versionId/jobId |
| 创建 6 条规则 | `POST /v1/rules/versions`（YAML→JSON） | 全部 201，`latestVersion=1.0.0` |
| 导入样例事实 | `POST /v1/projects/{id}/facts/sample` | 200，`imported=9, total=9` |
| 发起筛查 | `POST /v1/projects/{id}/screenings` | 202 + jobId，`jobType=rule.screening` |
| Worker 执行 | `python -m worker.main --max-jobs 1` ×2 | 文档解析任务与筛查任务均 SUCCEEDED |
| 首次筛查结果 | `GET /v1/jobs/{jobId}` | `evaluatedRules=6`、`evaluatedObjectRulePairs=14`、`hits=6`、`findings=6`、`suppressed=0`、`traces=6`、`skippedRules=[]` |
| 疑点列表 | `GET /v1/findings?jobId=...` | 6 条：BID-2026-001 保证金超限；BID-2026-002 有效期不足 + 资质过期；CON-2026-001 签约超期；INV-2026-001 发票金额不一致；AWD-2026-001 资质证书缺失 |
| 推理链 | `GET /v1/findings/{id}/trace` | 步骤 `applicability → resolve_field ×2 → numeric_compare(VIOLATION)`；`decision=SELECTED` |
| 条款坐标 | 同上 `legalBasis` | `工程采购管理办法#第五条` 已定位：`page=2`、`bbox=[56.0,155.54,361.08,169.91]`；`招标投标法实施条例#第二十六条` 未入库，如实标记 `resolved=false` |
| 冲突预检 | 校验 1.5% 内控规则 | `valid=true`，与 `AUDIT-BID-BOND-001` 冲突 1 条；试跑 `hitCount=2` |
| 优先级裁决 | 内控规则 priority=200 + 保证金 1.1.0 priority=100 同时命中 BID-2026-001 | Finding 采纳 `AUDIT-BID-BOND-CTRL-007@1.0.0`；保证金 1.1.0 trace `SUPPRESSED`，`suppressedByTraceId` 指向采纳链，末步 `priority_arbitration` |
| 历史冻结 | 创建 1.1.0 后查第一次疑点 | 仍为 `AUDIT-BID-BOND-001@1.0.0`，checksum 未变，`ruleSnapshot.version=1.0.0` |
| 新版本生效 | 第二次筛查 | `ruleVersions` 中保证金为 `1.1.0`；阈值由 2% 变为 1%，BID-2026-002 也开始命中 |
| 禁用规则 | 禁用内控规则后再筛查 | `skippedRules` 含 `RULE_DISABLED`；BID-2026-001 改由保证金 1.1.0 采纳 |
| 过期规则 | 创建 `effectiveTo=2025-12-31` 的规则 | `skippedRules` 含 `RULE_EXPIRED`，不产生 Finding |
| 草稿规则 | `status=draft` | `skippedRules` 含 `RULE_DRAFT` |
| 条件不匹配 | 规则 stages=`[验收]` 对 Bid 事实 | 不进入执行，任务 `findings=0` |
| 跨租户 | 乙租户查甲的规则/疑点/trace | 规则列表 `[]`；疑点与 trace `404` |
| 前端规则页 | 浏览器 `/rules` | 通过：8 条规则（6 条模板 + 1 条内控 + 1 条过期）、版本数/状态、详情抽屉、不可变 JSON 与 checksum |
| 前端疑点页 | 浏览器 `/findings` | 通过：疑点列表、规则版本（已冻结）、条款页码/bbox、SELECTED 推理链均可见 |

## 5. 未验证 / 明确不承诺

1. **PostgreSQL 未在真实实例上运行 0003 迁移**：只有 PG 离线 DDL（399 行）与 SQLite 等价执行。
2. **Neo4j 未连通**：path 算子只在 `memory` 桩上做了单元测试与租户隔离测试；
   真实图库查询性能与并发未验证。
3. **Redis / MinIO / OpenSearch 未接入**：仍只有 Compose 配置与健康检查。
4. **未接大模型**：无模型筛查、无提示词调用、无向量检索。
5. **未实现条款比对、影响分析、变更集、快照、整体回退**（Task 4 Step 5）。
6. **未做权限体系**：租户通过 `X-Tenant-Id` 声明；未接入 OIDC/RBAC，也未启用 PostgreSQL RLS。
7. **重复筛查不幂等**：同一项目多次筛查会新增 Finding（保留历史），没有“同任务重跑覆盖”语义。
8. 规则执行与任务队列为单 Worker 轮询，无 `FOR UPDATE SKIP LOCKED`、重试退避与分布式锁。

## 6. 结论

规则 DSL、五个白名单算子、Schema/字段白名单/静态检查、样例试跑、冲突预检、
版本/生效窗口/优先级、Finding 与推理链、禁用/过期/条件不匹配处理、历史版本冻结、
跨租户隔离均已在本环境实跑通过；规则页面与疑点/推理链页面已在浏览器验证。
数据库与图库服务本身的可用性仍受环境限制，未做真实实例验证。
