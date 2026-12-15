# 第四阶段验收记录（条款比对、影响分析、变更集、快照与回退）

日期：2026-12-15
环境：Linux / Python 3.13.5 / Node 22.23.4；**无 Docker、无 Java、无可用 PostgreSQL 与 Neo4j 服务**
范围：设计文档 Task 4 Step 5 与「动态更新流程」第 2–9 步。
本记录只写实际执行到的结果；未执行项直接标注“未验证”。

## 1. 交付物

| 交付物 | 路径 | 状态 |
|---|---|---|
| 差异/变更集/影响项/快照/效力/索引模型 | `packages/core/compliance_core/models/change.py` | 已实现 |
| 迁移 0004 | `infra/migrations/versions/0004_changes_snapshots.py` | SQLite 实跑 + PG 离线 DDL 通过 |
| 动态更新仓储 | `packages/core/compliance_core/repositories/changes.py` | 已实现，全部租户隔离 |
| 条款比对（五类差异 + 人工锚定） | `packages/changes/compliance_changes/diff.py` | 已实现；单元测试覆盖 |
| 影响分析 | `packages/changes/compliance_changes/impact.py` | 已实现；历史 Finding 标记受保护 |
| 快照 / 应用 / 失败回滚 / 回退 | `packages/changes/compliance_changes/changeset.py` | 已实现 |
| 编排（比对预览、变更集创建） | `packages/changes/compliance_changes/service.py` | 已实现 |
| 动态更新 API | `apps/api/app/api/changes.py` | 11 个接口，见下 |
| 图存储单节点删除 | `packages/core/compliance_core/graph/{base,memory,neo4j_store}.py` | 新增 `delete_node`，用于快照恢复 |
| 样例 v2 文档 | `samples/工程采购管理办法-样例-v2.{pdf,docx}`、`samples/build_samples.py` | 已生成并解析 |
| 前端版本变更页 | `apps/web/src/views/ChangesView.vue`、`src/api.ts`、`src/router.ts` | 构建通过；浏览器实测通过 |
| 文档 | `README.md`、`docs/api/rest.md`、`docs/architecture/overview.md`、本文件 | 已更新 |

## 2. 接口清单

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/documents/{id}/versions/compare` | 版本比对：五类差异 + 待人工确认队列 |
| GET | `/v1/documents/{id}/impact-preview` | 影响预览：条款/实体/关系/规则/Finding/索引 |
| POST | `/v1/documents/{id}/change-sets` | 创建变更集（差异 + 影响 + 快照，draft） |
| GET | `/v1/change-sets` | 变更集列表 |
| GET | `/v1/change-sets/{id}` | 变更集详情 |
| POST | `/v1/change-sets/{id}/apply` | 应用（失败整体回滚；幂等） |
| POST | `/v1/change-sets/{id}/rollback` | 回退（按快照恢复；幂等） |
| GET | `/v1/change-sets/{id}/snapshots` | 快照列表 |
| GET | `/v1/clause-diffs` | 差异 / 人工确认队列 |
| POST | `/v1/clause-diffs/{id}/review` | 人工确认或驳回锚定 |

## 3. 测试执行

```text
$ .venv/bin/python -m pytest -q
123 passed, 6 skipped, 2 warnings in 21.41s
```

跳过明细：`tests/integration/test_neo4j_graph.py` 的 6 个用例，统一原因：

```text
未检测到 NEO4J_TEST_URI：本次执行环境无 Docker、无 Java，无法启动 Neo4j 5 实例；
该用例需要真实图库，故跳过（不代表图库读写已验证）
```

本阶段新增 9 个用例：

| 文件 | 数量 | 覆盖点 |
|---|---|---|
| `tests/unit/test_clause_diff.py` | 7 | 未变化不输出、同号修改、新增/废止、拆分、合并、跨编号相似度锚定、summary/similarity |
| `tests/integration/test_changes_api.py` | 2 | 全链路：比对五类差异、影响遍历、变更集创建/快照、待确认拦截、人工确认、应用幂等、条款效力与图属性、快照列表、回退幂等、历史 Finding 冻结、跨租户隔离；失败注入整体回滚并可重试 |

## 4. 迁移验证

```text
$ DATABASE_URL=sqlite:////tmp/stage4.db .venv/bin/alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade 0003_rules_findings -> 0004_changes_snapshots

$ sqlite3 /tmp/stage4.db ".tables"
... change_set_items  change_sets  clause_diffs  clause_validities
    graph_snapshots  index_outbox ...

$ DATABASE_URL=postgresql+psycopg://... .venv/bin/alembic upgrade head --sql | grep -c "CREATE TABLE"
22
```

新增 6 张表与 3 个 CHECK 约束（`ck_clause_diffs_type`、`ck_clause_diffs_review`、`ck_change_sets_status`、
`ck_clause_validities_status`、`ck_index_outbox_status`）。**未在真实 PostgreSQL 实例上执行 0004 迁移**。

## 5. 端到端实跑证据

服务：`DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory`（对象存储 local）。
演示文档：`工程采购管理办法（样例）` v1 → v2；项目：`某风电场工程审计（第四阶段演示）`。

| 步骤 | 请求/动作 | 实际结果 |
|---|---|---|
| 上传 v1/v2 | `POST /v1/projects/{id}/documents`，v2 携带同一 `documentId` | 均 202；解析后 `versionCount=2`，两版本 `SUCCEEDED` |
| 创建 6 条规则 + 导入 9 条事实 + 筛查 | 规则版本 + facts + screenings + worker | `evaluatedRules=6`、`findings=6`、`traces=6` |
| 版本比对 | `GET .../versions/compare` | `added=1, modified=1, repealed=1, split=1, merged=1, needsReview=2` |
| 差异细节 | 同上 | 第五条 修改（0.8519）；第七条 拆分；第八条 废止；第十一条 合并（0.6364）；第十四条 新增 |
| 影响分析 | `GET .../impact-preview` | 条款 10、实体 32、三元组 64、规则 2、历史 Finding 2（protected）、索引重建 5/删除 5 |
| 创建变更集 | `POST .../change-sets` | 201，status=draft；快照 119 节点 / 119 关系 / 10 条条款状态，digest 64 位 |
| 未确认直接应用 | `POST .../apply` | 409 `NEEDS_REVIEW`，返回 2 条待确认差异 |
| 人工确认 | `POST /v1/clause-diffs/{id}/review` | 第七条 SPLIT、第十一条 MERGED → confirmed；重复确认 409 |
| 应用 | `POST .../apply` | `clausesActivated=5`、`clausesRepealed=5`、`graphNodesUpdated=10`、`indexPlaceholders=10` |
| 幂等 | 再次 `POST .../apply` | 200，`alreadyApplied=true` |
| 快照列表 | `GET .../snapshots` | 1 条，status=captured，nodeCount=119 |
| 回退 | `POST .../rollback` | `indexesReverted=10`、`validityRowsRemoved=10`、`findingsChanged=0` |
| 回退幂等 | 再次 `POST .../rollback` | 200，`alreadyRolledBack=true` |
| 历史冻结 | 应用/回退前后查 `BID-2026-001` | 规则版本 1.0.0、checksum `9678ba6832ed…` 不变，状态仍 OPEN |
| 失败回滚 | 测试中把索引写入替换为抛异常 | 500 `CHANGE_SET_APPLY_FAILED`；变更集仍 draft；效力/索引为空；图节点 `validity_status` 已恢复；修复后可重新应用 |
| 跨租户 | 乙租户查甲的比对/变更集/差异 | 比对 404；列表 `[]`；详情/应用 404；差异列表 `[]` |
| 前端 | 浏览器 `/changes` | 通过：差异标签与红绿高亮、影响清单、人工确认、应用/回退、快照/索引表均可见 |

## 6. 未验证 / 明确不承诺

1. **Neo4j 真实实例未验证**：`delete_node` 与快照恢复只在 memory 桩上实跑；Neo4j Cypher 已实现但未连接。
2. **PostgreSQL 未在真实实例上执行 0004**：只有离线 DDL 与 SQLite 等价执行。
3. **OpenSearch 未接入**：索引只写 `index_outbox` 占位，无真实索引消费与校验。
4. **拆分/合并为启发式**：阈值（0.45/0.70/0.985）基于样例调优，复杂改写仍需人工确认。
5. **变更集应用同步执行**：未走 202 任务队列，大文档批量应用时可能阻塞请求。
6. **未实现复核、报告、模型筛查**（Task 5/6）。
