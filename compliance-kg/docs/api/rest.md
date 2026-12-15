# 接口清单（第一阶段）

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

## 9. 本阶段未提供的接口

资料接入、条款查询、本体发布、图谱构建、规则校验与执行、筛查、疑点与推理链、复核、报告与导出、
受控图查询模板（设计文档 §7.1 中的其余接口）均在 Task 2–6 实现，本阶段不提供占位实现。
