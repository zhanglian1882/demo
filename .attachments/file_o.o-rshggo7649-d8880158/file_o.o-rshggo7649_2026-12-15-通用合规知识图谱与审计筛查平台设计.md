# 通用合规知识图谱与审计筛查平台实施计划

> **For agentic workers:** 本计划按任务逐步实施；每一步以可验证交付物为完成条件。当前仅完成规划，未创建业务代码、未修改现有项目文件。

**Goal:** 从零设计并建设一个通用合规知识图谱平台，首个领域包覆盖审计疑点筛查全流程，实现“合规资料 → 条款知识 → 图谱与规则 → 双引擎筛查 → 人工复核 → 报告底稿”的闭环。

**Architecture:** 采用“核心平台 + 领域包”的分层架构。核心平台提供多租户、文档与条款库、本体管理、知识抽取融合、图存储、规则引擎、检索、任务编排、权限审计等通用能力；审计领域包提供工程审计本体、规则模板、提示词、筛查流程和报告模板。首版采用模块化单体 API + 异步 Worker，避免过早微服务化；PostgreSQL 保存业务正本，Neo4j 保存关系图谱，OpenSearch 保存关键词与向量索引，MinIO 保存原始文件与解析产物。

**Tech Stack:** Python 3.11+、FastAPI、PostgreSQL 16+、Neo4j 5+、OpenSearch 2+、Redis、MinIO、Celery/Dramatiq、Vue 3 + TypeScript + Element Plus、PaddleOCR/PyMuPDF/python-docx/openpyxl、Qwen 开源模型 + vLLM、BGE Embedding/Reranker、Docker Compose（开发/试点）、Kubernetes（生产可选）。

**Spec:** 本计划；设计依据为 `huadian/deliverable/2026-11-03-第4章-合规性知识图谱构建与管理.md`、`huadian/converted/项目管理-新能源工程审计疑点筛查的垂直模型及验证项目--5.新能源工程审计疑点筛查的垂直模型研究及验证技术规范书.md`、`knowledge-base/topics/2026-11-17-知识库与RAG-内部知识分析.md`。

## Global Constraints

- 新项目定位为通用合规平台，审计只是首个领域包；核心代码不得写死华电、新能源工程或招标审计专有名词。
- 建设范围为完整审计筛查系统，不只做图谱管理模块；必须覆盖文档解析、图谱、规则、模型语义筛查、融合、人工复核和报告。
- 技术栈重新选型，不沿用原项目 Java/Spring Cloud、qiankun、人大金仓、TuGraph/NebulaGraph 等约束。
- 全部模型本地部署，不调用境外或公网大模型 API；客户资料不出指定环境。
- 条款正文、规则定义、项目事实、复核结论是正本；图谱、关键词索引、向量索引均为可重建派生视图。
- 所有疑点必须能回溯到项目事实、规则版本或模型版本、法规条款原文及页码/区域坐标。
- 图谱查询采用预置模板和受限只读 Cypher，不提供开放式自然语言转图查询。
- 规则 DSL 使用受限 JSON/YAML 结构，只允许白名单算子，不执行任意代码。
- 多租户隔离贯穿 PostgreSQL、Neo4j、OpenSearch、MinIO、缓存和任务队列。
- 已出具结论引用的条款版本、规则版本和模型版本必须冻结，后续更新不得改写历史结论。
- 本文中的规模与性能数值是工程目标，不是对任何客户的验收承诺；正式承诺需在参考环境和测试集确认后另行签订。

## Review Focus

- 条款正文只保存在 PostgreSQL/对象存储，Neo4j 与 OpenSearch 丢失后必须能按正本重建，且重建结果可校验。
- 法规换版、条款拆分/合并时，影响分析必须覆盖实体、关系、规则、索引和历史结论；锚定失败必须转人工，不得静默跳过。
- 规则引擎与模型引擎任一失败时，另一引擎继续运行，但融合结果必须标记“不完整”，不得自动定为高置信度结论。
- 多租户场景下，查询、导出、任务详情、推理链、报告下载均不得跨租户泄露实体存在性。
- 检索与推理引用必须通过“存在性 + 一致性 + 坐标有效性”三层校验，模型自报引用不能作为放行依据。

---

## 一、当前材料结论与设计边界

### 1. 已有材料可直接复用的部分

1. 第4章已经给出合规知识图谱的完整功能骨架：14项后台功能、5类页面、8步构建流程、动态更新流程、规则 DSL、接口清单和核心数据表，见 `huadian/deliverable/2026-11-03-第4章-合规性知识图谱构建与管理.md:90-254`、`:338-490`。
2. 技术规范书明确了审计全流程边界：招标、投标、定标、合同、验收、支付，以及规则覆盖、疑点识别、定性、耗时、并发等验收维度，见 `huadian/converted/项目管理-新能源工程审计疑点筛查的垂直模型及验证项目--5.新能源工程审计疑点筛查的垂直模型研究及验证技术规范书.md:136-170`、`:220-239`。
3. 知识库方法已经明确“正本—关系视图—检索索引”三层结构，以及 RAG 的八步加引用闸门，见 `knowledge-base/topics/2026-11-17-知识库与RAG-内部知识分析.md:10-28`、`:52-68`。
4. 现有 demo 只验证了词法检索、向量检索、融合、精排和部分权限/拒答能力；没有证据表明已使用图数据库或 HNSW，不能直接当作图谱系统实现，见 `knowledge-base/demo/znwd/README.md` 与 `knowledge-base/demo/znwd/znwd/retrieval.py`。

### 2. 新项目不能直接照搬的部分

1. 原第4章是“华电新能源集团股份有限公司江苏分公司”的专用方案，实体、环节和规则绑定工程审计；新项目必须把通用能力与领域包分离。
2. 原技术栈和部署约束属于特定项目，新项目已确认重新自由选型。
3. 原方案中的量化指标属于投标承诺，新项目只能作为参考负载，不能直接写成新平台默认验收指标。
4. 原方案侧重图谱管理，而新项目范围扩展到完整筛查系统，需要补充任务编排、模型服务、融合、复核、报告和运营监控。

### 3. 设计原则

- **一个正本，多个视图：** 条款、规则、项目事实只维护一份；图谱与索引可删除、可重建。
- **确定性优先，模型补覆盖面：** 规则引擎负责可形式化判断，模型负责语义理解、跨文档关联和模糊表述；两者输出统一疑点结构。
- **先配置，后代码：** 本体、字段、规则算子、流程、提示词、报告模板尽量配置化；核心代码只实现机制。
- **先单体，后拆分：** 首版以模块化单体和异步任务实现，接口边界清晰；规模和团队扩大后再拆服务。
- **先闭环，后智能：** 先打通资料入库到报告导出，再优化抽取、检索和融合效果。

## 二、目标、非目标与成功标准

### 1. 目标

1. 建立通用合规知识平台，支持多领域、多租户、多项目。
2. 建立可版本化的条款知识库，支持法规、政策、制度、合同、技术规范等来源。
3. 建立可配置本体与知识抽取融合流水线，生成合规知识图谱和项目子图谱。
4. 建立规则 DSL、规则引擎、冲突检测、推理链和动态更新机制。
5. 建立关键词 + 向量 + 图谱关系的混合检索与知识增强能力。
6. 建立审计领域包，打通规则筛查、模型筛查、结果融合、人工复核和报告底稿。
7. 提供图谱浏览、路径追溯、规则管理、任务监控、复核工作台和运营统计。
8. 提供完整权限、审计、备份、恢复、监控和部署能力。

### 2. 非目标

1. 首版不提供无约束的自然语言转 Cypher 或任意代码执行。
2. 首版不替代法院、监管或审计人员的最终专业判断。
3. 首版不建设通用 BI 平台，只提供筛查与图谱相关统计。
4. 首版不追求覆盖所有行业，只提供可插拔领域包机制。
5. 首版不建设训练平台，只提供模型版本管理、推理服务和评测接口。

### 3. 成功标准

1. 一份样例项目资料可从上传走到报告导出，无需人工改数据库。
2. 每条疑点都能打开原文位置、适用规则版本和推理/检索依据。
3. 删除并重建图谱和检索索引后，业务查询结果与正本一致。
4. 法规换版能生成变更集、影响清单、快照和回退记录。
5. 规则与模型任一故障时，系统能明确标记不完整并继续另一路。
6. 跨租户、越权、敏感字段、查询超时和结果截断均有自动化测试。
7. 审计领域包可在不修改核心代码的情况下替换本体、规则模板、提示词和报告模板。

## 三、总体架构

### 1. 逻辑架构

```mermaid
flowchart TB
    UI[Web 控制台] --> API[API 应用]
    API --> PG[(PostgreSQL 正本)]
    API --> NEO[(Neo4j 图谱)]
    API --> OS[(OpenSearch 检索)]
    API --> OBJ[(MinIO 文件与产物)]
    API --> REDIS[(Redis 缓存与队列)]
    API --> WORKER[异步 Worker]
    WORKER --> PARSE[文档解析]
    WORKER --> EXTRACT[知识抽取融合]
    WORKER --> VALIDATE[质量校验]
    WORKER --> INDEX[图谱与索引入库]
    WORKER --> SCREEN[规则与模型筛查]
    WORKER --> REPORT[报告生成]
    SCREEN --> RULE[规则引擎]
    SCREEN --> LLM[本地模型服务]
    LLM --> VLLM[vLLM]
    API --> AUTH[OIDC/权限]
    API --> AUDIT[审计与监控]
```

### 2. 核心组件职责

| 组件 | 职责 | 不负责 |
|---|---|---|
| PostgreSQL | 租户、项目、文档、条款、规则、任务、疑点、复核、报告、审计的正本存储 | 大规模图遍历、向量 ANN |
| Neo4j | 实体关系、项目子图、路径分析、规则关联、推理链图 | 保存唯一正文、替代业务事务库 |
| OpenSearch | BM25 关键词检索、向量检索、过滤、聚合 | 保存唯一正文、决定条款效力 |
| MinIO | 原文件、转换文件、OCR 结果、报告文件、快照附件 | 业务事务处理 |
| Redis | 缓存、限流、队列、任务状态热点 | 长期业务记录 |
| Worker | 文档解析、抽取、校验、索引、筛查、报告等长任务 | 直接面向用户的同步请求 |
| 模型服务 | Embedding、Rerank、结构化抽取、语义筛查 | 规则判定、权限判断、引用真伪校验 |
| Web 控制台 | 管理、可视化、复核、统计、配置 | 重计算图布局、绕过权限直连数据层 |

### 3. 领域包结构

每个领域包包含：

- `ontology/`：实体、关系、属性、约束、值域。
- `clause-taxonomy/`：条款分类、来源类型、效力规则。
- `rule-templates/`：规则 DSL 模板、算子、冲突样例。
- `prompts/`：抽取、语义筛查、报告生成提示词及版本。
- `screening-flow/`：环节、适用规则、模型任务、融合策略。
- `report-templates/`：报告、底稿、风险清单模板。
- `eval/`：评测集、标注规范、指标口径。
- `connectors/`：领域数据源映射和导入模板。

首个领域包为 `domain-packs/audit`，覆盖工程审计；第二个领域包可作为“合同合规”或“内控合规”验证通用性。

## 四、功能设计

### 1. 平台通用功能

| 编号 | 模块 | 核心功能 |
|---|---|---|
| P-01 | 工作区与租户 | 租户、成员、角色、项目、数据范围、配额、租户隔离 |
| P-02 | 数据源与文件接入 | 本地上传、对象存储、API 导入、批量任务、文件指纹、重复检测 |
| P-03 | 文档解析 | PDF/Word/Excel/图片解析、OCR、表格还原、页码与区域坐标、断点续跑 |
| P-04 | 条款知识库 | 条款切分、层级树、来源分类、版本链、效力状态、原文坐标、变更事件 |
| P-05 | 本体管理 | 实体/关系/属性/约束配置、Schema 版本、存量兼容校验、基线冻结 |
| P-06 | 知识抽取融合 | 模型抽取、规则模板补全、强标识归并、名称规范化、向量候选、人工裁决 |
| P-07 | 质量与人工复核 | 一致性/完整性/格式校验、批次闸门、低置信队列、抽检、问题闭环 |
| P-08 | 图谱管理 | 合规图谱、项目子图、实体关系版本、来源锚点、图谱重建、快照 |
| P-09 | 规则管理 | DSL 建模、模板、版本、优先级、适用范围、生效窗口、冲突预检 |
| P-10 | 推理服务 | 前置条件、时序、数值、一致性、存在性、路径分析、推理链回放 |
| P-11 | 图谱查询与可视化 | 实体检索、逐跳展开、路径追溯、过滤、标注、受控模板查询 |
| P-12 | 动态更新 | 条款比对、影响分析、变更集、快照、增量更新、整体回退、历史结论保护 |
| P-13 | 检索与知识增强 | BM25、向量、关系三路召回、融合、重排、上下文组装、引用校验 |
| P-14 | 任务编排 | 工作流状态机、排队、优先级、重试、断点续跑、任务日志 |
| P-15 | 安全与审计 | OIDC、RBAC/ABAC、行列权限、脱敏、导出审批、操作审计、备份恢复 |
| P-16 | 集成与开放接口 | REST API、Webhook、受限 Cypher、模板查询、调用配额、OpenAPI |
| P-17 | 运维与观测 | 指标、日志、链路追踪、告警、模型/队列/数据库监控、容量管理 |

### 2. 审计领域包功能

| 编号 | 模块 | 核心功能 |
|---|---|---|
| A-01 | 审计项目管理 | 项目、环节、文档清单、样本台账、脱敏状态、解析状态 |
| A-02 | 项目事实子图 | 招标、投标、定标、合同、验收、支付、发票、主体及关系映射 |
| A-03 | 审计规则包 | 资质、保证金、有效期、公示、合同主体、条款一致性、签署时限、支付条件、发票等模板 |
| A-04 | 双引擎筛查 | 规则引擎与模型引擎并行，输出统一 Finding |
| A-05 | 结果融合 | 实体对齐、归并去重、交叉校验、冲突分级、人工仲裁 |
| A-06 | 人工复核 | 原文对照、推理链回放、确认/误报/补充说明、批量复核、反馈回流 |
| A-07 | 报告底稿 | 疑点清单、审计底稿、风险清单、整改建议、Word/PDF/Excel 导出 |
| A-08 | 运营分析 | 规则命中、误报、疑点分布、高发环节/主体、规则覆盖、模型效果 |

### 3. 页面清单

1. 工作台与任务中心。
2. 项目与资料管理页。
3. 合规知识库页：文档、条款、版本链、效力状态。
4. 本体与 Schema 管理页。
5. 图谱构建任务页：抽取、融合、校验、入库、人工裁决。
6. 图谱可视化页：检索、展开、路径、过滤、标注、受控提问。
7. 规则管理页：建模、版本、优先级、冲突、统计。
8. 图谱更新页：比对、影响清单、快照、回退。
9. 筛查任务页：双引擎状态、候选结果、融合结果。
10. 人工复核工作台：疑点、原文、依据、推理链、复核操作。
11. 报告与底稿页：模板、预览、复核、导出、台账。
12. 系统管理页：用户、角色、权限、连接器、模型、模板、审计日志。

## 五、核心数据模型

### 1. 正本数据

- `Tenant`、`Workspace`、`User`、`Role`、`Membership`。
- `Project`、`ProjectStage`、`DataSource`、`Document`、`DocumentVersion`。
- `Clause`、`ClauseRelation`、`ValidityEvent`、`SourceCoordinate`。
- `OntologyVersion`、`EntityType`、`RelationType`、`PropertyDefinition`、`ConstraintDefinition`。
- `RuleDefinition`、`RuleVersion`、`RuleBinding`、`RuleExecution`、`InferenceTrace`。
- `BuildJob`、`BuildBatch`、`ValidationReport`、`ReviewTask`、`ChangeSet`、`Snapshot`。
- `ScreeningTask`、`Finding`、`Evidence`、`ReviewDecision`、`Report`、`ReportVersion`。
- `ModelDeployment`、`PromptVersion`、`IndexVersion`、`AuditLog`。

### 2. 图谱投影

- 实体节点：`EntityId`、`TenantId`、`WorkspaceId`、`Type`、`BusinessKey`、`Properties`、`SourceClauseIds`、`Version`、`Status`。
- 关系边：`RelationId`、`Type`、`SourceEntityId`、`TargetEntityId`、`Properties`、`SourceClauseIds`、`Version`、`Status`。
- 项目子图通过 `ProjectId` 与业务标识挂接合规图谱。
- 推理链以“规则版本—事实—判断步骤—条款出处”结构存储并可回放。

### 3. 检索索引

- 文档字段：`tenant_id`、`workspace_id`、`project_id`、`clause_id`、`version`、`validity`、`source_type`、`title`、`content`、`coordinates`。
- 关键词字段：中文分词、同义词、条款编号、发文字号。
- 向量字段：Embedding 模型版本、维度、向量值、归一化方式。
- 过滤字段：租户、项目、环节、效力状态、密级、可见范围。
- 所有索引记录必须携带 `clause_id + version`，可反查 PostgreSQL 正本。

### 4. 规则 DSL 最小结构

```yaml
ruleId: string
version: string
name: string
domainPack: string
applicableCondition:
  objectType: string
  projectTypes: string[]
  stages: string[]
  predicates: []
judgementLogic:
  operator: numeric_compare|time_compare|consistency|existence|path
  parameters: {}
conclusion:
  findingType: string
  riskLevel: string
  descriptionTemplate: string
legalBasis:
  clauseRefs: []
priority: number
effectiveFrom: datetime
effectiveTo: datetime|null
status: draft|active|disabled
```

规则引擎只解析白名单字段和算子；表达式树在入库前完成 Schema 校验、静态检查和样例测试。

## 六、关键流程设计

### 1. 构建流程

1. 文件接入：计算指纹、登记来源、识别重复、建立文档版本。
2. 文档解析：提取正文、表格、页码和区域坐标；失败进入异常队列。
3. 条款切分：按领域包规则生成条款树，保留原文坐标。
4. 知识抽取：模型生成候选实体关系属性；确定字段由规则模板补全。
5. 实体融合：强标识归并、名称规范化、向量候选、人工裁决。
6. 质量校验：本体约束、必填属性、出处存在性、业务标识和日期格式。
7. 图谱入库：按批次写入 Neo4j，同时建立 PostgreSQL 台账。
8. 索引入库：写入 OpenSearch，绑定条款版本和模型版本。
9. 项目子图生成：按项目事实模板生成子图，缺要素显式标记。
10. 人工抽检：按类型抽样，问题回溯到批次和模板。

### 2. 筛查流程

1. 创建筛查任务，锁定项目资料版本、领域包版本、规则集版本和模型版本。
2. 解析与结构化任务完成检查；缺件时标记不完整。
3. 规则引擎与模型引擎并行执行。
4. 规则引擎输出确定性 Finding 和推理链。
5. 模型引擎输出语义 Finding、证据片段和模型置信度。
6. 融合器按项目、环节、对象、疑点类型和证据重叠对齐。
7. 一致结果提升置信度；冲突结果进入人工复核；单引擎失败标记不完整。
8. 人工复核确认疑点、误报或补充说明。
9. 生成报告与底稿；复核通过后导出。
10. 复核结果回流规则统计、图谱关系和评测集。

### 3. 动态更新流程

1. 新版本文件接入并绑定原版本链。
2. 条款级比对生成新增、修改、废止、拆分、合并差异。
3. 沿“条款—实体—关系—规则—索引—历史结论”分析影响。
4. 拆分/合并等锚定失败转人工确认。
5. 生成变更集和图谱快照。
6. 在同一变更集内更新实体关系、规则版本、效力状态和索引。
7. 校验成功后发布变更影响说明。
8. 失败则按变更集整体回退。
9. 历史结论继续引用旧版本，不被新版本覆盖。

## 七、接口设计

### 1. 核心 API

- `POST /v1/projects`：创建项目。
- `POST /v1/projects/{projectId}/ingestions`：创建资料接入任务。
- `GET /v1/documents/{documentId}/clauses`：查询条款树。
- `POST /v1/ontology/versions`：发布本体版本。
- `POST /v1/build-jobs`：发起图谱构建。
- `GET /v1/build-jobs/{jobId}`：查询构建状态和校验报告。
- `POST /v1/rules/versions`：创建规则版本。
- `POST /v1/rules/{ruleId}/validate`：规则校验与冲突预检。
- `POST /v1/projects/{projectId}/screenings`：发起筛查。
- `GET /v1/findings/{findingId}`：获取疑点与证据。
- `GET /v1/findings/{findingId}/trace`：获取推理链/检索链。
- `POST /v1/findings/{findingId}/reviews`：提交复核。
- `POST /v1/reports`：生成报告。
- `POST /v1/reports/{reportId}/exports`：导出报告。
- `POST /v1/queries/templates/{templateId}/execute`：执行受控图查询。

### 2. 接口统一约束

- 所有请求携带租户和用户上下文，服务端做数据范围校验。
- 长任务返回 `202 Accepted` 与任务 ID，不阻塞 HTTP 请求。
- 所有写操作支持幂等键；所有任务支持重试和断点续跑。
- 所有导出操作记录操作人、对象、时间、结果和文件指纹。
- OpenAPI 自动生成；外部集成使用 API Token 或 OAuth2 Client Credentials。

## 八、非功能设计

### 1. 安全

- OIDC 单点登录，RBAC + 数据范围 ABAC。
- 租户隔离：PostgreSQL 行级安全、Neo4j 属性过滤、OpenSearch 路由/过滤、MinIO 前缀隔离。
- 敏感字段加密存储、展示脱敏、导出审批。
- 模型输入输出安全过滤，提示词注入防护。
- 查询白名单、超时、结果上限、速率限制和审计日志。
- 备份加密，恢复演练至少每季度一次。

### 2. 性能与容量

首版参考负载：

- 200 个项目、50 万条款、500 万三元组、10 个并发筛查任务。
- 单实体一跳查询 P95 ≤ 1 秒，两跳查询 P95 ≤ 3 秒。
- 100 页项目资料端到端筛查 P95 ≤ 10 分钟（模型服务满足参考算力配置）。
- 支持水平扩展 API、Worker、模型服务；数据层先主从/只读副本，不急于分库分表。

### 3. 可靠性

- 任务状态机支持排队、运行、成功、失败、取消、重试。
- Worker 中断后从最后检查点恢复。
- 模型服务故障时规则引擎继续；图服务故障时模型检索可降级为条款检索，但结果标记“图谱证据不完整”。
- 数据写入采用幂等和版本号；图谱与索引重建不得覆盖更新版本。
- 快照、变更集和审计日志防篡改。

### 4. 可观测性

- 指标：任务量、队列等待、解析成功率、抽取成功率、校验失败率、规则命中率、模型误报率、查询延迟、导出量。
- 日志：结构化日志，携带租户、项目、任务、文档、条款、规则和模型版本。
- 链路：API → Worker → 数据库/模型服务全链路追踪。
- 告警：队列积压、模型错误率、数据库连接、磁盘容量、索引落后、快照失败。

## 九、项目目录建议

新项目根目录建议为 `compliance-kg/`，结构如下：

```text
compliance-kg/
├── apps/
│   ├── web/                 # Vue3 控制台
│   ├── api/                 # FastAPI 模块化单体
│   └── worker/              # 异步任务执行器
├── packages/
│   ├── core/                # 租户、权限、任务、版本、审计
│   ├── ingestion/           # 文件接入、解析、条款切分
│   ├── knowledge/           # 本体、抽取、融合、质量
│   ├── graph/               # Neo4j 仓储、查询、快照
│   ├── rules/               # DSL、规则引擎、冲突、推理链
│   ├── retrieval/           # BM25、向量、关系召回、重排
│   ├── screening/           # 双引擎编排、融合、复核
│   └── reporting/           # 报告、底稿、导出
├── domain-packs/
│   └── audit/               # 首个审计领域包
├── model-services/
│   ├── embedding/
│   ├── rerank/
│   ├── extraction/
│   └── screening/
├── infra/
│   ├── compose/
│   ├── helm/
│   └── migrations/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── e2e/
│   └── load/
└── docs/
    ├── architecture/
    ├── api/
    ├── operations/
    └── acceptance/
```

## 十、实施任务

### Task 1: 项目骨架与领域包契约

**Files:**
- Create: `compliance-kg/apps/api/`、`apps/worker/`、`apps/web/`、`packages/core/`、`domain-packs/audit/`、`infra/compose/`、`tests/`。
- Create: `domain-packs/audit/manifest.yaml`，定义领域包版本、本体路径、规则模板路径、提示词路径、流程和报告模板。

**Interfaces:**
- Produces: `DomainPack` 配置模型，字段包括 `packId`、`version`、`ontologyRef`、`ruleTemplateRefs`、`promptRefs`、`screeningFlowRef`、`reportTemplateRefs`。
- Produces: 统一任务状态枚举 `QUEUED/RUNNING/SUCCEEDED/FAILED/CANCELLED`。

- [ ] Step 1: 建立模块化单体骨架和 Docker Compose 开发环境。
- [ ]  Step 2: 实现租户、用户、项目、任务、审计日志基础模型和迁移。
- [ ]  Step 3: 实现领域包加载、校验和版本锁定。
- [ ]  Step 4: 验证：创建两个租户，确认数据查询和任务详情默认互相隔离。

### Task 2: 文档接入、解析与条款知识库

**Files:**
- Create: `packages/ingestion/`、`domain-packs/audit/clause-taxonomy/`。
- Modify: `packages/core/` 增加文档、条款、版本、效力、坐标模型。

**Interfaces:**
- Consumes: `DomainPack` 的条款分类和切分规则。
- Produces: `DocumentVersion`、`Clause`、`ClauseTree`、`SourceCoordinate`。
- Produces: `POST /v1/projects/{projectId}/ingestions` 和条款查询接口。

- [ ]  Step 1: 实现文件指纹、重复检测、来源登记和对象存储。
- [ ]  Step 2: 实现 PDF/Word/Excel/图片解析与坐标保留。
- [ ]  Step 3: 实现条款层级切分、版本链和效力状态。
- [ ]  Step 4: 实现解析异常队列和断点续跑。
- [ ]  Step 5: 验证：上传一份多页 PDF 和一份 Word，条款可反查页码/区域；重复文件不产生重复文档。

### Task 3: 本体、抽取、融合与质量闸门

**Files:**
- Create: `packages/knowledge/`、`domain-packs/audit/ontology/`。
- Create: `packages/graph/` Neo4j 适配层。

**Interfaces:**
- Consumes: `Clause`、`DomainPack.ontologyRef`。
- Produces: `CandidateTriple`、`FusedTriple`、`ValidationReport`、`BuildBatch`。
- Produces: 图谱构建任务和人工裁决队列接口。

- [ ]  Step 1: 实现本体 Schema 版本、约束校验和存量兼容检查。
- [ ]  Step 2: 实现模型结构化抽取和规则模板补全。
- [ ]  Step 3: 实现强标识归并、名称规范化、向量候选和人工裁决。
- [ ]  Step 4: 实现一致性、完整性、格式合规三类校验和批次拒入。
- [ ]  Step 5: 实现 Neo4j 批量写入、来源锚点和项目子图生成。
- [ ]  Step 6: 验证：故意注入悬空条款引用、错误关系端点和缺字段，批次必须被拒绝并输出定位清单。

### Task 4: 规则 DSL、规则引擎与动态更新

**Files:**
- Create: `packages/rules/`、`domain-packs/audit/rule-templates/`。
- Modify: `packages/graph/` 增加规则关联、推理链和快照能力。

**Interfaces:**
- Consumes: `ProjectSubgraph`、`RuleVersion`、`ClauseVersion`。
- Produces: `RuleExecution`、`Finding`、`InferenceTrace`、`ChangeSet`、`Snapshot`。
- Produces: 规则校验、执行、更新、回退接口。

- [ ]  Step 1: 实现 DSL Schema、白名单算子和静态校验。
- [ ]  Step 2: 实现数值、时序、一致性、存在性和路径算子。
- [ ]  Step 3: 实现版本、生效窗口、适用范围、优先级和冲突检测。
- [ ]  Step 4: 实现推理链结构化和回放数据。
- [ ]  Step 5: 实现条款比对、影响分析、变更集、快照和整体回退。
- [ ]  Step 6: 验证：同一对象同一事项命中多规则时按优先级裁决并留痕；换版后历史结论仍引用旧版本。

### Task 5: 混合检索、模型筛查与结果融合

**Files:**
- Create: `packages/retrieval/`、`packages/screening/`、`model-services/`。
- Create: `domain-packs/audit/prompts/`、`domain-packs/audit/screening-flow/`。

**Interfaces:**
- Consumes: `Clause`、`Entity/Relation`、`ProjectFact`、`RuleExecution`。
- Produces: `RetrievalCandidate`、`ModelFinding`、`FusedFinding`、`ScreeningTask`。
- Produces: 筛查任务、疑点详情、推理链和复核接口。

- [ ]  Step 1: 实现 BM25、向量和关系三路召回，过滤条件前置。
- [ ]  Step 2: 实现候选去重、RRF/重排和上下文组装。
- [ ]  Step 3: 实现引用存在性、一致性和坐标有效性校验。
- [ ]  Step 4: 实现规则引擎与模型引擎并行执行和故障隔离。
- [ ]  Step 5: 实现实体对齐、归并去重、交叉校验和冲突分级。
- [ ]  Step 6: 验证：模型虚构条款或坐标时该证据被拒绝；规则引擎故障时模型结果可返回但标记不完整。

### Task 6: 人工复核、报告与运营闭环

**Files:**
- Create: `packages/reporting/`、`domain-packs/audit/report-templates/`。
- Modify: `apps/web/` 增加复核工作台、报告页和统计页。

**Interfaces:**
- Consumes: `FusedFinding`、`InferenceTrace`、`ReviewDecision`。
- Produces: `Report`、`ReportVersion`、`ExportArtifact`、`RuleStatistics`。
- Produces: 复核、报告生成、导出和统计接口。

- [ ]  Step 1: 实现原文对照、推理链回放、确认/误报/补充说明和批量复核。
- [ ]  Step 2: 实现报告模板、变量绑定、Word/PDF/Excel 导出和文件水印。
- [ ]  Step 3: 实现报告复核、版本对比、台账和导出审批。
- [ ]  Step 4: 实现规则命中、误报、疑点分布、高发环节/主体统计。
- [ ]  Step 5: 验证：未复核报告不能正式导出；导出版本与复核版本可对比；误报反馈可回流规则统计。

### Task 7: 安全、运维、性能与验收

**Files:**
- Create: `tests/security/`、`tests/load/`、`docs/operations/`、`docs/acceptance/`。
- Modify: `infra/` 增加监控、告警、备份和恢复配置。

**Interfaces:**
- Consumes: 前六个任务的全部接口和数据。
- Produces: 验收报告、部署手册、运维手册、备份恢复演练记录。

- [ ]  Step 1: 完成租户隔离、越权、敏感字段、查询白名单和导出审计测试。
- [ ]  Step 2: 完成模型故障、图库故障、Worker 中断、快照回退和索引重建测试。
- [ ]  Step 3: 按参考负载执行查询、筛查、并发和导出压力测试。
- [ ]  Step 4: 使用审计领域包样例集执行端到端验收。
- [ ]  Step 5: 形成功能—测试—证据矩阵，确认每条疑点可溯源、每个版本可回退、每个租户可隔离。

## 十一、验收矩阵

| 验收项 | 通过条件 | 证据 |
|---|---|---|
| 全流程闭环 | 上传资料到报告导出无需改数据库 | E2E 测试记录、操作日志 |
| 条款正本 | 正文唯一、版本可查、坐标可回溯 | 数据库审计、原文定位截图 |
| 图谱可重建 | 删除图谱和索引后可按正本重建并校验 | 重建报告、数量与抽样核对 |
| 规则可执行 | DSL 校验、冲突检测、版本窗口和推理链完整 | 规则测试集、推理链回放 |
| 双引擎融合 | 一致、冲突、单引擎失败均有确定处理 | 融合用例集、故障注入记录 |
| 引用可信 | 虚构条款、错误坐标、不一致引用被拒绝 | 引用校验测试报告 |
| 动态更新 | 换版生成影响清单、快照、变更集和回退记录 | 换版演练记录 |
| 安全隔离 | 跨租户、越权、敏感字段和导出均被控制 | 安全测试报告、审计日志 |
| 性能目标 | 参考负载下查询和筛查时延达标 | 压测报告 |
| 领域包可替换 | 替换本体、规则、提示词和模板无需改核心代码 | 第二领域包最小样例 |

## 十二、风险与取舍

1. **通用性与审计专用性的冲突：** 过度抽象会让规则和流程变复杂。采用“核心机制稳定 + 领域包可编程”的方式，首版只验证审计一个领域包。
2. **图谱与检索的一致性：** 两类派生数据可能落后或版本错配。所有写入携带版本号，重建和更新均以正本为准，并提供一致性核对任务。
3. **模型抽取稳定性：** 结构化输出仍可能出错。采用 Schema 约束、规则补全、低置信人工队列和批次质量闸门，不让模型结果直接入库。
4. **规则建模成本：** 自然语言规则转 DSL 需要业务专家参与。先覆盖高频、可结构化规则，专业综合判断保留人工路径。
5. **多存储运维成本：** PostgreSQL、Neo4j、OpenSearch、MinIO 增加运维复杂度。首版使用容器化部署和统一备份；规模不足时可合并部分组件，但保留接口边界。
6. **报告责任风险：** 自动报告只能作为底稿辅助。报告必须人工复核后导出，并保留生成稿、复核稿和导出记录。

## 十三、假设与已定决策

1. 用户已确认：通用合规平台、完整审计筛查系统、重新自由选型。
2. 本计划选择 Python 技术体系，原因是文档解析、模型服务、数据管道和规则原型在同一语言生态内实现成本较低；Web 使用 Vue 3。
3. 本计划选择模块化单体 + Worker，而不是一开始拆微服务；接口和数据模型仍按服务边界组织。
4. 本计划选择 Neo4j + OpenSearch + PostgreSQL 三类存储，分别承担关系图、检索索引和业务正本，不把图谱或索引当正本。
5. 本计划选择“预置模板 + 受限 Cypher”的查询方式，不提供自然语言直接生成任意图查询。
6. 本计划选择规则 DSL 白名单算子，不开放任意脚本执行。
7. 本计划将审计作为首个领域包，后续通过第二个领域包验证平台通用性。
8. 现有 `znwd` demo 仅作为检索与评测参考，不复用为图谱实现，也不把其能力写成新平台已完成能力。

## 十四、验证步骤

1. 静态检查：所有模块接口、数据模型和领域包 Manifest 通过 Schema 校验。
2. 单元测试：规则算子、版本窗口、影响分析、融合对齐、引用校验、租户过滤。
3. 集成测试：PostgreSQL、Neo4j、OpenSearch、MinIO、Redis、模型服务全链路。
4. E2E：上传样例资料 → 解析 → 构建图谱 → 规则/模型筛查 → 融合 → 复核 → 报告导出。
5. 故障测试：模型不可用、图库不可用、Worker 中断、索引落后、快照失败。
6. 安全测试：跨租户、越权、敏感字段、提示词注入、查询超时、结果截断、导出审计。
7. 性能测试：按参考负载执行并发筛查、图查询、检索和报告导出。
8. 验收评审：按“验收矩阵”逐项核对证据，形成结论和遗留问题清单。
