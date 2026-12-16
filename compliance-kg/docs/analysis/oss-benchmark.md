# 同类开源项目对标与差距分析

- 分析对象：`compliance-kg`（本仓库第一至第八阶段的实现，模块化单体 API + Worker + Vue3 控制台）
- 文档日期：2026-12-16
- **数据查询时间：2026-12-16 10:30–11:05（Asia/Shanghai）**，所有 stars / 最近提交 / 许可证均为该时间窗口内抓取
- 数据来源与限制见 [第 1 节](#1-方法与口径)；引用链接见 [第 9 节](#9-引用链接)

## 0. 结论摘要

1. **领域模型是最大差距，不是技术栈**。本项目有 45 张 ORM 表，但没有 `Control / Framework / Requirement / Evidence / Remediation / AuditPlan / AssessmentResult` 这些 GRC 核心实体；`Finding` 只能挂条款与规则，回答不了"这条控制项覆盖哪些条款、证据在哪、整改到哪一步"。对标 CISO Assistant（4,765 stars，AGPL-3.0）与 NIST OSCAL 工具链（compliance-trestle，298 stars，Apache-2.0）可以明确补哪几张表、哪些字段。
2. **唯一实测 FAIL 的能力项是并发写入**：压测 20 并发解析上传出现 8 个 HTTP 500（`database is locked`），错误率 40%；100 并发复核查询 0 错误（p95 589.6 ms）。瓶颈是 SQLite 单写者，不是业务逻辑，必须在 PostgreSQL 上复测后才能宣称达标。
3. **"AI 成分"需要如实降级表述**：向量是 `local-hashing-tfidf-v1`（`is_model=false`，256 维，纯 Python 无 numpy、无 ANN 索引），模型筛查是 `HeuristicModelProvider`（`is_model=false`）。对标 LightRAG / GraphRAG / KAG 的主要可借鉴点是**结构**（schema 约束抽取、概念层对齐、增量写入），不是引入它们的 LLM 调用链。
4. **本项目有一项对标里少见的强项：引用校验**。存在性（clause_id + version）、一致性（引文与正文匹配）、坐标有效性（页码 / bbox / DOCX 段落索引）三项失败即拒绝证据，这在 surveyed 的 26 个项目里没有直接对应的开源实现；CISO Assistant 管证据文件，GraphRAG/LightRAG 只给出来源 chunk，都不校验坐标。应把它当成产品差异点保留并写进对外材料。
5. **规则 DSL 自研成本可控，但缺三样东西**：决策表形态（DMN 式）、规则单测（输入/期望快照）、dry-run / 影子模式。OPA（12,594 stars）的"策略可编译 + 决策日志 + bundle 签名"是低成本可抄的工程约束。
6. **未验证项必须继续标"未验证"**：PostgreSQL RLS（只有离线 DDL 断言）、Neo4j 真实读写（6 个集成用例跳过）、真实 IdP（用本地 Mock IdP）、RS256/JWKS（无 `cryptography`，只有 HS256）、MinIO / OpenSearch（只有 Compose 配置）。
7. **PDF 中文字体是交付级缺陷**：当前走 `STSong-Light` CID 字体、`fontEmbedded=false`，报告是给外部审计对象看的交付物，字体不嵌入会在部分阅读器/打印链路缺字。
8. **许可证风险要提前划线**：CISO Assistant 是 AGPL-3.0（可参考设计，不可复制代码进本项目）；Camunda 8 仓库是 Camunda License 1.0（源码可见、非 OSI 认证，不可作为依赖直接引入）；MinerU 是 Apache-2.0 + 附加商业条款。OPA / Drools / Docling / Qdrant / pgvector / Temporal / Keycloak 等可直接依赖。

---

## 1. 方法与口径

### 1.1 怎么取的数据

| 项 | 做法 | 说明 |
|---|---|---|
| stars | 抓取仓库页面 HTML 中的 `"stargazerCount"` | GitHub REST API（`api.github.com`）在本次查询中返回 `API rate limit exceeded`（未认证 60 次/小时），因此**未使用 API** |
| 许可证 | 仓库页面侧栏的 `data-content="… license"`；识别不到时读仓库 `LICENSE` 文件原文确认 | 例：MinerU 的 `LICENSE.md` 首段写明 "Apache License 2.0 and is subject to the additional terms below"；Camunda 顶层为 `licenses/CAMUNDA-LICENSE-1.0.txt` |
| 最近提交 | 抓取 `/commits.atom`（默认分支）第一条 `<updated>` | 精确到秒，UTC |
| 核心能力 | 仓库 description + README 首段 | **只写抓到的东西**，不做逐功能验证；未验证的推断会标"未核实" |
| 非 GitHub 项目 | 官网页面 | Eramba 通过官网 FAQ 确认许可性质；SimpleRisk 许可依据官网/第三方资料并注明仓库无 LICENSE 文件 |

### 1.2 结论等级

| 标记 | 含义 |
|---|---|
| **实测** | 本项目本次运行/测试产出的数字或结论，可复现（有命令或测试名） |
| **对拍** | 来自对标项目仓库 description / README / 许可证文件的事实 |
| **未核实** | 本次未验证的判断，仅作为假设列出 |
| **查不到** | 公开渠道查不到，不做推测 |

### 1.3 不在范围

- 不做功能级试用：没有部署任何一个对标项目（26 个项目逐一部署不现实），能力对比基于公开文档。
- 不评估商业版能力：Vanta / Drata / Archer / AuditBoard 等闭源产品只在需要说明边界时提及，不进对比表。
- 不因对标结论改动代码：本文档只出差距与建议，实现按 P0/P1/P2 单独排期。

---

## 2. 分类对比表

> 表内"最近提交"为 UTC 时间；"Stars"为 2026-12-16 11:00 前后页面值，会随时间变化。
> "与本项目关系"一列写的是**可借鉴/可依赖/仅参考**，不代表本项目已经具备该能力。

### 2.1 GRC / 合规审计平台

| 项目 | 链接 | 许可证 | Stars | 最近提交 | 核心能力（对拍） | 与本项目关系 |
|---|---|---|---|---|---|---|
| CISO Assistant | [github.com/intuitem/ciso-assistant-community](https://github.com/intuitem/ciso-assistant-community) ｜ [文档](https://intuitem.gitbook.io/ciso-assistant) | AGPL-3.0 | 4,765 | 2026-12-16 00:03 | GRC 一站式平台：风险、AppSec、合规与审计、TPRM、BIA、隐私、报告；200+ 框架与自动控制映射；**Evidence management、risk assessment、remediation tracking**；**Flexible RBAC、SAML/OIDC SSO、Audit log**；API-first；Django + PostgreSQL | **最直接的对标**：补领域模型（控制库/证据/整改）与权限设计的第一参考；AGPL → 只参考设计，不抄代码 |
| SimpleRisk Core | [github.com/simplerisk/code](https://github.com/simplerisk/code) ｜ [官网](https://www.simplerisk.com/) | MPL 2.0（官网与第三方资料；**仓库内未找到 LICENSE 文件**，GitHub 未识别） | 107 | 2026-11-13 16:39 | 老牌开源 GRC：以风险登记（risk register）为中心，PHP + MySQL，无限用户自托管 | 参考"风险登记 + 风险评估打分 + 变更审计"的表结构；规模小，工程约束弱 |
| Eramba Community | [eramba.org](https://www.eramba.org/) ｜ [FAQ（许可）](https://www.eramba.org/faqs) | **非开源**（官网 FAQ：「open code but not open source」，禁止修改/反编译/再分发） | 不适用（**无公开 GitHub 仓库**，`github.com/eramba/eramba` 返回 404） | 官网版本 3.32.2（2026-11-26），非 Git 提交 | 模块化 GRC：风险、合规、审计、供应商，PHP | 仅参考其模块划分与审计工作表结构；**不可引入代码** |
| compliance-trestle | [github.com/oscal-compass/compliance-trestle](https://github.com/oscal-compass/compliance-trestle) | Apache-2.0 | 298 | 2026-12-15 13:31 | 把合规做成代码：基于 NIST OSCAL 管理 catalog / profile / SSP / assessment plan 等模型，Markdown ↔ OSCAL 双向转换，可进 CI | **领域模型与报告底稿的规范来源**；Apache-2.0 可直接依赖 |
| Prowler | [github.com/prowler-cloud/prowler](https://github.com/prowler-cloud/prowler) | Apache-2.0 | 15,461 | 2026-12-15 15:23 | 云安全与合规自动化检查：多云端环境的技术性检查与合规映射，不是审计工作流平台 | 参考"检查项 → 合规框架"的映射粒度；本项目是文档/条款侧，互补而非重叠 |

**这一类的结论**：开源 GRC 的共同骨架是「框架 → 控制项 → 评估 → 证据 → 整改 → 报告」，本项目目前只覆盖了"文档 → 条款 → 规则命中 → 疑点 → 报告"这条线，两者是**正交的两条链**，不是程度差异。补不补是产品决策，但要说清缺口。

### 2.2 知识图谱 / GraphRAG

| 项目 | 链接 | 许可证 | Stars | 最近提交 | 核心能力（对拍） | 与本项目关系 |
|---|---|---|---|---|---|---|
| Microsoft GraphRAG | [github.com/microsoft/graphrag](https://github.com/microsoft/graphrag) | MIT | 37,087 | 2026-12-14 17:07 | 模块化图基 RAG：从文本抽取实体/关系建图，community 检测与摘要，local/global 两类检索 | 参考"社区摘要"用于跨条款主题聚合；**依赖 LLM 全流程**，本项目当前不接大模型 |
| LightRAG | [github.com/HKUDS/LightRAG](https://github.com/HKUDS/LightRAG) | MIT | 41,186 | 2026-12-15 20:49 | 轻量图增强 RAG（EMNLP 2025），强调增量写入与双层检索 | 参考**增量更新与删除**语义（对应本项目 change_set 的图谱重建） |
| OpenSPG / KAG | [github.com/OpenSPG/KAG](https://github.com/OpenSPG/KAG) | Apache-2.0 | 9,226 | 2026-11-19 03:03 | 以 OpenSPG 引擎 + LLM 做**schema 约束的知识构建**、概念语义对齐（缓解 OpenIE 噪声）、逻辑形式引导的混合推理 | **本体与实体对齐的第二参考**：schema 约束 + 概念层对齐，与本项目 ontology + 质量闸门思路同源 |
| Neo4j llm-graph-builder | [github.com/neo4j-labs/llm-graph-builder](https://github.com/neo4j-labs/llm-graph-builder) | Apache-2.0 | 5,342 | 2026-10-23 12:52 | 用 LLM 从非结构化数据建 Neo4j 图 | 参考其"文档 → 图"的作业编排；本项目已自研投影，无需引入 |
| Graphiti (Zep) | [github.com/getzep/graphiti](https://github.com/getzep/graphiti) | Apache-2.0 | 33,584 | 2026-12-15 13:37 | 面向 Agent 的**时序知识图谱**：边带时间有效性，支持冲突与失效 | 参考**双时间维**（生效/失效时间）设计，直接对应本项目条款效力 `supersedes` / `validity_status` |

**这一类的结论**：GraphRAG 系项目的共同前提是"LLM 抽取 + 向量 + 图"，本项目的差异是"规则抽取 + 本体约束 + 人工裁决 + 引用校验"。**不要为了"像 GraphRAG"而引入 LLM 依赖**；可借鉴的是 KAG 的 schema 约束/概念对齐、Graphiti 的时序边、LightRAG 的增量语义。

### 2.3 文档解析与条款抽取

| 项目 | 链接 | 许可证 | Stars | 最近提交 | 核心能力（对拍） | 与本项目关系 |
|---|---|---|---|---|---|---|
| Docling | [github.com/docling-project/docling](https://github.com/docling-project/docling) | MIT | 72,027 | 2026-12-15 09:40 | 多格式解析（PDF/DOCX/PPTX/XLSX…）；**页布局、阅读顺序、表格结构、公式、图片分类**；统一 `DoclingDocument` 表示；**本地/离线执行**；OCR；MCP server | **解析层的首选替换/增强**：本项目痛点正是 DOCX 无 bbox、扫描件无 OCR |
| Unstructured | [github.com/Unstructured-IO/unstructured](https://github.com/Unstructured-IO/unstructured) | Apache-2.0 | 15,973 | 2026-12-15 21:55 | 文档 ETL：把复杂文档转成结构化元素（Title/NarrativeText/Table…） | 参考元素类型体系；重依赖，部署成本高于 Docling |
| MinerU | [github.com/opendatalab/MinerU](https://github.com/opendatalab/MinerU) | **Apache-2.0 + 附加条款**（`LICENSE.md` 自定义商业条款与阈值） | 85,246 | 2026-12-14 05:07 | 复杂 PDF / Office → Markdown/JSON，面向 Agent 流程 | 中文 PDF 能力强；**许可需法务确认后再集成** |
| Marker | [github.com/datalab-to/marker](https://github.com/datalab-to/marker) | Apache-2.0 | 41,270 | 2026-12-15 16:44 | PDF → Markdown + JSON，高精度、速度快 | 可选解析后端；与 Docling 二选一即可 |

> 说明：**条款切分（章/节/条/项）与条款级坐标是这四个项目都不提供的**。它们解决"把 PDF 变成结构化文本 + 位置"，不解决"把文本切成可引用的法规条款并保证引文可回指"。本项目自研的 `clause_split.py` 与引用校验不能被替换，只能把上游解析换掉。

### 2.4 规则引擎

| 项目 | 链接 | 许可证 | Stars | 最近提交 | 核心能力（对拍） | 与本项目关系 |
|---|---|---|---|---|---|---|
| Open Policy Agent (OPA) | [github.com/open-policy-agent/opa](https://github.com/open-policy-agent/opa) | Apache-2.0 | 12,594 | 2026-12-15 22:48 | 通用策略引擎：Rego 声明式语言、决策 API、bundle 分发与签名、决策日志 | **规则工程约束的最佳参考**：可编译、可单测、可审计；不强制引入运行时（本项目对象模型不是 JSON 文档树） |
| Drools | [github.com/apache/incubator-kie-drools](https://github.com/apache/incubator-kie-drools) | Apache-2.0 | 6,350 | 2026-12-15 16:11 | 成熟 RETE 规则引擎，DRL 语言，支持 DMN 决策表 | 参考**决策表/优先级冲突消解**；Java 栈，本项目 Python，不引入（注：`kiegroup/drools` 是 fork，179 stars） |
| Camunda 8 | [github.com/camunda/camunda](https://github.com/camunda/camunda) | **Camunda License 1.0**（`licenses/CAMUNDA-LICENSE-1.0.txt`，源码可见，非 OSI 认证） | 4,387 | 2026-12-15 23:44 | BPMN 流程 + DMN 决策表编排，Zeebe 引擎 | 参考 DMN 决策表与"流程 + 决策"编排；**许可不允许当依赖直接引入** |
| Easy Rules | [github.com/j-easy/easy-rules](https://github.com/j-easy/easy-rules) | MIT | 5,256 | **2021-03-27**（已停滞近 5 年） | 极简 Java 规则引擎（Rule/ Facts/ Rules 三段式） | 仅当"轻量规则 API 长什么样"的参考；**活跃度不足，不选型** |

**这一类的结论**：本项目自研 YAML DSL（五算子 + 字段白名单 + 优先级仲裁 + 版本冻结）方向正确——OPA 的 Rego 与 Drools 的 DRL 都要嵌入宿主对象模型，改造成本高于收益。缺的是**工程化外壳**：决策表语法、规则单测快照、dry-run、规则包签名。

### 2.5 混合检索与向量库

| 项目 | 链接 | 许可证 | Stars | 最近提交 | 核心能力（对拍） | 与本项目关系 |
|---|---|---|---|---|---|---|
| Qdrant | [github.com/qdrant/qdrant](https://github.com/qdrant/qdrant) | Apache-2.0 | 36,055 | 2026-12-15 11:22 | 高性能向量库：HNSW、payload 过滤、多租户集合 | 真实 embedding 落地后的向量后端候选；Rust 服务，运维成本独立 |
| pgvector | [github.com/pgvector/pgvector](https://github.com/pgvector/pgvector) | PostgreSQL License | 24,038 | 2026-12-11 23:04 | PostgreSQL 向量扩展：`vector` 类型、IVFFlat/HNSW 索引、距离算子 | **首选**：正本已在 PostgreSQL，事务内一致、无新增服务 |
| OpenSearch | [github.com/opensearch-project/OpenSearch](https://github.com/opensearch-project/OpenSearch) | Apache-2.0 | 14,154 | 2026-12-16 01:07 | 分布式检索：BM25、kNN、聚合、索引路由 | BM25 的正式替代（现在 `index_outbox` 是占位）；索引路由可承接多租户隔离 |
| Weaviate | [github.com/weaviate/weaviate](https://github.com/weaviate/weaviate) | BSD-3-Clause | 17,000 | 2026-12-15 13:47 | 对象 + 向量混合存储，结构化过滤 | 备选，无强理由不选（多一套服务） |
| Vespa | [github.com/vespa-engine/vespa](https://github.com/vespa-engine/vespa) | Apache-2.0 | 7,216 | 2026-12-15 19:18 | 检索 + 排序 + 向量一体化，强排序表达式 | 参考其"检索与排序统一"的查询模型；运维复杂度超出当前阶段 |

**这一类的结论**：本项目现在是「纯 Python BM25 + 256 维 hash/TF-IDF 向量 + 关系召回 + RRF」，**没有 ANN 索引、没有 numpy**，向量通道是 `O(n·d)` 全量扫描。对标给出的路径很清楚：**pgvector 先落地，OpenSearch 承担 BM25 与聚合，Qdrant 只在向量量级超过单机 PG 时再引入**。

### 2.6 工作流 / 身份 / 报告

| 项目 | 链接 | 许可证 | Stars | 最近提交 | 核心能力（对拍） | 与本项目关系 |
|---|---|---|---|---|---|---|
| Temporal | [github.com/temporalio/temporal](https://github.com/temporalio/temporal) | MIT | 25,092 | 2026-12-15 22:43 | 持久化工作流：代码即流程、活动重试策略、超时、可重放 | **任务可靠性的语义参考**：本项目 Worker 是"轮询 jobs 表 + 先查后改"，缺 SKIP LOCKED、缺重试退避、缺超时回收 |
| Airflow | [github.com/apache/airflow](https://github.com/apache/airflow) | Apache-2.0 | 47,947 | 2026-12-16 02:51 | DAG 调度与运维 UI | 参考其任务状态机与重试 UI；不引入（批调度模型与本项目请求驱动模型不同） |
| Keycloak | [github.com/keycloak/keycloak](https://github.com/keycloak/keycloak) | Apache-2.0 | 38,394 | 2026-12-15 21:05 | 开源 IAM：OIDC/SAML、组织/组/角色、细粒度授权、JWKS 轮换 | **真实 IdP 的第一候选**（当前是本地 Mock IdP）；其 claims 结构（`realm_access.roles`、`groups`）本项目已支持映射 |

**报告/G 类补充**：本轮未找到专注"合规审计报告生成"的活跃开源项目（CISO Assistant 内建报告模块、compliance-trestle 管 OSCAL 文档，都不是独立报告引擎），**此项写"查不到"**，不编造。

---

## 3. compliance-kg 现状基线（用于对照的事实）

| 维度 | 现状（代码/实测） |
|---|---|
| 表数量 | **45 张 ORM 表**（`packages/core/compliance_core/models/*`）；迁移 `0001`–`0008` |
| 领域实体 | tenant / user / project / document / document_version / clause / entity / triple / job / audit_log / rule_definition / rule_version / finding / inference_trace / project_fact / change_set / graph_snapshot / clause_validity / quality / ontology / retrieval / screening / fused_finding / report / review / export |
| 缺失领域实体 | **Control、Framework、Requirement、Risk、Evidence、Remediation、AuditPlan、AssessmentResult、POA&M 全部没有** |
| 图 | `GraphStore` 协议 + Neo4j 5 实现 + memory 桩；节点 `Document/Clause/Entity`，边 `CONTAINS/MENTIONS/SUPERSEDES`；**Neo4j 未连通（6 个集成用例跳过）** |
| 检索 | `compliance_retrieval`：纯 Python BM25、`local-hashing-tfidf-v1` 向量（256 维，`is_model=false`）、关系召回、RRF 融合、引用校验（存在性/一致性/坐标） |
| 规则 | 自研 YAML DSL，五算子、字段白名单、冲突预检、版本冻结（draft/active/disabled）、优先级仲裁 |
| 模型筛查 | `HeuristicModelProvider`（`is_model=false`）+ `NullModelProvider`；双引擎并行、故障隔离、`FusedFinding` 融合 |
| 复核与报告 | 复核工作台（确认/误报/批量/留痕）、报告模板（疑点清单/审计底稿/风险清单）、版本快照与对比、审批前禁止导出、Word/Excel/PDF 导出（水印 + sha256 指纹）、运营统计与误报回流 |
| 权限 | OIDC（本地 Mock IdP）+ PKCE、HS256 校验、claims→角色、4 角色（ADMIN/AUDITOR/OPERATOR/VIEWER）、8 个权限点；**RS256/JWKS 未实现（无 `cryptography`）** |
| 隔离 | 仓储层强制 `tenant_id` + API 跨租户 404（11 个用例）；迁移 `0008` 有 RLS 策略与 FORCE，但**只在 SQLite 上验证了"helper 是 no-op"，PG RLS 未实机验证** |
| 任务 | `jobs` 表 + 单实例 Worker 轮询；`claim_next` 是"先查后改"，代码注释里写明多 Worker 需 `FOR UPDATE SKIP LOCKED`（**未实现**） |
| 观测 | `/metrics`（请求数/延迟/错误、队列、解析耗时、图写入失败、引用拒绝）、traceId 结构化日志、`infra/monitoring/alerts.yml` |
| 实测 | `pytest` **212 passed, 6 skipped**（跳过均为 Neo4j）；压测 100 并发复核 0% 错误 / 20 并发解析 40% 错误 |

---

## 4. 九维度对照

> 需求给了 8 个维度并称"9 维度"，这里补第 9 项「文档解析与溯源」——它是本项目全部证据链的源头，也是对标中差距最容易被低估的一环。

### 4.1 领域模型（控制库、风险登记、证据、整改、审计计划）

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| 框架/标准库 | 无（`domain-packs/audit` 只有本体/规则模板/报告模板） | CISO Assistant 200+ 框架 + 自动控制映射；OSCAL `catalog`/`profile` | **结构性缺失** |
| 控制项 | 无 | CISO Assistant `control`；OSCAL `control` | **结构性缺失** |
| 风险登记 | 无独立实体（只有 Finding 的 riskLevel 字段） | SimpleRisk 以 risk register 为核心；CISO Assistant risk assessment | **结构性缺失** |
| 证据 | 有"条款坐标 + 引文"作为证据，但**没有独立的 Evidence 实体与附件**（`operations/evidence.py` 是"把条款引用还原成正本正文与坐标"的解析层，不是证据文件库） | CISO Assistant Evidence management（附件、导出上限 `EVIDENCE_EXPORT_MAX_SIZE_MB`） | **命名冲突 + 模型缺失**：本项目"证据"= 条款引用，与 GRC 语义的"证据文件"不是一回事，必须改名或分层 |
| 整改 | 无（Finding 有状态但无整改任务、责任人、期限、复验） | CISO Assistant remediation tracking | **结构性缺失** |
| 审计计划 | 无（project 只是项目容器） | 传统 GRC 的 Audit Plan / Engagement | **结构性缺失** |
| 评估结果 | Finding + FusedFinding（按条款/规则） | OSCAL `assessment-plan` / `assessment-results` / POA&M | **粒度不同**：本项目是条款级疑点，缺"控制项级结论" |

**判定**：这是**产品定位级**差距。若 compliance-kg 定位是"文档审计筛查引擎"，可以只做"给 GRC 平台供料"（把 Finding 通过 API 推给 CISO Assistant 类系统）；若定位是"GRC 平台"，则必须补这 7 个实体。**需要产品确认，不能由开发单方面决定**——按团队规则，本条列为待确认需求缺口。

### 4.2 图谱本体与实体融合

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| 本体契约 | `ontology.yaml` 冻结 EntityType/Property/Relation/Constraint，版本发布只允许增量兼容变更 | KAG：schema 约束知识构建 | **思路一致**，本项目在"版本兼容校验"上更严格 |
| 抽取 | 规则抽取（法规名/条款编号/主体/金额/日期/义务/禁止） | GraphRAG/LightRAG/KAG：LLM 抽取 + OpenIE | 召回率上限低（规则覆盖不到的长尾表述会漏），但**确定性可解释**；接入 LLM 后才能比 |
| 实体融合 | 名称规范化 → 强标识归并 → 字符串相似候选 → 人工裁决；写 `entity_aliases`/`entity_merge_records` | KAG：概念语义对齐缓解 OpenIE 噪声 | 本项目是**字符串级**对齐，缺概念层（"甲方/发包人/建设单位"能否判同） |
| 时序 | `supersedes` 边 + `clause_validity`（ACTIVE/REPEALED） | Graphiti：边带生效/失效时间，支持冲突失效 | 本项目有版本链，但**图边没有时间属性**，跨版本查询要拼表 |
| 质量闸门 | 整批拒入（ERROR 不写图），一致性/完整性/格式三类校验 | 无直接对标（GraphRAG 系普遍没有写入前闸门） | **本项目强项**，应保留并文档化 |
| 图库 | Neo4j 适配 + memory 桩；**Neo4j 未验证** | Neo4j llm-graph-builder 生产用法 | 能力就绪度未验证 |

### 4.3 检索与引用校验

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| BM25 | 纯 Python 实现 | OpenSearch / Vespa 工业级 BM25 | 数据量到 `1e3` 条款可用；`1e5` 量级需替换（**未实测，属推算**） |
| 向量 | hash/TF-IDF，256 维，`is_model=false` | pgvector/Qdrant/Weaviate 真向量 + ANN | **不是语义检索**；同义改写召回不了 |
| 关系召回 | 按 clause/entity 关系从图取候选 | GraphRAG local/global、LightRAG 双层 | 方向对，覆盖窄（只有一跳/两跳子图） |
| 融合 | RRF + 去重 + 截断 | Vespa 排序表达式、OpenSearch hybrid | RRF 够用；缺 rerank（无模型） |
| 过滤 | 租户/项目/效力状态 | 各家 payload/filter | 已对齐 |
| **引用校验** | 存在性（clause_id+version 在正本存在）、一致性（引文能在正文匹配）、坐标有效性（页码/bbox/段落索引）；任一失败证据被拒 | **无直接对标**（GraphRAG 给 chunk 不校验坐标；CISO Assistant 不校验引文） | **差异化优势**，但只覆盖"规则/模型给出的引用"，未覆盖"检索结果直接进报告"的路径 |

### 4.4 规则 DSL

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| 语言 | YAML DSL，五算子，字段白名单（`ontology.yaml#ruleFields`） | OPA Rego（声明式、可编译）；Drools DRL；DMN 决策表 | 表达力弱（无聚合、无跨条款组合），但对当前场景够用 |
| 校验 | Schema + 冲突预检 + 版本冻结 | OPA：`opa test`、`opa eval`、bundle 签名 | 缺**规则单测**与**dry-run** |
| 仲裁 | 同对象同疑点类型按 priority 裁决，采纳/抑制都写推理链 | Drools salience / DMN hit policy | 已具备核心语义；缺决策表形态（多条件组合要写多条规则） |
| 版本 | 规则内容不可变，Finding 冻结 `ruleVersionId` + checksum | OPA bundle 版本化 | 思路领先于多数开源实现 |
| 运行 | 纯 Python 解释执行 | RETE / 编译 | 规则数 `1e3` 以内无压力（**未压测**） |

### 4.5 模型筛查

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| Provider 抽象 | `ModelScreeningProvider` 协议 + heuristic + Null | GraphRAG/LightRAG 的 LLM provider 抽象 | 接口在，实现是桩 |
| 真实模型 | **无**（`is_model=false`，明确标注） | 全部 GraphRAG 系依赖 LLM | 如实标注是本项目的诚信底线，也是功能缺口 |
| 结构化输出校验 | 模型 Finding 必须带证据，证据过引用校验否则拒绝 | KAG：schema 约束 + 逻辑形式校验 | 本项目的"证据必过校验"更强；缺"输出结构校验"（JSON schema 约束生成） |
| 双引擎 | 规则 + 模型并行，单边失败降级 `incomplete/degraded`，双失败 FAILED | 无直接对标 | **本项目强项** |

### 4.6 复核与报告闭环

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| 复核工作台 | 疑点列表（按项目/环节/风险/状态筛选）、原文+坐标、规则/模型依据、推理链回放、确认/误报/补充、批量复核、留痕 | CISO Assistant 审计流程；无同粒度开源对标 | 已具备 |
| 报告 | 3 类模板（疑点清单/审计底稿/风险清单）、变量绑定 Finding/复核结论/规则版本/条款出处、快照、审批前禁止导出 | CISO Assistant 报告模块 + Evidence export；compliance-trestle OSCAL 文档 | 模板是**自研变量绑定**，不是通用模板引擎；换版式要改代码 |
| 导出 | Word（python-docx）、Excel（openpyxl）、PDF（reportlab，**CID 字体未嵌入**） | Docling/Pandoc 类工具链 | **PDF 是交付级缺陷** |
| 版本对比 | 新增/移除/结论变化 | 无直接对标 | 已具备 |
| 运营统计 | 规则命中、误报率、分布、高发主体、模型与规则一致性、误报回流 | Prowler 的合规视图 | 已具备；口径需与业务确认 |

### 4.7 多租户与权限

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| 认证 | OIDC 授权码 + PKCE（本地 Mock IdP）、HS256 | Keycloak：OIDC/SAML、MFA、JWKS 轮换 | **RS256/JWKS 未实现**，对接真实 IdP 前必须补 |
| 授权 | 4 角色 + 8 权限点，claims 映射（`roles`/`realm_access.roles`/`groups`） | CISO Assistant Flexible RBAC；Keycloak 组织/组/资源级授权 | 角色是**平台级**，不是租户内可配置；缺资源级（"只能看本项目"） |
| 租户隔离 | 仓储层 `tenant_id` + API 404（11 用例） | CISO Assistant 域隔离；Qdrant collection 隔离 | 应用层扎实；**DB 层 RLS 未验证** |
| 隔离纵深 | 无 OpenSearch 路由 / MinIO 前缀策略（未接入真实服务） | 各家原生多租户 | 待补 |

### 4.8 运维部署

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| 形态 | 单进程 uvicorn + 单 Worker + Vite | Temporal/Airflow 集群；CISO Assistant Docker 一体化 | 单机可跑，**无水平扩展能力** |
| 任务可靠性 | 轮询 + 状态机；**无 SKIP LOCKED、无重试退避、无超时回收** | Temporal：重试策略/超时/可重放 | 关键缺口（也是解析 40% 失败的放大器） |
| 观测 | Prometheus 指标 + traceId 日志 + 告警规则 | 标准实践 | 已具备；缺 OTel 跨服务链路 |
| 依赖服务 | compose 里 PG/Neo4j/Redis/MinIO/OpenSearch **均未启动验证** | — | 只有 SQLite + memory 桩的实测证据 |
| 备份/迁移 | Alembic 0001–0008；无备份脚本 | — | 待补 P2 |

### 4.9 文档解析与溯源（补充维度）

| 项 | 本项目 | 对标 | 差距判定 |
|---|---|---|---|
| PDF | PyMuPDF，行级 bbox，2 页样例通过 | Docling（布局/阅读顺序/表格）、MinerU、Marker | 表格与多栏文档解析弱；**无不规则表格结构化** |
| DOCX | python-docx，段落索引（无 bbox），已写 warning | Docling 给 layout + 表格 | 坐标精度不足，复核工作台只能定位到段落 |
| 扫描件/OCR | 无 | Docling/MinerU 内置 OCR | **缺失** |
| 条款切分 | 自研章/节/条/项 + 物化路径 | 无对标（通用解析器不切法规条款） | 自研是正确的，保留 |
| 溯源 | 条款正文 + 页码/bbox/段落 + 字符偏移 | — | 已具备，且是引用校验的基础 |

---

## 5. 需要修改的地方（差距清单）

### 5.1 架构

| # | 问题 | 证据 | 影响 |
|---|---|---|---|
| A1 | Worker 单实例「先查后改」领取任务，无 `FOR UPDATE SKIP LOCKED`、无租约/超时回收 | `repositories/jobs.py:78-95`（注释自认"Task 7 运维加固项"） | 多 Worker 会重复执行；Worker 崩溃后任务永久 RUNNING |
| A2 | 解析写事务与上传请求共用 SQLite 单写者 | 压测 8×HTTP 500 `database is locked` | 并发接入不可用（实测错误率 40%） |
| A3 | 无重试退避策略（解析失败直接 FAILED） | `apps/worker/worker/main.py` | 瞬时锁冲突被当成业务失败 |
| A4 | 领域模型与 GRC 骨架正交缺失 | 第 4.1 节 | 无法作为 GRC 平台交付，只能当筛查引擎 |
| A5 | "证据"一词双义：条款引用 vs 证据文件 | `operations/evidence.py` 与 GRC Evidence 语义冲突 | 后续接入证据库必然返工，需尽早改名（如 `Citation` / `EvidenceFile`） |

### 5.2 数据模型

| # | 项 | 建议 |
|---|---|---|
| D1 | 新增 `frameworks` / `controls` / `requirements` / `control_mappings` | 对齐 OSCAL `catalog`/`profile` 与 CISO Assistant 的控制映射；`controls` 需要 `framework_id`、`control_no`、`title`、`objective`、`implementation_status` |
| D2 | 新增 `risks`（风险登记） | 风险等级、可能性/影响、责任人、残余风险；与 `findings` 多对多 |
| D3 | 新增 `evidence_files`（证据附件） | 文件 sha256、来源（人工上传/系统导出）、关联 control_assessment；与现有"条款引用"分表 |
| D4 | 新增 `remediations`（整改） | 责任人、期限、状态（待整改/整改中/待复验/关闭）、复验 Finding 关联 |
| D5 | 新增 `audit_plans` / `audit_engagements` | 计划周期、范围（框架/控制项）、执行人、产出报告 |
| D6 | 新增 `assessment_results` | 控制项级结论（符合/部分符合/不符合/不适用）+ 支撑 Finding 列表 → 报告变量直接绑定 |
| D7 | `findings` 增 `control_id` / `requirement_id` 可空外键 | 向后兼容（可空），存量数据不受影响 |
| D8 | 图边加时间属性 | `MENTIONS`/`SUPERSEDES` 带 `effective_from/effective_to`，参考 Graphiti 双时间维 |

### 5.3 依赖选型

| 现状 | 建议 | 理由 | 备选 |
|---|---|---|---|
| 纯 Python BM25 | OpenSearch（BM25 + kNN + 聚合） | 需要真实索引与多租户路由；`index_outbox` 已是占位 | pgvector + PG 全文检索（最小改动） |
| hash/TF-IDF 向量（256 维，无 numpy） | pgvector + 真实 embedding 模型（bge-m3 / multilingual-e5） | 语义召回；避免 `O(n·d)` 全扫 | Qdrant（量级上来后） |
| Neo4j 5（未验证） | 保留 Neo4j 5；若想减少依赖可评估 PG Apache AGE | 现状 Gremlin/Cypher 需求已被 `GraphStore` 抽象隔离 | — |
| 本地文件系统对象存储 | MinIO（compose 已有） | 多副本、预签名 URL、审计 | — |
| 任务：jobs 表轮询 | 先补 SKIP LOCKED + 退避；再评估 Temporal | 语义参考，避免过早引入重型运行时 | Celery + Redis |
| 认证：Mock IdP + HS256 | Keycloak（OIDC/JWKS）+ `cryptography` | 企业 IdP 现实要求 | Azure AD / 内部 IdP |
| PDF：reportlab CID 字体 | reportlab + 嵌入 Noto Sans SC（OFL） | 交付物字体一致性 | WeasyPrint（HTML→PDF，需 pango） |

### 5.4 性能瓶颈（实测）

实测环境：Linux 6.18.5，5 vCPU，Python 3.13.5；单进程 uvicorn；SQLite WAL（`busy_timeout=15s`）；memory 图后端；单 Worker。
命令：`python scripts/loadtest_task7.py --base-url http://127.0.0.1:8000 --review-requests 100 --review-concurrency 100 --parse-requests 20 --parse-concurrency 20 --timeout 240 --job-timeout 400`

| 负载 | 并发 | 完成/请求 | 错误率 | p50 | p95 | p99 | 判定 |
|---|---|---|---|---|---|---|---|
| 复核列表查询 | 100 | 100/100 | 0% | 495.7 ms | 589.6 ms | 594.2 ms | PASS |
| 解析提交（上传） | 20 | 20/20 | **40%（8×500）** | 15,322.9 ms | 120,661.0 ms | 120,687.7 ms | **FAIL** |
| 解析端到端（入队→终态） | — | 12/12 | 0% | 120,946.5 ms | 121,439.0 ms | 121,447.6 ms | 可用但慢 |

瓶颈定位（实测证据）：

1. `/metrics` 中 `http_requests_total{route="/v1/projects/{project_id}/documents",status="500"} 8`；
2. API 日志与 SQLite 返回值均为 `database is locked`——并发上传的读事务升级为写事务时互斥；
3. Worker 的重试逻辑生效：12 个入队任务全部 `SUCCEEDED`，`job_failures_total 0`，说明**失败发生在请求写入侧，不是解析侧**；
4. 复核查询 p50 已 495.7 ms，说明单次查询本身偏重（多表 join + 计数），当前靠连接数堆并发，**到 1000 并发或数据量 10 倍会明显劣化（推算，未实测）**。

其它未压测但可预判的瓶颈（**未实测**）：向量通道全表扫描 `O(n·d)`；引用校验逐条回查条款正本；报告导出一次性在内存生成整份文档。

### 5.5 未验证项（必须继续标注）

| # | 项 | 现状 | 验证前提 |
|---|---|---|---|
| U1 | PostgreSQL RLS 实机生效 | 迁移 `0008` 有策略与 FORCE，但只有**离线 DDL 断言**（39 张表的策略文本、`current_setting`）；SQLite 上 helper 是 no-op（有测试证明） | 需要 PostgreSQL 16 实例 + 非超级用户连接 |
| U2 | Neo4j 真实读写与跨租户隔离 | 6 个集成用例因无 `NEO4J_TEST_URI` 跳过 | 需要 Neo4j 5（Docker/Java） |
| U3 | 真实 IdP 联调 | 本地 Mock IdP（已在文档标注） | 需要 Keycloak 或企业 IdP |
| U4 | RS256/JWKS | 未安装 `cryptography`；只有 HS256 + "未配 JWKS 明确报错" | 安装依赖 + RSA 密钥对 |
| U5 | PostgreSQL 并发压测 | 只在 SQLite 上跑过，40% 失败 | 同上 |
| U6 | MinIO / OpenSearch | 仅 Compose 配置，未接入业务 | 启动服务 |
| U7 | 多 Worker 并发 | 单 Worker | SKIP LOCKED 实现后 |

### 5.6 PDF 中文字体

- 现状：`exporters.py` 使用 `UnicodeCIDFont("STSong-Light")`，导出记录回显 `fontMode=cid:STSong-Light`、`fontEmbedded=false`（代码注释明确"不伪造成已嵌入"）。
- 风险：CID 字体依赖阅读器内置 CMap 与系统字体；跨平台打印、部分 PDF 阅读器、PDF/A 归档会出现缺字或替换字形；对外交付的审计报告属于**长期归档物**。
- 修复：探测 `infra/fonts/NotoSansSC-*.otf` → `TTFont` 嵌入（子集化），回显 `fontEmbedded=true`；缺字体时保持现状并**显式降级提示**，不静默。
- 许可证：Noto Sans SC 为 SIL OFL 1.1，可随包分发（需保留许可证文件）。

### 5.7 向量不是真实 embedding

- 现状：`local-hashing-tfidf-v1`，`is_model=false`，`DEFAULT_DIMENSION=256`，纯 Python，**环境未安装 numpy**。
- 后果：向量通道只有词面重合度，无同义/改写召回（"发包人" vs "甲方" 不相似），与 BM25 高度冗余，RRF 融合增益有限。
- 修复：实现 `EmbeddingProvider` 的真实后端（本地 bge-m3 / multilingual-e5），写入 pgvector `vector(1024)` + HNSW；保留 hash provider 作为离线测试与降级路径，并在 API 响应中回显 `provider/isModel` 字段（现有接口已有该字段，继续保持诚实标注）。

### 5.8 模型筛查是启发式 provider

- 现状：`HeuristicModelProvider`（`is_model=false`）+ `NullModelProvider`（模拟不可用）；测试用 fixture provider 返回带证据的 Finding。
- 后果：`FusedFinding` 的"模型一致性"统计实际是"启发式 vs 规则"的一致性，对外不能表述为"AI 复核"。
- 修复：接入内部 LLM 网关（JSON schema 约束输出 + 证据必填 → 过引用校验），provider 增加 `modelName/version/temperature` 元数据写入 Finding 快照，报告引用时能回指模型版本。

---

## 6. 功能清单（P0 / P1 / P2）

> 每条给：**为什么**（对应第 5 节的差距编号）、**参考项目**、**改动范围**（具体文件）、**验收口径**。
> 未标注"实测"的性能与容量结论均为推算。

### P0（不修就无法对外交付或结论不可信）

#### P0-1 并发写入治理：PostgreSQL 复测 + 队列抢占 + 退避重试

- **为什么**：唯一实测 FAIL 项（20 并发解析 40% 错误，`database is locked`）。上线前必须拿到 PG 上的真实数字。对应 A1/A2/A3、5.4。
- **参考**：Temporal（活动重试/超时语义）、CISO Assistant（Django + PostgreSQL 事务）、pgvector（PG 并发写模型）。
- **改动范围**：
  - `packages/core/compliance_core/db.py`：引擎参数（`pool_size`、`pool_pre_ping`、PG `statement_timeout`、SQLite `busy_timeout` 与 WAL 保持）
  - `packages/core/compliance_core/repositories/jobs.py`：`claim_next` 在 PG 分支走 `SELECT ... FOR UPDATE SKIP LOCKED`，SQLite 分支保持现状并注明仅开发用
  - `packages/ingestion/compliance_ingestion/pipeline.py`：上传请求只做"落对象 + 建版本 + 入队"，解析写库全在 Worker
  - `apps/worker/worker/main.py`：失败重试（指数退避 + 最大次数）、超时任务回收（`RUNNING` 超过阈值置回 `QUEUED`）
  - `scripts/loadtest_task7.py`：支持 `--database-url`，对 PG 复跑
  - `infra/compose/docker-compose.yml`：补 PG 资源与健康检查
- **验收**：PG 16 上 100 并发复核 + 20 并发解析，错误率 0，记录 p50/p95/p99；`database is locked` 归零；多 Worker（2 个）无重复执行（用任务执行计数断言）。

#### P0-2 GRC 领域模型补齐（控制库 / 风险 / 证据 / 整改 / 审计计划 / 评估结果）

- **为什么**：第 4.1 节的 7 个实体全缺。没有它们，报告只能输出"条款级疑点"，无法输出控制项覆盖率与整改状态，产品无法作为 GRC 平台交付。对应 D1–D7。
- **参考**：CISO Assistant（framework/control/evidence/remediation/risk assessment，AGPL → **只参考结构，不复制代码**）、NIST OSCAL（`catalog`/`profile`/`ssp`/`assessment-plan`/`assessment-results`/POA&M，[pages.nist.gov/OSCAL](https://pages.nist.gov/OSCAL/)）、compliance-trestle（Apache-2.0，可直接依赖数据模型约定）。
- **改动范围**：
  - 新增 `packages/core/compliance_core/models/{grc.py}`（或拆 `control.py`/`risk.py`/`evidence.py`）：`frameworks`、`controls`、`requirements`、`control_mappings`、`risks`、`evidence_files`、`remediations`、`audit_plans`、`assessment_results`
  - 新增迁移 `infra/migrations/versions/0009_grc_core.py`（含 `findings.control_id`/`requirement_id` 可空外键、RLS 策略同步）
  - 新增 `apps/api/app/api/{controls,risks,evidence,remediations}.py` + `app/schemas.py` 对应模型
  - `packages/core/compliance_core/repositories/`：新增 `grc.py` 仓储（继承 `TenantScopedRepository`）
  - `domain-packs/audit/ontology/ontology.yaml`：加 Control/Risk/Evidence 实体类型与关系（`Control -COVERS-> Clause`、`Finding -SUPPORTS-> AssessmentResult`）
  - `packages/operations/compliance_operations/templates.py` + `domain-packs/audit/report-templates/*.yaml`：报告变量绑定控制项/整改
  - `apps/web/src/views/`：新增 `ControlsView.vue`、`RisksView.vue`（或并入现有 OperationsView）
- **验收**：一条 Finding 可关联 `control_id` + `requirement_id` + `evidence_file_id`；报告能输出"框架 X 控制项覆盖率 Y%"；跨租户访问 404；迁移在 SQLite 与 PG 离线 DDL 均可执行。

#### P0-3 PDF 中文字体嵌入

- **为什么**：交付级缺陷（5.6）。审计报告要归档，字体不嵌入不可接受。
- **参考**：reportlab `TTFont` 嵌入实践；Docling 的"本地/离线"取向（不依赖外部服务即可产出可归档文件）。
- **改动范围**：`packages/operations/compliance_operations/exporters.py`（字体探测 + 嵌入 + 元数据回显）、`infra/fonts/`（放 Noto Sans SC + OFL 许可文件）、`tests/integration/test_review_reports_api.py`（断言 `fontEmbedded=true`）、`docs/operations/runbook.md`（字体放置说明）。
- **验收**：导出 PDF 的元数据 `fontEmbedded=true`，中文可复制可搜索；未放置字体文件时导出仍成功但记录 `fontEmbedded=false` + 明确提示，不伪造。

#### P0-4 RS256 / JWKS 落地，打通真实 IdP

- **为什么**：企业 IdP 默认 RS256 + JWKS，当前只有 HS256 + Mock IdP，"权限已实现"这句话在有 IdP 的环境里不成立。对应 U3/U4、4.7。
- **参考**：Keycloak（OIDC discovery、JWKS 轮换、`realm_access.roles`/`groups` claims）。
- **改动范围**：`pyproject.toml`（加 `cryptography`）、`packages/security/compliance_security/jwt.py`（RS256 验签、JWKS 缓存 + `kid` 轮换 + 时钟偏差容忍）、`oidc.py`（`.well-known/openid-configuration` 自动发现）、`apps/api/app/config` 环境变量、`tests/unit/test_security_units.py` + 集成用例（本地生成 RSA 密钥对当 JWKS）。
- **验收**：离线 RSA 密钥对签发的令牌可通过验签；`kid` 轮换后新令牌通过、旧 `kid` 明确报错；Keycloak 容器（有 Docker 时）登录端到端通过；无 Docker 时用例显式 skip 并说明。

#### P0-5 PostgreSQL RLS 实机验证 + 新表策略同步

- **为什么**：多租户合规平台的核心控制目前只有离线断言（U1）。同时 P0-2 新增表必须同步 RLS，否则新表成为隔离缺口。
- **参考**：PostgreSQL RLS 官方语义（`ENABLE` + `FORCE` + `current_setting('app.tenant_id')`）；CISO Assistant 的 PG 部署实践。
- **改动范围**：`infra/migrations/versions/0008_tenant_rls.py`（新表纳入）、`packages/security/compliance_security/rls.py`（会话变量注入）、`apps/api/app/deps.py`（每请求设置 `app.tenant_id`）、新增 `tests/integration/test_rls_pg.py`（仅在 `DATABASE_URL` 指向 PG 且非超级用户时运行）。
- **验收**：应用账号（非超级用户、非表属主）跨租户 `SELECT` 返回 0 行、跨租户 `INSERT` 被 `WITH CHECK` 拒绝；`FORCE ROW LEVEL SECURITY` 生效（表属主也受限）。

### P1（影响质量与规模化，但不阻塞首版交付）

#### P1-1 真实向量化 + pgvector ANN

- **为什么**：5.7；向量通道当前与 BM25 冗余。对应 D 类性能与检索质量。
- **参考**：pgvector（`vector(1024)` + HNSW）、Qdrant（过滤 + 多租户）、Vespa（检索/排序统一）。
- **改动范围**：`packages/retrieval/compliance_retrieval/embedding.py`（新增真实 provider，保留 hash provider 作降级）、`vector.py`（改走 SQL 距离查询，去掉全表扫描）、迁移 `0010_pgvector.py`（`CREATE EXTENSION vector` + 索引）、`apps/api/app/api/retrieval.py`（响应回显 `provider/isModel`）。
- **验收**：同义改写查询能召回（构造 20 组对照）；`1e4` 条款下向量查询 p95 < 100 ms（PG 实测）；无扩展时明确降级到 hash provider 并回显。

#### P1-2 解析器可插拔（Docling / MinerU / 现有 PyMuPDF）

- **为什么**：4.9、5.4；表格、多栏、扫描件是审计文档的常态。
- **参考**：Docling（MIT，布局/阅读顺序/表格 + bbox + 离线）、MinerU（中文 PDF 强，**许可需法务确认**）、Marker（Apache-2.0）。
- **改动范围**：`packages/ingestion/compliance_ingestion/parsing.py`（抽 `ParserProvider` 协议 + 三个实现、按 `docType`/扫描检测路由）、`clause_split.py`（接收带表格块结构的中间表示）、`config.py`（`PARSER_BACKEND`）、`tests/unit/test_parsing.py`（同一 PDF 两后端结构一致）。
- **验收**：同一扫描件在 PyMuPDF 后端产出 warning 并降级，在 Docling 后端产出 OCR 文本 + bbox；条款切分结果对两种后端一致率 ≥ 95%。

#### P1-3 规则 DSL 工程化：决策表 / 单测 / dry-run / 签名

- **为什么**：4.4；多条件组合现在要写多条规则，缺回归保护，改规则风险高。对应 A5 之外的规则类缺口。
- **参考**：OPA（`opa test`、bundle 签名、决策日志）、DMN 决策表命中策略（Camunda/Drools 的语义，**不引入其运行时**）。
- **改动范围**：`packages/rules/compliance_rules/dsl.py`（决策表语法）、`validation.py`（单测快照格式）、`engine.py`（`dry_run` 返回命中不写 Finding）、`domain-packs/audit/rule-templates/`（示例决策表）、`packages/core/compliance_core/domain_pack/`（规则包签名进 manifest lock）。
- **验收**：一条决策表覆盖"金额区间 × 主体类型"组合；`dry_run` 不产生 Finding 与推理链；规则包被篡改时加载失败。

#### P1-4 本体分层与实体对齐评分

- **为什么**：4.2；只有字符串相似，缺概念层对齐。
- **参考**：KAG（schema 约束 + 概念语义对齐）、Graphiti（边的时间有效性）。
- **改动范围**：`packages/quality/compliance_quality/{normalize,fusion}.py`（概念层/别名表 + 对齐评分阈值）、`ontology.py`（增 `concept` 层）、`packages/changes/compliance_changes/impact.py`（跨版本按时间有效性过滤）、图 schema 边属性（`effective_from/effective_to`）。
- **验收**："甲方/发包人/建设单位"在配置别名后判定同一实体；跨版本查询只返回当前有效边。

#### P1-5 检索落地 OpenSearch（BM25 + 聚合）

- **为什么**：纯 Python BM25 无法支撑规模与聚合统计；`index_outbox` 目前是"占位而非假成功"。对应 5.3。
- **参考**：OpenSearch（索引路由做租户隔离、BM25、kNN）、Vespa（查询模型）。
- **改动范围**：`packages/retrieval/compliance_retrieval/bm25.py`（保留纯 Python 作降级）、新增 `opensearch.py` 适配、`index_outbox` 消费端（`apps/worker/worker/handlers.py` 增 `index.sync` 作业）、`compliance_changes` 的索引回退语义。
- **验收**：变更集 apply 后索引可查、rollback 后索引回退且 `index_outbox` 状态一致；OpenSearch 不可用时明确降级并标记。

#### P1-6 任务可靠性补齐（多 Worker / 超时回收 / 重试策略）

- **为什么**：A1/A3；与 P0-1 同源但属规模化能力。
- **参考**：Temporal（重试策略、超时、可重放）。
- **改动范围**：`apps/worker/worker/main.py`（租约 + 心跳 + 回收）、`repositories/jobs.py`（`attempts`/`next_retry_at`）、迁移 `0011_job_retry.py`。
- **验收**：2 个 Worker 并发 100 任务无重复执行；杀死 Worker 后 `RUNNING` 任务在阈值内回收；失败任务按退避重试至上限后 FAILED。

#### P1-7 可观测性补齐

- **为什么**：4.8；现有指标够用但缺跨服务链路。
- **参考**：OpenTelemetry 语义约定（标准实践）。
- **改动范围**：`packages/core/compliance_core/{metrics,logging}.py`（OTel span 导出可选）、`infra/monitoring/alerts.yml`（补图写入失败率、解析 p95 阈值）。
- **验收**：一次上传的 API→Worker→图写入在同一 traceId 下可串起；告警规则文件被解析且阈值有测试断言。

### P2（体验与生态）

| # | 功能 | 为什么 | 参考 | 改动范围 |
|---|---|---|---|---|
| P2-1 | OSCAL catalog / 框架库导入器 | 控制库不可能手工录入；OSCAL 是公共数据格式 | compliance-trestle、NIST OSCAL | `packages/core/compliance_core/domain_pack/` 增导入 CLI、`samples/` 放一份最小 OSCAL catalog |
| P2-2 | 报告模板引擎化（docxtpl / markdown→docx） | 现在换版式要改代码 | CISO Assistant 报告与 evidence 导出 | `packages/operations/compliance_operations/templates.py` |
| P2-3 | 证据附件包导出（zip + 清单 + 指纹） | 审计交付常见要求 | CISO Assistant `EVIDENCE_EXPORT_MAX_SIZE_MB` 机制 | `exporters.py` + `reports.py` |
| P2-4 | 资源级权限（"只能看本项目"） | 角色是平台级，粒度不够 | Keycloak Authorization Services | `compliance_security/roles.py` + `deps.py` |
| P2-5 | 报告台账与审计留痕外发（Webhook/SIEM） | 等保/内审要求留痕可外送 | CISO Assistant audit log | `packages/security/compliance_security/audit.py` |
| P2-6 | 前端效率：虚拟滚动、批量操作、键盘流 | 万级疑点列表当前会卡 | —（自研） | `apps/web/src/views/ReviewView.vue`、`ReportsView.vue` |
| P2-7 | 备份与恢复脚本 | 迁移只有 Alembic，无备份 | —（自研） | `scripts/backup.sh`、`docs/operations/runbook.md` |

### 明确不建议做的事

| 不做 | 原因 |
|---|---|
| 引入 GraphRAG / LightRAG 全流程 | 全链依赖 LLM 抽取与社区摘要；本项目当前不接公网大模型，且"规则抽取 + 引用校验"的确定性是卖点 |
| 引入 Camunda 8 做流程编排 | 顶层许可是 Camunda License 1.0（非 OSI），不可作为依赖分发 |
| 引入 Drools / Easy Rules | Java 栈 + 对象模型不匹配；Easy Rules 自 2021-03 起无提交 |
| 把 OPA/Rego 当规则 DSL | Rego 面向 JSON 文档树，本项目规则对象是条款 + 项目事实表，改造成本高于收益；**只借鉴其工程约束** |
| 直接复制 CISO Assistant 代码/框架库 | AGPL-3.0 传染性；只参考表结构与数据格式，框架数据走 OSCAL 公共格式 |

---

## 7. 优先级路线图

```text
阶段 A（P0，先让结论可信）
  A1 并发写入治理      → PG 复测 + SKIP LOCKED + 退避重试        （A1/A2/A3, 5.4）
  A2 RLS 实机验证      → 应用账号跨租户 0 行 + FORCE 生效          （U1）
  A3 RS256/JWKS        → 真实 IdP 可对接                          （U3/U4）
  A4 PDF 字体嵌入      → 交付物可归档                              （5.6）
  A5 GRC 领域模型      → 控制库/风险/证据/整改/审计计划/评估结果    （4.1, 产品确认后启动）
  出口条件：20 个验收场景里"未验证"项 ≤ 1（仅剩 Neo4j 若无 Docker），压测在 PG 上达标

阶段 B（P1，规模化与质量）
  B1 pgvector + 真实 embedding     B2 解析器可插拔（Docling）
  B3 规则决策表/单测/dry-run        B4 本体分层与对齐评分
  B5 OpenSearch BM25/聚合           B6 多 Worker 可靠性
  B7 OTel 链路
  出口条件：1e4 条款下检索 p95 达标；规则改动有回归快照；解析支持扫描件

阶段 C（P2，生态与体验）
  C1 OSCAL/框架库导入   C2 报告模板引擎   C3 证据附件包
  C4 资源级权限         C5 留痕外发       C6 前端效率   C7 备份恢复
```

依赖关系：**A5 依赖产品确认**（定位是"筛查引擎"还是"GRC 平台"）；**B1 依赖 A1**（没有 PG 就没有 pgvector）；**B3 独立**；**C1 依赖 A5**。

---

## 8. 许可证与引入风险

| 项目 | 许可证 | 可否作为依赖 | 备注 |
|---|---|---|---|
| CISO Assistant | AGPL-3.0 | **否**（除非本项目同样 AGPL 开源） | 只参考表结构/流程；框架数据走 OSCAL，不复制其库 |
| Eramba | 专有（源码可见） | 否 | 官网 FAQ 明确禁止修改与再分发 |
| Camunda 8 | Camunda License 1.0 | 否 | 顶层许可证文件即此；模块级许可边界**未核实** |
| MinerU | Apache-2.0 + 附加条款 | **需法务确认** | `LICENSE.md` 有自定义商业阈值条款 |
| compliance-trestle | Apache-2.0 | 是 | 注意其 OSCAL 模型版本与本项目映射 |
| Docling / Marker / OPA / Drools / Qdrant / OpenSearch / Weaviate / Vespa / Temporal / Airflow / Keycloak / GraphRAG / LightRAG / KAG / llm-graph-builder / Graphiti | MIT / Apache-2.0 / BSD-3-Clause | 是 | 保留版权与 NOTICE |
| pgvector | PostgreSQL License | 是 | 类 BSD，宽松 |
| SimpleRisk | MPL 2.0（**仓库无 LICENSE 文件，未在仓库内核实**） | 谨慎 | MPL 是文件级 copyleft，若复制其 PHP 文件需开源该文件 |
| Prowler | Apache-2.0 | 是 | 云侧能力，与本项目不重叠 |

字体：Noto Sans SC 为 SIL OFL 1.1，可随包分发，需保留许可证文本。

---

## 9. 引用链接

**GRC / 合规审计**

- CISO Assistant：https://github.com/intuitem/ciso-assistant-community ｜ 文档 https://intuitem.gitbook.io/ciso-assistant ｜ AGPL-3.0
- SimpleRisk Core：https://github.com/simplerisk/code ｜ 官网 https://www.simplerisk.com/
- Eramba：https://www.eramba.org/ ｜ 许可说明 https://www.eramba.org/faqs
- compliance-trestle：https://github.com/oscal-compass/compliance-trestle
- Prowler：https://github.com/prowler-cloud/prowler
- NIST OSCAL（标准）：https://pages.nist.gov/OSCAL/

**知识图谱 / GraphRAG**

- Microsoft GraphRAG：https://github.com/microsoft/graphrag
- LightRAG：https://github.com/HKUDS/LightRAG
- OpenSPG / KAG：https://github.com/OpenSPG/KAG
- Neo4j llm-graph-builder：https://github.com/neo4j-labs/llm-graph-builder
- Graphiti：https://github.com/getzep/graphiti

**文档解析与条款抽取**

- Docling：https://github.com/docling-project/docling
- Unstructured：https://github.com/Unstructured-IO/unstructured
- MinerU：https://github.com/opendatalab/MinerU
- Marker：https://github.com/datalab-to/marker

**规则引擎**

- Open Policy Agent：https://github.com/open-policy-agent/opa ｜ 文档 https://www.openpolicyagent.org/docs/latest/
- Drools（Apache incubator）：https://github.com/apache/incubator-kie-drools
- Camunda 8：https://github.com/camunda/camunda
- Easy Rules：https://github.com/j-easy/easy-rules

**混合检索与向量库**

- Qdrant：https://github.com/qdrant/qdrant
- pgvector：https://github.com/pgvector/pgvector
- OpenSearch：https://github.com/opensearch-project/OpenSearch
- Weaviate：https://github.com/weaviate/weaviate
- Vespa：https://github.com/vespa-engine/vespa

**工作流 / 身份 / 运维**

- Temporal：https://github.com/temporalio/temporal
- Airflow：https://github.com/apache/airflow
- Keycloak：https://github.com/keycloak/keycloak

---

## 10. 附录：原始抓取数据与查不到项

### 10.1 抓取结果（2026-12-16 10:30–11:05，Asia/Shanghai）

| 仓库 | Stars | 许可证（页面/文件） | 最近提交（UTC） |
|---|---|---|---|
| intuitem/ciso-assistant-community | 4,765 | AGPL-3.0 | 2026-12-16 00:03 |
| simplerisk/code | 107 | 页面未识别（无 LICENSE 文件） | 2026-11-13 16:39 |
| oscal-compass/compliance-trestle | 298 | Apache-2.0 | 2026-12-15 13:31 |
| prowler-cloud/prowler | 15,461 | Apache-2.0 | 2026-12-15 15:23 |
| microsoft/graphrag | 37,087 | MIT | 2026-12-14 17:07 |
| HKUDS/LightRAG | 41,186 | MIT | 2026-12-15 20:49 |
| OpenSPG/KAG | 9,226 | Apache-2.0 | 2026-11-19 03:03 |
| neo4j-labs/llm-graph-builder | 5,342 | Apache-2.0 | 2026-10-23 12:52 |
| getzep/graphiti | 33,584 | Apache-2.0 | 2026-12-15 13:37 |
| docling-project/docling | 72,027 | MIT | 2026-12-15 09:40 |
| Unstructured-IO/unstructured | 15,973 | Apache-2.0 | 2026-12-15 21:55 |
| opendatalab/MinerU | 85,246 | Apache-2.0 + 附加条款 | 2026-12-14 05:07 |
| datalab-to/marker | 41,270 | Apache-2.0 | 2026-12-15 16:44 |
| open-policy-agent/opa | 12,594 | Apache-2.0 | 2026-12-15 22:48 |
| apache/incubator-kie-drools | 6,350 | Apache-2.0 | 2026-12-15 16:11 |
| camunda/camunda | 4,387 | Camunda License 1.0 | 2026-12-15 23:44 |
| j-easy/easy-rules | 5,256 | MIT | 2021-03-27 21:02 |
| qdrant/qdrant | 36,055 | Apache-2.0 | 2026-12-15 11:22 |
| pgvector/pgvector | 24,038 | PostgreSQL License | 2026-12-11 23:04 |
| opensearch-project/OpenSearch | 14,154 | Apache-2.0 | 2026-12-16 01:07 |
| weaviate/weaviate | 17,000 | BSD-3-Clause | 2026-12-15 13:47 |
| vespa-engine/vespa | 7,216 | Apache-2.0 | 2026-12-15 19:18 |
| temporalio/temporal | 25,092 | MIT | 2026-12-15 22:43 |
| apache/airflow | 47,947 | Apache-2.0 | 2026-12-16 02:51 |
| keycloak/keycloak | 38,384 | Apache-2.0 | 2026-12-15 21:05 |

### 10.2 查不到 / 不适用

| 对象 | 情况 |
|---|---|
| Eramba 源码仓库 | `github.com/eramba/eramba` 返回 404；官网为下载与文档，无公开 Git 仓库 → **stars 不适用** |
| SimpleRisk LICENSE | `simplerisk/code` 的 `master` 分支下未找到 `LICENSE/LICENSE.md/LICENSE.txt`；GitHub 未识别许可证 → 许可依据官网与第三方资料，标为**未在仓库内核实** |
| `simplerisk/simplerisk` | 页面 description 已指向 `simplerisk/code`（"Contribute to simplerisk/code"），两处 stars 均为 107 → 判断为同一代码仓的旧入口，本文档统一引用 `simplerisk/code` |
| `kiegroup/drools` | 是 `apache/incubator-kie-drools` 的 fork（179 stars），不作为上游 |
| "合规审计报告生成"独立开源项目 | 本轮检索未找到活跃独立项目（CISO Assistant 内建、trestle 管 OSCAL 文档）→ **查不到** |
| 各对标项目的多租户实现细节（是否 RLS、是否有资源级权限） | 未逐仓库核实源码 → **未核实**，本文档只按公开 README/官网描述归类 |
| Camunda 8 模块级许可证边界 | 只确认顶层 `licenses/CAMUNDA-LICENSE-1.0.txt`，未逐模块核实 |
| GitHub REST API | 本次 `api.github.com` 返回 `API rate limit exceeded`（未认证）→ 改用仓库页面与 `commits.atom`，数值口径一致 |

### 10.3 复现方式

```bash
# stars
curl -sL https://github.com/<owner>/<repo> | grep -o '"stargazerCount":[0-9]*' | head -1
# 许可证（页面侧栏）
curl -sL https://github.com/<owner>/<repo> | grep -o 'data-content="[^"]*license"' | head -2
# 最近提交
curl -sL https://github.com/<owner>/<repo>/commits.atom | grep -o '<updated>[^<]*' | head -1
```

本项目侧的实测证据入口：`docs/acceptance/final.md`（20 场景矩阵与压测数据）、`docs/acceptance/stage8.md`（安全与运维）、`scripts/loadtest_task7.py`（压测脚本）。
