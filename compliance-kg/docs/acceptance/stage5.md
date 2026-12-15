# 第五阶段验收记录：本体、抽取、融合与质量闸门

- 日期：2026-12-15
- 范围：设计文档 Task 3 Step 1 / Step 3 / Step 4 / Step 6，接在「解析 → 条款 → 规则抽取」之后、写实体/三元组与图谱之前。
- 环境：本机无 Docker / Java / PostgreSQL / Neo4j；正本用 SQLite，图用 `memory` 桩（JSON 文件持久化）。
- 约束：不改动仓库根目录内容；不接大模型；结论均来自本次实际运行。

## 1. 交付内容

| 模块 | 文件 |
|---|---|
| 本体模型 | `packages/core/compliance_core/models/quality.py` |
| 本体/批次/报告/融合仓储 | `packages/core/compliance_core/repositories/quality.py` |
| 迁移 | `infra/migrations/versions/0005_quality_fusion.py`（11 张表） |
| 本体加载与兼容 | `packages/quality/compliance_quality/ontology.py` |
| 名称规范化 / 相似度 | `packages/quality/compliance_quality/normalize.py` |
| 三类校验 | `packages/quality/compliance_quality/validation.py` |
| 融合与去重/冲突 | `packages/quality/compliance_quality/fusion.py` |
| 批次编排 | `packages/quality/compliance_quality/batch.py` |
| 落库/裁决/投影 | `packages/quality/compliance_quality/store.py` |
| 流水线接入 | `packages/ingestion/compliance_ingestion/pipeline.py`、`apps/worker/worker/handlers.py` |
| API | `apps/api/app/api/quality.py`、`apps/api/app/schemas.py` |
| 前端 | `apps/web/src/views/QualityView.vue`、`FusionView.vue`、`api.ts`、`router.ts`、`App.vue` |
| 样例 | `samples/quality/candidates.bad.json`、`candidates.good.json` |
| 领域包 | `domain-packs/audit/ontology/ontology.yaml`（0.2.0）+ `manifest.lock.json` 重算 |
| 测试 | `tests/unit/test_quality_ontology.py`、`tests/unit/test_quality_gate.py`、`tests/integration/test_quality_api.py` |

## 2. 已验证项（实际运行）

命令：`.venv/bin/python -m pytest -q` → **141 passed, 6 skipped**。

| 验收点 | 方式 | 结果 |
|---|---|---|
| 本体加载 | `load_pack_ontology("audit")` | 项目实体 + 文档提及实体、属性、关系基数、checksum 均解析 |
| 新增可选字段兼容 | 单测 + API 发布 0.2.1 | `compatible=true`，`201` |
| 删除字段拒绝 | 单测 + API 发布 0.2.2 | `compatible=false`，`409 ONTOLOGY_INCOMPATIBLE`，含 `PROPERTY_REMOVED` |
| 改类型 / 可选改必填 / 删除实体关系 | 单测 | 均判为 breaking |
| 一致性校验 | bad 样例 | `DANGLING_CLAUSE_REF`、`MISSING_RELATION_ENDPOINT`、`WRONG_ENDPOINT_TYPE`、`SELF_LOOP`、`DUPLICATE_ID`、`UNKNOWN_RELATION_TYPE` |
| 完整性校验 | bad 样例 | `MISSING_REQUIRED_PROPERTY`（Bid/Contract） |
| 格式校验 | bad / 单测 | `INVALID_DATE`（2024-02-30、2024-13-40）、`INVALID_AMOUNT`（中文金额、负数）、`INVALID_ENUM`、`INVALID_CODE` |
| 报告定位 | bad 批次详情 | 每条含 errorCode、candidateIndex、entity/triple、field、locator、suggestion；悬空引用定位到「第九十九条」 |
| 整批拒入不写图 | bad 批次 + 测试 | `BLOCKED`；`ProjectEntity` 与 `Document` 图节点均为空；无实体/三元组写入 |
| 修复后重跑 | `POST /v1/build-batches/{id}/rerun` | 同批次 `BLOCKED → PROJECTED`，报告 attempt=[1,2] |
| 已投影批次禁止重跑 | 再次 rerun | `409 BATCH_NOT_RERUNNABLE` |
| 强标识归并 | good 样例 | 同 USCC 的 SUBJ-001/002 与同名规范化的 SUBJ-003 合并；实体 11→9 |
| 名称规范化 | 单测 | 空白、全半角、大小写、标点均归一；相似度 0~1 |
| 三元组去重 | good 样例 | 7→5，`duplicateTriplesRemoved=2` |
| 冲突检测 | good 样例 | 同 Bid 同 BIDS_FOR 不同 Tender：保留 2 条、`conflict=true`、生成 1 条 `TRIPLE_CONFLICT` 候选 |
| 低置信人工裁决 | approve/reject | 低置信实体候选 `PENDING`；批准写别名+合并记录，驳回写裁决记录；重复裁决 409 |
| 解析流水线接入 | 上传样例 PDF → Worker | 批次 `PROJECTED`；20 条款、59 实体、39 三元组；报告 `PASSED` |
| 流水线闸门阻断 | 测试注入悬空实体 | 版本 `BLOCKED`、任务 `FAILED`（`QUALITY_GATE_BLOCKED`）、条款保留、图节点为空 |
| 跨租户隔离 | 双租户 | 批次/报告/候选/裁决均 404 或空列表 |
| 前端构建 | `npm run build` | `vue-tsc --noEmit` + vite 通过 |
| 前端页面 | 浏览器 `/quality`、`/fusion` | 报告分组与定位、批次重跑、候选对比、批准/驳回、合并记录可见 |

## 3. 实际运行数据（本次）

问题样例（bad）：

```text
precheck: BLOCKED, errors=14, warnings=1
codes: CARDINALITY_VIOLATION, DANGLING_CLAUSE_REF, DUPLICATE_ID, INVALID_AMOUNT,
       INVALID_DATE, INVALID_ENUM, MISSING_RELATION_ENDPOINT, MISSING_REQUIRED_PROPERTY,
       SELF_LOOP, UNKNOWN_RELATION_TYPE, WRONG_ENDPOINT_TYPE
批次: BLOCKED, fusedEntityCount=0, 图节点为空
```

通过样例（good）：

```text
批次: PROJECTED
实体 11 → 9（mergeGroups=1, mergedEntities=2, aliasCount=2）
三元组 7 → 5（duplicateTriplesRemoved=2）
冲突: conflictCandidates=1, conflictTriples=2
待裁决: 3（SUBJ-001↔SUBJ-004 相似度 0.9091；另两条为编号相似的不同投标/招标）
图: 9 节点 / 5 条关系
```

人工裁决：

```text
批准 ENTITY_MERGE → mergeRecordCreated=1，别名 source=MANUAL
驳回 TRIPLE_CONFLICT → 裁决记录 REJECTED
查询合并：2 条合并记录、3 条别名
```

解析流水线（样例 PDF）：

```text
上传 → 202 + jobId → Worker ingestion.pipeline
版本 SUCCEEDED；条款 20
批次 ingestion.pipeline：PROJECTED，实体 59→59，三元组 39→39，报告 PASSED
```

## 4. 未验证 / 明确边界

1. **PostgreSQL 16 未在真实实例运行迁移**：本环境无 Docker；用 PG 方言离线 DDL + SQLite 实际执行作为替代证据。
2. **Neo4j 5 未连通**：`tests/integration/test_neo4j_graph.py` 6 个用例因缺少 `NEO4J_TEST_URI` 跳过；
   批次投影只在 `memory` 桩验证，不能作为图库读写证据。
3. **未接入模型抽取与向量候选**：`EmbeddingProvider` 仅接口；相似度是确定性字符串相似度。
4. **融合不跨批次**：人工裁决更新别名/合并记录，不回改已投影的图节点；重新构建批次后生效。
5. **EXPRESSION 约束只登记**：跨实体表达式（支付不超过合同）仍由规则引擎执行。
6. **未做问题级忽略**：同一批次重跑新增报告，不覆盖历史报告。

## 5. 复现命令

```bash
cd compliance-kg
make install                 # 或 .venv/bin/pip install -e ".[dev]"
make lock-pack

# 测试（无 Docker 时 Neo4j 用例自动跳过并打印原因）
.venv/bin/python -m pytest -q

# 本地 SQLite + memory 图桩
mkdir -p var
DATABASE_URL=sqlite:///./var/dev.db .venv/bin/alembic upgrade head
DATABASE_URL=sqlite:///./var/dev.db GRAPH_BACKEND=memory make api

# 另开终端
API=http://127.0.0.1:8000
TA=$(curl -s -X POST $API/v1/tenants -H 'Content-Type: application/json' \
      -d '{"name":"验收租户","slug":"stage5-acceptance"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
PA=$(curl -s -X POST $API/v1/projects -H 'Content-Type: application/json' -H "X-Tenant-Id: $TA" \
      -d '{"name":"第五阶段验收","code":"PRJ-S5-ACC"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# 预检 + 提交问题样例（应 BLOCKED）
curl -s $API/v1/quality/samples/bad -H "X-Tenant-Id: $TA" > var/bad.json
curl -s -X POST $API/v1/projects/$PA/quality/precheck -H "X-Tenant-Id: $TA" \
     -H 'Content-Type: application/json' -d @var/bad.json
curl -s -X POST $API/v1/projects/$PA/build-batches -H "X-Tenant-Id: $TA" \
     -H 'Content-Type: application/json' -d @var/bad.json

# 提交通过样例（应 PROJECTED）
curl -s $API/v1/quality/samples/good -H "X-Tenant-Id: $TA" > var/good.json
curl -s -X POST $API/v1/projects/$PA/build-batches -H "X-Tenant-Id: $TA" \
     -H 'Content-Type: application/json' -d @var/good.json

# 融合候选与裁决
curl -s "$API/v1/projects/$PA/fusion/candidates?status=PENDING" -H "X-Tenant-Id: $TA"
curl -s -X POST $API/v1/fusion-candidates/<candidateId>/approve -H "X-Tenant-Id: $TA" \
     -H 'Content-Type: application/json' -d '{"reason":"验收"}'
curl -s "$API/v1/projects/$PA/fusion/merges" -H "X-Tenant-Id: $TA"
```
