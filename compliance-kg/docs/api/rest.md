# 接口清单（第一至第三阶段）

- Base URL：`http://127.0.0.1:8000`
- OpenAPI：`/docs`（Swagger UI）、`/openapi.json`
- 字段命名：对外 camelCase
- 错误体：`{"error": {"code": "...", "message": "...", "details": [...]}}`
- 业务接口必须带 `X-Tenant-Id`；可选 `X-Actor-Id` 用于审计留痕

## 1. 健康检查

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/healthz` | 存活探针，仅进程存活 |
| GET | `/readyz` | 就绪探针：真实探测 PostgreSQL 与图存储，任一不可用返回 503 |

`/readyz` 返回示例（图库不可用时）：

```json
{
  "status": "degraded",
  "checks": {
    "database": {"available": true, "detail": "ok"},
    "graph": {"backend": "neo4j", "available": false, "detail": "bolt://127.0.0.1:7687 不可用：ServiceUnavailable: ..."}
  }
}
```

## 2. 租户

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/tenants` | 创建租户，201 |
| GET | `/v1/tenants` | 租户列表（平台级，不需要租户头） |
| GET | `/v1/tenants/{tenantId}` | 租户详情 |

```http
POST /v1/tenants
Content-Type: application/json

{"name": "甲公司审计部", "slug": "tenant-a"}
```

```json
{"id":"ab075df3-...","slug":"tenant-a","name":"甲公司审计部","status":"ACTIVE","createdAt":"2026-12-15T07:26:52.318278"}
```

错误：`409 TENANT_SLUG_EXISTS`。

## 3. 项目（租户隔离）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/projects` | 创建项目，201 |
| GET | `/v1/projects?limit&offset` | **按租户**查询项目列表 |
| GET | `/v1/projects/{projectId}` | 项目详情；跨租户返回 404 |

```http
POST /v1/projects
X-Tenant-Id: <tenantId>
Content-Type: application/json

{"name":"某风电场工程审计","code":"PRJ-A-001","description":"可选","domainPackId":"audit"}
```

错误：`409 PROJECT_CODE_EXISTS`（同租户内编号重复）、`404 PROJECT_NOT_FOUND`（含跨租户）。

## 4. 任务（长任务 202 语义）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/projects/{projectId}/jobs` | 创建任务，**202 Accepted**，返回任务 ID |
| GET | `/v1/jobs?projectId&status&limit&offset` | 按租户查询任务列表 |
| GET | `/v1/jobs/{jobId}` | 任务详情；跨租户 404 |
| POST | `/v1/jobs/{jobId}/cancel` | 取消任务；终态任务返回 409 |

```http
POST /v1/projects/{projectId}/jobs
X-Tenant-Id: <tenantId>
X-Actor-Id: user-auditor-1
Content-Type: application/json

{"jobType":"system.noop","payload":{"note":"冒烟"}}
```

```json
{"jobId":"cc66c127-...","status":"QUEUED","jobType":"system.noop",
 "projectId":"e98e2abe-...","links":{"self":"/v1/jobs/cc66c127-..."}}
```

`jobType` 必须匹配 `^[a-z][a-z0-9]*(\.[a-z][a-z0-9-]*)+$`（`<domain>.<action>`）。
已注册处理器：`system.noop`、`graph.smoke`；未注册类型会被 Worker 置为 `FAILED` 并写明原因。

任务状态：`QUEUED | RUNNING | SUCCEEDED | FAILED | CANCELLED`。

错误：`422 VALIDATION_ERROR`（jobType 不合法）、`409 JOB_NOT_CANCELLABLE`、`404 JOB_NOT_FOUND`。

## 5. 图存储冒烟

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/graph/health` | 图库连通性，返回真实后端类型与失败原因（HTTP 200） |
| POST | `/v1/graph/nodes` | 写入/更新示例节点（MERGE，幂等），201 |
| GET | `/v1/graph/nodes?label&limit` | **按租户**读取节点 |

```http
POST /v1/graph/nodes
X-Tenant-Id: <tenantId>
Content-Type: application/json

{"label":"AuditClause","key":"clause-001","properties":{"title":"投标保证金不得超过控制价的2%","stage":"投标"}}
```

错误：`400 INVALID_GRAPH_INPUT`（标签非法 / 属性嵌套对象）、`503 GRAPH_UNAVAILABLE`（图库连不上，message 内含真实异常）。

## 6. 领域包

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/domain-packs` | 已加载领域包列表（含 digest、是否锁定、引用文件摘要） |
| GET | `/v1/domain-packs/{packId}` | 领域包详情（含完整 manifest） |
| POST | `/v1/domain-packs/{packId}/validate` | 重新校验（Schema + 引用 + 锁），失败 422 |

```json
{"valid":true,"packId":"audit","version":"0.1.0",
 "digest":"f5104722...","locked":true,"fileCount":7}
```

错误：`500 DOMAIN_PACK_INVALID`（锁缺失/内容被改动）、`422 DOMAIN_PACK_INVALID`（校验失败）、`404 DOMAIN_PACK_NOT_FOUND`。

## 7. 通用错误码

| HTTP | code | 场景 |
|---|---|---|
| 400 | `TENANT_CONTEXT_REQUIRED` | 缺少 `X-Tenant-Id` |
| 400 | `INVALID_GRAPH_INPUT` | 图标签/属性非法 |
| 403 | `TENANT_INACTIVE` | 租户被停用 |
| 404 | `TENANT_NOT_FOUND` / `PROJECT_NOT_FOUND` / `JOB_NOT_FOUND` / `DOMAIN_PACK_NOT_FOUND` | 不存在或跨租户 |
| 409 | `TENANT_SLUG_EXISTS` / `PROJECT_CODE_EXISTS` / `JOB_NOT_CANCELLABLE` | 冲突 |
| 422 | `VALIDATION_ERROR` | 请求体校验失败 |
| 503 | `GRAPH_UNAVAILABLE` | 图库不可用 |

## 8. 文档与条款（第二阶段）

### 8.1 上传文档

```http
POST /v1/projects/{projectId}/documents
X-Tenant-Id: <tenantId>
Content-Type: multipart/form-data

file=@sample.pdf
docType=REGULATION        # LAW/REGULATION/POLICY/CONTRACT/SPEC/OTHER
title=可选标题
documentId=<已有文档 ID>   # 可选：作为新版本追加
```

- 新文件：`202`，返回 `documentId/versionId/versionNo/jobId/parseStatus=QUEUED`
- 同租户内相同 SHA-256：`200`，`duplicate=true`、`jobId=null`，`links.note` 说明复用原因
- 错误：`415 UNSUPPORTED_FILE_TYPE`、`413 FILE_TOO_LARGE`、`422 EMPTY_FILE`/`INVALID_DOC_TYPE`、
  `404 PROJECT_NOT_FOUND`/`DOCUMENT_NOT_FOUND`、`409 DOCUMENT_PROJECT_MISMATCH`

```json
{"documentId":"0a43...","versionId":"581f...","versionNo":1,"jobId":"c1f0...",
 "parseStatus":"QUEUED","duplicate":false,
 "links":{"document":"/v1/documents/0a43...","clauses":"/v1/documents/0a43.../clauses?versionId=581f..."}}
```

### 8.2 文档查询

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/documents?projectId=&limit=&offset=` | 文档列表，含 `currentVersion`（解析状态、页数、条款数） |
| GET | `/v1/documents/{documentId}` | 文档详情 + 全部 `versions`（版本链） |
| GET | `/v1/documents/{documentId}/clauses?versionId=` | 条款树（`children` 嵌套）；未解析成功返回 `409 DOCUMENT_NOT_PARSED` |
| GET | `/v1/clauses/{clauseId}` | 条款详情：`content`、`page`、`bbox`、`entities`、`candidateTriples`、`fusedTriples` |
| POST | `/v1/documents/{documentId}/versions/{versionId}/retry` | 重新入队解析（202）；解析中返回 `409 VERSION_BUSY` |

条款树节点示例：

```json
{"id":"...","clauseNo":"第一条","clauseType":"ARTICLE","level":2,"path":"0/0",
 "page":1,"bbox":[56.0,236.0,520.0,254.0],"content":"第一条 为规范……","children":[]}
```

### 8.3 子图

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/graph/documents/{documentId}/subgraph?depth=4` | 按文档取子图（默认深度 4） |
| GET | `/v1/graph/clauses/{clauseId}/subgraph?depth=2` | 按条款取子图 |

```json
{"nodes":[{"label":"Document","key":"0a43...:v2","properties":{"title":"...","version_no":2}},
          {"label":"Clause","key":"...","properties":{"clause_no":"第一条"}}],
 "edges":[{"type":"CONTAINS","sourceLabel":"Document","sourceKey":"0a43...:v2",
           "targetLabel":"Clause","targetKey":"..."}],
 "truncated":false,"backend":"memory","root":{"label":"Document","key":"0a43...:v2"}}
```

深度语义：`Document → 章 → 节 → 条 → 项 → 实体`；`SUPERSEDES` 只展示旧版本节点、不展开其条款。
单次最多 300 节点，超出时 `truncated=true`。
错误：`404 DOCUMENT_NOT_FOUND` / `409 DOCUMENT_NOT_PARSED` / `404 GRAPH_PROJECTION_MISSING` / `503 GRAPH_UNAVAILABLE`。

## 9. 规则（第三阶段）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/rules/versions` | 创建规则版本：请求体即完整 DSL（JSON），201；重复 `409 RULE_VERSION_EXISTS`；校验失败 `422 RULE_INVALID` + `details` |
| POST | `/v1/rules/{ruleId}/validate` | 校验、样例试跑与冲突预检（不落库） |
| GET | `/v1/rules?domainPack&status` | 规则列表（最新版本、优先级、疑点类型、版本数、状态） |
| GET | `/v1/rules/{ruleId}` | 规则详情与全部版本；跨租户 404 |
| POST | `/v1/rules/{ruleId}/versions/{version}/status` | 启用/禁用：`{"status":"active"\|"disabled"}`，只改状态不改内容 |

创建版本请求体示例见 `docs/rules.md`。校验响应：

```json
{
  "valid": true,
  "ruleId": "AUDIT-BID-BOND-001",
  "version": "1.0.0",
  "errors": [],
  "warnings": [],
  "conflicts": [{"existingRuleId": "AUDIT-BID-BOND-CTRL-007", "existingVersion": "1.0.0",
                 "existingPriority": 200, "candidatePriority": 100, "message": "...", "overlap": {}}],
  "dryRun": {"objectCount": 9, "applicableCount": 3, "hitCount": 1,
             "source": "samples/project-facts.sample.json（内置样例）", "results": []},
  "normalized": {"ruleId": "AUDIT-BID-BOND-001", "version": "1.0.0"}
}
```

## 10. 项目事实

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/projects/{projectId}/facts` | 导入事实：`{"facts":[...], "replace": false}`，按 `objectType+objectKey` upsert |
| POST | `/v1/projects/{projectId}/facts/sample` | 导入内置样例事实（9 条，整体替换），便于一键演示 |
| GET | `/v1/projects/{projectId}/facts` | 查询项目事实 |
| DELETE | `/v1/projects/{projectId}/facts` | 清空项目事实 |

事实对象：

```json
{
  "objectType": "Bid",
  "objectKey": "BID-2026-001",
  "stage": "投标",
  "projectType": "工程",
  "attributes": {
    "bid": {"bondAmount": 500000, "controlPrice": 20000000, "validityDays": 90, "openDate": "2026-01-20"},
    "bidder": {"name": "华越建设集团有限公司", "qualificationExpiry": "2026-06-30", "qualificationNo": "D123456789"}
  },
  "evidence": [{"documentTitle": "工程采购管理办法", "clauseNo": "第五条"}],
  "source": "samples/project-facts.sample.json"
}
```

## 11. 筛查、疑点与推理链

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/projects/{projectId}/screenings` | 发起规则筛查：`{"ruleIds":[], "ruleVersionIds":[], "asOf": "..."}`，**202 + jobId** |
| GET | `/v1/findings?projectId&jobId&objectType&objectKey&riskLevel&status` | 疑点列表 |
| GET | `/v1/findings/{findingId}` | 疑点详情：冻结规则快照、条款依据、全部竞争推理链 |
| GET | `/v1/findings/{findingId}/trace` | 推理链：SELECTED/SUPPRESSED、事实快照、判断步骤、条款坐标 |

任务结果（`GET /v1/jobs/{jobId}` 的 `result`）示例：

```json
{
  "projectId": "...", "asOf": "2026-12-15T08:05:00+00:00", "engine": "rule-engine:v1",
  "graphBackend": "memory", "factObjects": 9,
  "ruleVersions": [{"ruleId": "AUDIT-BID-BOND-001", "version": "1.0.0", "priority": 100, "checksum": "..."}],
  "skippedRules": [{"ruleId": "AUDIT-BID-VALIDITY-EXPIRED", "version": "1.0.0", "reason": "RULE_EXPIRED", "detail": "..."}],
  "summary": {"evaluatedRules": 6, "evaluatedObjectRulePairs": 14, "hits": 6,
              "findings": 6, "suppressed": 0, "traces": 6},
  "arbitration": [{"objectType": "Bid", "objectKey": "BID-2026-001", "findingType": "投标保证金超限",
                   "selected": {"ruleId": "AUDIT-BID-BOND-CTRL-007", "version": "1.0.0", "priority": 200, "findingId": "..."},
                   "suppressed": [{"ruleId": "AUDIT-BID-BOND-001", "version": "1.1.0", "priority": 100}]}],
  "warnings": []
}
```

推理链关键字段：`decision`（SELECTED/SUPPRESSED）、`suppressedByTraceId`、`steps[]`
（`index/action/detail/result`）、`factSnapshot`、`legalBasis[]`（`ref/resolved/page/bbox/clauseId`）。

## 12. 条款比对、影响分析、变更集与回退（第四阶段）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/documents/{documentId}/versions/compare?fromVersionId&toVersionId` | 版本比对：新增/修改/废止/拆分/合并 + 待人工确认队列 |
| GET | `/v1/documents/{documentId}/impact-preview?fromVersionId&toVersionId` | 影响预览：条款/实体/三元组/规则/历史 Finding/索引 |
| POST | `/v1/documents/{documentId}/change-sets` | 创建 draft 变更集：`{"fromVersionId","toVersionId","title"}`，同时生成图谱快照 |
| GET | `/v1/change-sets?documentId&projectId&status` | 变更集列表 |
| GET | `/v1/change-sets/{changeSetId}` | 详情：差异、影响项、快照、索引占位 |
| POST | `/v1/change-sets/{changeSetId}/apply` | 应用：`{"force": false}`；存在待确认差异返回 409 `NEEDS_REVIEW`；已应用幂等返回 |
| POST | `/v1/change-sets/{changeSetId}/rollback` | 按快照回退；已回退幂等返回 |
| GET | `/v1/change-sets/{changeSetId}/snapshots` | 快照列表（digest、节点/关系/条款状态数） |
| GET | `/v1/clause-diffs?documentId&changeSetId&needsReview&reviewStatus&changeType` | 差异 / 人工确认队列 |
| POST | `/v1/clause-diffs/{diffId}/review` | 人工锚定：`{"decision":"CONFIRMED"|"REJECTED","note":"..."}` |

比对预览响应示例：

```json
{
  "documentId": "...",
  "fromVersion": {"id": "...", "versionNo": 1, "parseStatus": "SUCCEEDED"},
  "toVersion": {"id": "...", "versionNo": 2, "parseStatus": "SUCCEEDED"},
  "summary": {"added": 1, "modified": 1, "repealed": 1, "split": 1, "merged": 1, "total": 5, "needsReview": 2},
  "diffs": [{
    "id": "...", "clauseNo": "第十一条", "changeType": "MERGED", "similarity": 0.6364,
    "needsReview": true, "reviewStatus": "pending",
    "fromClauseIds": ["..."], "toClauseIds": ["..."],
    "fromTitle": ["第十一条", "第十二条"], "toTitle": ["第十一条"],
    "detail": {"method": "content_cover"}
  }],
  "needsReview": [{"clauseNo": "第七条", "changeType": "SPLIT"}]
}
```

应用响应示例：

```json
{
  "alreadyApplied": false,
  "changeSetId": "...",
  "status": "applied",
  "snapshotId": "...",
  "stats": {"clausesActivated": 5, "clausesRepealed": 5, "graphNodesUpdated": 10, "indexPlaceholders": 10}
}
```

错误码：`NEEDS_REVIEW`（409，附待确认差异）、`CHANGE_SET_ROLLED_BACK`（409，已回退不能再应用）、
`CHANGE_SET_APPLY_FAILED`（500，整体回滚）、`CHANGE_SET_NOT_APPLIED`（409）、
`SNAPSHOT_MISSING`（409）、`DIFF_ALREADY_REVIEWED`（409）。

## 13. 本体、质量闸门与融合（第五阶段）

### 13.1 本体

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/ontologies/from-domain-pack` | 从 `domain-packs/{pack}/ontology/ontology.yaml` 登记本体；`{"domainPack":"audit","status":"published"}` |
| POST | `/v1/ontologies` | 登记/发布本体定义（JSON 与 ontology.yaml 同构）；发布前与上一已发布版本做兼容检查 |
| GET | `/v1/ontologies?domainPack=audit` | 本体版本列表 |
| GET | `/v1/ontologies/{versionId}` | 详情：entityTypes / propertyDefinitions / relationTypes / constraints |

发布响应中的 `compatibility`：

```json
{
  "compatible": false,
  "baseline": "0.2.0",
  "breaking": [{"code": "PROPERTY_REMOVED", "path": "Bid.bondAmount", "message": "字段被删除"}],
  "warnings": [],
  "added": [],
  "removed": []
}
```

不兼容时返回 `409 ONTOLOGY_INCOMPATIBLE`，`error.details` 即上面的兼容性结论。

### 13.2 质量闸门与构建批次

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/quality/samples/{bad|good}` | 读取内置样例候选集（自拟数据） |
| POST | `/v1/projects/{projectId}/quality/precheck` | 质量预检：不落库、不写图，直接返回报告 |
| POST | `/v1/projects/{projectId}/build-batches` | 创建构建批次：校验 + 融合；BLOCKED 不写图，PASSED 投影后 PROJECTED |
| GET | `/v1/projects/{projectId}/build-batches?status&documentId` | 批次列表 |
| GET | `/v1/build-batches/{batchId}` | 批次详情 + 最新报告（含报告历史） |
| GET | `/v1/build-batches/{batchId}/report` | 最新质量报告（逐条问题、定位、修复建议） |
| POST | `/v1/build-batches/{batchId}/rerun` | 修复后重跑（仅 BLOCKED / FAILED），报告 attempt+1 |
| GET | `/v1/projects/{projectId}/fusion/candidates?status&candidateType&batchId` | 融合候选（ENTITY_MERGE / TRIPLE_CONFLICT） |
| POST | `/v1/fusion-candidates/{candidateId}/approve` | 批准合并/确认冲突：`{"reason":"..."}` |
| POST | `/v1/fusion-candidates/{candidateId}/reject` | 驳回：`{"reason":"..."}` |
| GET | `/v1/projects/{projectId}/fusion/merges?entityType&canonicalKey` | 实体合并记录与别名 |

候选集请求体（`CandidateSetIn`）：

```json
{
  "sourceName": "样例-可通过",
  "documentId": "可选，传了会读取该文档版本的条款索引",
  "versionId": "可选",
  "clauses": ["第一条", {"clauseId": "...", "clauseNo": "第二条", "page": 1}],
  "entities": [{
    "id": "E1", "entityType": "Bid", "entityKey": "BID-2024-001",
    "label": "BID-2024-001",
    "properties": {"bidderName": "上海示例建设有限公司", "bidAmount": 1200000},
    "clauseNo": "第三条"
  }],
  "triples": [{
    "id": "T1",
    "subject": {"type": "Bid", "key": "BID-2024-001"},
    "predicate": "BIDS_FOR",
    "object": {"type": "Tender", "key": "TND-2024-001"},
    "clauseNo": "第三条"
  }]
}
```

质量报告结构：

```json
{
  "status": "BLOCKED",
  "errorCount": 14,
  "warningCount": 1,
  "issueCount": 15,
  "summary": {
    "entityCandidates": 6, "tripleCandidates": 7,
    "byCategory": {"CONSISTENCY": 9, "COMPLETENESS": 2, "FORMAT": 4},
    "byCode": {"DANGLING_CLAUSE_REF": 2, "INVALID_DATE": 1}
  },
  "issues": [{
    "category": "FORMAT", "errorCode": "INVALID_DATE", "severity": "ERROR",
    "message": "实体 TND-2024-001 的属性 publishDate 不是合法日期: '2024-02-30'",
    "suggestion": "使用 YYYY-MM-DD 格式，并确认日期真实存在（如 2 月 30 日非法）",
    "candidateIndex": 2, "candidateKind": "ENTITY",
    "entityType": "Tender", "entityKey": "TND-2024-001", "field": "publishDate",
    "locator": {"documentId": null, "versionId": null, "clauseNo": "第四条", "page": null}
  }]
}
```

错误码：

| 类别 | 错误码 |
|---|---|
| 一致性 CONSISTENCY | `DANGLING_CLAUSE_REF`、`MISSING_RELATION_ENDPOINT`、`WRONG_ENDPOINT_TYPE`、`SELF_LOOP`、`DUPLICATE_ID`、`UNKNOWN_ENTITY_TYPE`、`UNKNOWN_RELATION_TYPE`、`CARDINALITY_VIOLATION`（WARNING） |
| 完整性 COMPLETENESS | `MISSING_REQUIRED_PROPERTY`、`MISSING_BUSINESS_KEY`、`MISSING_ENDPOINT` |
| 格式 FORMAT | `INVALID_DATE`、`INVALID_AMOUNT`、`INVALID_DATATYPE`、`INVALID_ENUM`、`INVALID_CODE` |

批次状态：`RECEIVED` → `BLOCKED`（拒入，不写图）或 `PASSED` → `PROJECTED`；写库/投影异常为 `FAILED`。
解析流水线（`ingestion.pipeline`）在质量闸门失败时：版本 `parseStatus=BLOCKED`，
任务 `FAILED`，错误信息以 `QUALITY_GATE_BLOCKED` 开头并带批次/报告 ID。

融合统计（`batch.summary.fusion`）包含 `entityCountBefore/After`、
`tripleCountBefore/After`、`duplicateTriplesRemoved`、`mergeGroups`、`aliasCount`、
`pendingReviewCandidates`、`conflictCandidates`、`conflictTriples`、`similarityMethod`。

## 14. 混合检索、双引擎筛查与引用校验（第六阶段）

### 14.1 检索

`POST /v1/projects/{projectId}/retrieval/search`（同步 200）：

```json
{
  "query": "投标保证金不得超过控制价",
  "mode": "hybrid",
  "topK": 10,
  "filters": {
    "documentIds": [],
    "versionIds": [],
    "clauseTypes": [],
    "validityStatus": "ACTIVE"
  }
}
```

`mode`：`bm25` / `vector` / `relation` / `hybrid`。三路都强制租户与项目过滤；
`validityStatus` 取 `ACTIVE`（默认，排除已废止）、`REPEALED`、`ALL`。

响应包含 `runId`、`hits[]`（`clauseId/documentId/versionNo/clauseNo/content/page/bbox/
paragraphIndex/channels/channelRanks/scores/score/rrfScore/rank/matchedTerms`）与
`diagnostics`（`corpusSize`、`channels`、`embedding.provider=local-hashing-tfidf-v1`、
`embedding.isModel=false`、`embedding.note`、`relation.backend/entityHits/error`、`warnings`）。

`GET /v1/projects/{projectId}/retrieval/runs?limit=20`：检索审计记录（`mode/query/resultCount/
embeddingProvider/isModel/diagnostics`）。

### 14.2 双引擎筛查

`POST /v1/projects/{projectId}/screenings/dual` → `202`：

```json
{"provider": "heuristic", "ruleIds": [], "ruleVersionIds": [], "asOf": "2026-12-15T10:00:00Z"}
```

- `provider=heuristic`：本地启发式（`isModel=false`，不联网）；
- `provider=null`：模拟模型服务不可用，用于验证故障隔离；
- 返回 `jobId`；Worker 执行 `screening.dual`，任务结果包含 `screeningRunId`、`status`、
  `engines`、`stats`、`fusion`、`fusedFindings`、`warnings`。

运行状态：`RUNNING` → `COMPLETED`（双引擎成功）/ `DEGRADED`（单引擎失败）/ `FAILED`（双失败）。
单引擎失败时，另一引擎结论继续返回，融合结论 `incomplete=true`。

`GET /v1/screening-runs?projectId={id}&status=`、`GET /v1/screening-runs/{runId}`：
运行列表/详情，详情含 `engines.rule|model`（`status/error/findingCount/durationMs/provider/isModel/note`）、
`modelFindings`、`fusedFindings`。

### 14.3 融合结论与引用校验

`GET /v1/projects/{projectId}/fused-findings?status=&riskLevel=&requiresReview=&runId=`；
`GET /v1/fused-findings/{fusedId}`。

融合状态：

| 状态 | 含义 |
|---|---|
| `ALIGNED` | 双引擎同键、风险一致且证据重叠，置信度提升 |
| `CONFLICT` | 风险等级差异或证据不重叠，`requiresReview=true`、`reviewStatus=PENDING` |
| `RULE_ONLY` | 仅规则命中，`incomplete=true` |
| `MODEL_ONLY` | 仅模型命中，`incomplete=true` |

冲突等级：`HIGH`（引用校验被拒绝或风险差 ≥2）、`MEDIUM`（风险差 1 或证据不重叠）、`NONE`。

`GET /v1/screening-runs/{runId}/citation-report`、
`GET /v1/fused-findings/{fusedId}/citation-report`：

```json
{
  "scope": "SCREENING_RUN",
  "scopeId": "...",
  "status": "PARTIAL",
  "total": 17,
  "accepted": 12,
  "rejected": 5,
  "byCode": {"CLAUSE_NOT_FOUND": 5},
  "checks": [
    {
      "targetType": "RULE_FINDING",
      "clauseId": "...",
      "versionNo": 1,
      "page": 2,
      "bbox": [10, 20, 300, 60],
      "paragraphIndex": null,
      "quote": "...",
      "existenceOk": true,
      "consistencyOk": true,
      "coordinateOk": true,
      "accepted": true,
      "issues": []
    }
  ]
}
```

校验失败码：`CLAUSE_NOT_FOUND`、`CLAUSE_VERSION_MISMATCH`、`CLAUSE_OUT_OF_PROJECT`、
`QUOTE_MISSING`、`QUOTE_MISMATCH`、`PAGE_OUT_OF_RANGE`、`PDF_PAGE_MISSING`、`BBOX_INVALID`、
`BBOX_OUT_OF_PAGE`、`PAGE_SIZE_UNKNOWN`、`DOCX_PARAGRAPH_MISSING`、
`DOCX_PARAGRAPH_OUT_OF_RANGE`、`DOCX_PARAGRAPH_MISMATCH`、`BBOX_UNEXPECTED_FOR_DOCX`。
`accepted=false` 的证据不能作为放行依据，对应融合结论至少标为 `PARTIAL/REJECTED` 并进入人工复核。

## 15. 人工复核、报告、审批与导出（第七阶段）

所有接口都要求 `X-Tenant-Id`；跨租户资源统一返回 404。

### 15.1 复核工作台

- `GET /v1/projects/{projectId}/review/items`
  - 查询参数：`stage`、`riskLevel`、`reviewStatus`（`PENDING/CONFIRMED/FALSE_POSITIVE/NOT_REQUIRED`）、
    `status`（融合状态）、`keyword`、`runId`、`requiresReview`、`limit`、`offset`。
  - 返回融合结论列表，含 `reviewDecision`、`reviewDecisionLabel`、`reviewedBy/At`、
    `ruleFindingIds`、`modelFindingIds`、`citationStatus` 与引擎状态。
- `GET /v1/review/items/{fusedFindingId}`
  - 聚合详情：`item`、`clauses`（条款正文 + `page`/`bbox`/`paragraphIndex` + 引文）、
    `ruleFindings`、`ruleBasis`、`modelFindings`、`traces`（推理链步骤）、
    `citationChecks`、`history`。
  - `clauses[].resolved=false` 表示条款正本不存在或不属于当前项目。
- `POST /v1/review/items/{fusedFindingId}/actions`

  ```json
  {"action": "CONFIRM", "opinion": "核对合同与凭证，疑点成立"}
  ```

  动作：`CONFIRM`、`FALSE_POSITIVE`、`SUPPLEMENT`、`REOPEN`。
  误报与补充说明必须填写 `opinion`；只有已确认/已误报的疑点才能重新打开。
  返回 `item` 与 `record`（`fromStatus → toStatus`、操作人、时间、意见）。
- `POST /v1/projects/{projectId}/review/batch`

  ```json
  {"targetIds": ["..."], "action": "CONFIRM", "opinion": "批量确认：证据齐全"}
  ```

  返回 `succeededCount`、`skippedCount`、`skipped` 与逐条 `records`；
  不属于当前项目/租户的目标计入 `skipped`，不会越权修改。
- `GET /v1/projects/{projectId}/review/history`：复核留痕，支持 `action` 过滤。
- `GET /v1/projects/{projectId}/review/summary`：待复核/确认/误报/规则命中概览。

### 15.2 报告模板与报告

- `GET /v1/report-templates?domainPack=audit`：返回模板 `templateId/version/reportType/
  variables/sections/exportPolicy/digest`。
- `POST /v1/projects/{projectId}/reports`

  ```json
  {"templateId": "audit.finding-list", "screeningRunId": "...", "title": "可选"}
  ```

  生成 `DRAFT` 报告与 v1 快照；`screeningRunId` 省略时取最近一次筛查运行。
- `GET /v1/projects/{projectId}/reports`：报告台账，支持 `status/templateId/reportType`。
- `GET /v1/reports/{reportId}`：详情，含 `versions`、`approvals`、`exports`、
  `currentVersion.content`（章节/字段/表格行）与 `findingsSnapshot`。
- `POST /v1/reports/{reportId}/versions`：按冻结模板重新生成，追加版本并回到 `DRAFT`。
- `GET /v1/reports/{reportId}/versions`、`GET /v1/reports/{reportId}/versions/{versionId}`。
- `GET /v1/reports/{reportId}/compare?fromVersionId=&toVersionId=`：
  返回 `added`、`removed`、`conclusionChanges`（字段级 `from/to`）与摘要。

### 15.3 复核与审批状态机

- `POST /v1/reports/{reportId}/submit-review`：`DRAFT/REJECTED → PENDING_REVIEW`。
- `POST /v1/reports/{reportId}/review`：`{"decision":"APPROVE|REJECT","opinion":"..."}`
  → `REVIEWED` 或 `REJECTED`。
- `POST /v1/reports/{reportId}/approve`：`{"decision":"APPROVE|REJECT","opinion":"..."}`
  → `APPROVED` 或 `REJECTED`。

驳回必须填写意见。未审批导出返回 `409 REPORT_NOT_APPROVED`；模板要求疑点全部复核时，
存在 `PENDING` 快照会返回 `409 REPORT_FINDINGS_NOT_REVIEWED`；版本指纹不符返回
`409 REPORT_VERSION_TAMPERED`。

### 15.4 导出与下载

- `POST /v1/reports/{reportId}/export`

  ```json
  {"format": "docx"}
  ```

  `format` 可为 `docx`、`xlsx`、`pdf`。成功返回导出记录：

  ```json
  {
    "id": "...",
    "format": "pdf",
    "status": "SUCCEEDED",
    "fileName": "...pdf",
    "sizeBytes": 7978,
    "sha256": "...",
    "watermark": "内部资料 · 租户 ... · 报告 ... v2 · 2026-12-15T...",
    "fontMode": "cid:STSong-Light",
    "fontEmbedded": false,
    "downloadUrl": "/v1/report-exports/{id}/download"
  }
  ```

  PDF 中文字体不可用时返回 `503 REPORT_PDF_FONT_UNAVAILABLE`，同时写入
  `status=UNAVAILABLE` 的导出记录；不会伪造成功。
- `GET /v1/reports/{reportId}/exports`、`GET /v1/report-exports?projectId=...`：
  导出台账，支持 `format/status` 过滤。
- `GET /v1/report-exports/{exportId}/download`：校验租户与路径边界后返回文件。

### 15.5 运营统计

- `GET /v1/projects/{projectId}/operations/stats?runId=&topN=10`

  返回 `definitions`（口径说明）、`totals`、`ruleHits.byRule`、`ruleFeedback`、
  `distribution.byStage/byType/byRisk`、`highFrequencyEntities`、
  `engineConsistency`、`citation`、`reviewRecords`。

  口径：默认取最近一次筛查运行；规则命中按融合结论的 `ruleFindingIds` 去重；
  误报率 = 误报 / 已复核（确认 + 误报）；一致性 = `ALIGNED` / 融合结论总数。

## 16. 认证、系统管理与运维接口

### 16.1 认证模式

- `AUTH_MODE=header`（默认）：业务接口使用 `X-Tenant-Id` 与 `X-Actor-Id`，
  后端按 ADMIN 处理；用于开发/测试。
- `AUTH_MODE=token`：业务接口必须携带 `Authorization: Bearer <JWT>`；
  租户、操作人与角色来自令牌 claims。缺失/非法/过期返回 `401`（带
  `WWW-Authenticate: Bearer`），权限不足返回 `403 FORBIDDEN`。

### 16.2 认证端点

- `GET /v1/auth/config`：认证配置（模式、issuer、clientId、redirectUri、audience、
  mockIdpEnabled、demoUsers），前端登录页使用。
- `POST /v1/auth/authorize` / `GET /v1/auth/authorize`：Mock IdP 授权端点，
  校验 `clientId/redirectUri/codeChallenge`（PKCE，S256）后返回授权码。
- `GET /v1/auth/authorize-redirect`：302 形状，跳转
  `redirect_uri?code=...&state=...`。
- `POST /v1/auth/token`：`{code, codeVerifier, clientId?, redirectUri?}` 换取令牌；
  verifier 不匹配、授权码重放或过期返回 `400 INVALID_GRANT`。
- `POST /v1/auth/mock-login`：`{tenantId, subject, roles[], email?, name?}` 直接签发令牌
  （本地 Mock IdP，生产关闭）。
- `GET /v1/auth/me`：当前主体、租户、角色、权限点与认证模式。

令牌 claims：`iss/sub/aud/exp/iat/nbf/jti/tenant_id/roles/scope/auth_source`。

### 16.3 系统管理（需要 `system.manage`）

- `GET /v1/admin/users?limit=&offset=`：用户列表（租户隔离）。
- `POST /v1/admin/users`：创建用户；未知角色 `422 INVALID_ROLE`，邮箱重复 `409`。
- `PATCH /v1/admin/users/{userId}`：修改角色或启用状态；角色变更写 `auth.role.changed`。
- `GET /v1/admin/roles`：内置角色与权限点。
- `GET /v1/admin/audit-logs?action=&actorId=&objectType=&since=&until=&limit=&offset=`：
  审计日志查询；跨租户不可见。
- `GET /v1/system/info`：认证模式、数据库类型、图后端、指标与 Mock IdP 开关。

### 16.4 运维端点

- `GET /metrics`：Prometheus 文本指标（无需租户上下文，运维专用）。
- `GET /healthz` / `GET /readyz`：存活/就绪探针（`/readyz` 真实探测数据库与图存储）。

响应头统一返回 `X-Trace-Id`；结构化日志与审计 `detail.traceId` 使用同一个值。

## 17. 尚未提供的接口

真实向量模型（BGE 等）、公网大模型、OpenSearch 真实索引仍未接入；
跨运行全局归并与跨租户共享报告未实现。PDF 中文字体暂未嵌入（见 15.4），
如需嵌入请通过 `PDF_CJK_FONT` 指定 TTF。
