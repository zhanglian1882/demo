# 规则 DSL 与规则引擎（第三阶段）

本文件对应设计文档 Task 4 的 Step 1–4：DSL Schema、白名单算子、版本/生效窗口/优先级/冲突检测、
推理链结构化与回放数据。条款比对、影响分析、变更集、快照与整体回退属于 Step 5，未在本阶段实现。

## 1. 代码位置

| 能力 | 位置 |
|---|---|
| DSL 模型、解析、校验和、模板渲染 | `packages/rules/compliance_rules/dsl.py` |
| JSON Schema | `packages/rules/compliance_rules/rule.schema.json` |
| 字段白名单加载 | `packages/rules/compliance_rules/fields.py` + `domain-packs/audit/ontology/ontology.yaml#ruleFields` |
| 五个算子 | `packages/rules/compliance_rules/operators.py` |
| Schema/静态检查/试跑/冲突预检 | `packages/rules/compliance_rules/validation.py` |
| 规则引擎（Finding + InferenceTrace） | `packages/rules/compliance_rules/engine.py` |
| 正本模型与迁移 | `packages/core/compliance_core/models/rule.py`、`infra/migrations/versions/0003_rules_findings.py` |
| 仓储 | `packages/core/compliance_core/repositories/rules.py` |
| API | `apps/api/app/api/{rules,facts,findings}.py` |
| Worker | `apps/worker/worker/handlers.py#handle_rule_screening` |
| 页面 | `apps/web/src/views/{RulesView,FindingsView}.vue` |
| 领域包规则 | `domain-packs/audit/rule-templates/*.yaml`（6 条） |
| 样例事实 | `samples/project-facts.sample.json`（9 个对象） |

## 2. DSL 完整示例

```yaml
ruleId: AUDIT-BID-BOND-001
version: 1.0.0
name: 投标保证金超限
domainPack: audit
applicableCondition:
  objectType: Bid
  projectTypes: [工程, 服务, 货物]
  stages: [投标]
  predicates:
    - field: bid.bondAmount
      op: exists
judgementLogic:
  operator: numeric_compare
  parameters:
    left: bid.bondAmount
    right: bid.controlPrice
    multiplier: 0.02
    comparison: lte
    tolerance: 0.0
    onMissing: finding
conclusion:
  findingType: 投标保证金超限
  riskLevel: medium
  descriptionTemplate: 投标保证金 {bid.bondAmount} 元，超过控制价 {bid.controlPrice} 元按 2% 计算的上限
legalBasis:
  clauseRefs:
    - 招标投标法实施条例#第二十六条
    - 工程采购管理办法#第五条
priority: 100
effectiveFrom: 2026-01-01T00:00:00+08:00
effectiveTo: null
status: active
```

约束：

- `version` 必须是 `x.y.z`；同 `ruleId+version` 不能重复，内容修改必须新建版本。
- `status`：`draft` 不执行、`active` 执行、`disabled` 人工禁用。
- `effectiveFrom` / `effectiveTo` 判断筛查时点（默认当前 UTC）；`effectiveTo=null` 表示长期。
- `priority` 0–1000，数值越大优先级越高；同对象同疑点类型命中多条时数值大者采纳。
- `legalBasis.clauseRefs` 推荐 `文档标题#条款编号`；能定位时返回 clauseId、页码、bbox，
  不能定位时如实标记 `resolved=false` 并给出原因。

## 3. 适用范围（applicableCondition）

规则执行前依次判断：

1. `objectType` 必须等于事实对象的 `objectType`；
2. `stages` 为空表示不限环节，否则事实 `stage` 必须在列表内；
3. `projectTypes` 为空表示不限项目类型，否则事实 `projectType` 必须在列表内；
4. `predicates` 全部成立（支持 `exists/not_exists/eq/ne/in/gte/lte/gt/lt`，字段必须来自白名单）。

条件不匹配不会产生 Finding，也不会写 trace（避免噪声）；筛选统计体现在任务结果的
`evaluatedObjectRulePairs`。

## 4. 算子

### 4.1 numeric_compare

参数：`left`（字段）、`right`（字段或字面量）、`multiplier`（默认 1）、`comparison`
（`lt/lte/gt/gte/eq/ne`，默认 `lte`）、`tolerance`（默认 0）、`onMissing`（`finding/skip`）。

语义：`left <comparison> right × multiplier` 成立为合规，不成立为命中。
数值支持千分位、百分号、万元/亿元。

### 4.2 time_compare

参数：`left`、`right`、`comparison`、`toleranceDays`、`onMissing`。

语义：按天比较；`lte + toleranceDays=30` 表示“left ≤ right + 30 天”。
日期支持 ISO 与 `YYYY年M月D日`，统一转为 UTC。

### 4.3 consistency

参数：`left`、`right`、`tolerance`、`toleranceRate`、`onMissing`。

允许误差 `allowed = max(|tolerance|, |right| × |toleranceRate|)`；`|left-right| > allowed` 命中。

### 4.4 existence

参数：`field`、`required`（默认 true）、`expected`（可选）、`onMissing`。

`required=true` 且字段缺失 → 命中；`expected` 存在且实际值不等 → 命中。

### 4.5 path

参数：`relation`、`toType`、`toKey`（可选字段）、`maxHops`（1–3）、`onMissing`。

从事实对象节点 `(objectType, objectKey)` 出发，在**当前租户**的图中 BFS 查找指定关系；
找到目标节点（`toType`/`toKey` 匹配）为合规，否则按 `onMissing` 处理。
图存储不可用时步骤标记 `ERROR` 并按缺失证据处理，不静默通过。

## 5. 校验与冲突预检

`POST /v1/rules/{ruleId}/validate`：

```json
{
  "rule": { "...": "完整 DSL，可选" },
  "versionId": "已落库版本 id，可选",
  "sampleFacts": [{ "objectType": "Bid", "objectKey": "BID-X", "attributes": {} }]
}
```

返回：

```json
{
  "valid": true,
  "errors": [{"code": "PARAM_NOT_ALLOWED", "message": "...", "path": "judgementLogic/parameters/script"}],
  "warnings": [{"code": "UNKNOWN_TEMPLATE_FIELD", "message": "...", "path": "conclusion/descriptionTemplate"}],
  "conflicts": [{
    "existingRuleId": "AUDIT-BID-BOND-001",
    "existingVersion": "1.0.0",
    "existingPriority": 100,
    "candidatePriority": 200,
    "message": "对象类型、疑点类型相同且适用条件重叠：同时命中时将按 priority 裁决",
    "overlap": {"objectType": "Bid", "findingType": "投标保证金超限", "stages": "不限", "projectTypes": "不限"}
  }],
  "dryRun": {"objectCount": 9, "applicableCount": 3, "hitCount": 2, "results": []},
  "normalized": {"...": "规范化后的 DSL"}
}
```

- Schema：`rule.schema.json`（Draft 2020-12，`additionalProperties=false`）。
- 算子/参数白名单：见 `OPERATOR_PARAM_KEYS`。
- 字段白名单：`ruleFields`，未列出字段直接报 `INVALID_FIELD`。
- 冲突预检只提示、不阻断；是否共存由优先级决定，裁决结果全部留痕。

## 6. 执行与留痕

规则引擎输入：

- 规则版本：默认每个 `ruleId` 取最新版本；指定 `ruleVersionIds` 时按指定版本执行；
- 项目事实：`project_facts`（PostgreSQL 正本）；
- 筛查时点：任务 payload 的 `asOf`，默认当前 UTC。

执行前过滤：非 `active`、未到生效时间、已过期、条件不匹配 → 跳过并记录原因
（`RULE_DRAFT`、`RULE_DISABLED`、`RULE_NOT_YET_EFFECTIVE`、`RULE_EXPIRED`）。

命中后：

1. 按 `(objectType, objectKey, findingType)` 分组；
2. 组内按 `priority` 降序、`ruleId` 升序、版本号升序稳定排序；
3. 第一条生成 Finding，冻结 `ruleVersionId`、`ruleSnapshot`、`ruleChecksum`、条款坐标；
4. 每条命中都写 InferenceTrace：第一条 `SELECTED`，其余 `SUPPRESSED` 且
   `suppressedByTraceId` 指向采纳链，最后一步为 `priority_arbitration`。

任务结果的 `summary` 包含 `evaluatedRules`、`evaluatedObjectRulePairs`、`hits`、`findings`、
`suppressed`、`traces`；`skippedRules` 列出被跳过规则及原因；`arbitration` 列出裁决明细。

## 7. 已知边界

- 未实现条款比对/影响分析/变更集/快照/整体回退（Task 4 Step 5）。
- 未实现多规则集快照或按资料版本锁定规则集；目前按筛查时点选最新 active 版本。
- 规则执行与 Finding 写入在同一数据库事务；重复筛查会新增 Finding，历史 Finding 不覆盖。
- 前端编辑器只解析 JSON；YAML 通过 API/CLI 提交（服务端支持两种格式）。
