/**
 * 后端接口客户端。
 *
 * 约定：
 * - 所有业务请求都带 X-Tenant-Id（后端强制租户上下文，缺失返回 400）；
 * - 错误统一抛 ApiError，页面直接展示后端返回的中文原因，不在前端猜测。
 */

const BASE = import.meta.env.VITE_API_BASE ?? ''

export interface Tenant {
  id: string
  slug: string
  name: string
  status: string
  createdAt: string
}

export interface Project {
  id: string
  tenantId: string
  name: string
  code: string | null
  description: string | null
  domainPackId: string
  status: string
  createdAt: string
}

export interface Job {
  id: string
  tenantId: string
  projectId: string | null
  jobType: string
  status: 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED'
  payload: Record<string, unknown>
  result: Record<string, unknown> | null
  errorMessage: string | null
  attempts: number
  createdAt: string
  startedAt: string | null
  finishedAt: string | null
}

export interface GraphHealth {
  backend: string
  available: boolean
  detail: string
}

export interface GraphNode {
  tenantId: string
  label: string
  key: string
  properties: Record<string, unknown>
}

// ---- 文档与条款 ----
export interface DocumentVersion {
  id: string
  documentId: string
  versionNo: number
  sha256: string
  sizeBytes: number
  mimeType: string
  originalFilename: string
  parseStatus: 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED'
  pageCount: number | null
  clauseCount: number | null
  parser: string | null
  errorMessage: string | null
  supersedesVersionId: string | null
  createdAt: string
}

export interface DocumentItem {
  id: string
  tenantId: string
  projectId: string
  title: string
  docType: string
  sourceType: string
  currentVersionId: string | null
  createdAt: string
  currentVersion: DocumentVersion | null
  versionCount: number
  versions?: DocumentVersion[]
}

export interface UploadResult {
  documentId: string
  versionId: string | null
  versionNo: number | null
  jobId: string | null
  parseStatus: string
  duplicate: boolean
  links: Record<string, string>
}

export interface ClauseItem {
  id: string
  documentId: string
  versionId: string
  parentId: string | null
  level: number
  clauseType: string
  clauseNo: string
  title: string | null
  content: string
  path: string
  ordinal: number
  page: number | null
  bbox: number[] | null
  children?: ClauseItem[]
}

export interface ClauseEntity {
  entityType: string
  value: string
  normalizedValue: string
  startOffset: number
  endOffset: number
  page: number | null
  bbox: number[] | null
  extractor: string
  confidence: number
}

export interface ClauseTriple {
  tripleStatus: string
  subjectType: string
  subjectValue: string
  predicate: string
  objectType: string
  objectValue: string
  evidence: Array<Record<string, unknown>>
  confidence: number
  extractor: string
}

export interface ClauseDetail extends ClauseItem {
  entities: ClauseEntity[]
  candidateTriples: ClauseTriple[]
  fusedTriples: ClauseTriple[]
}

export interface SubgraphNode {
  label: string
  key: string
  properties: Record<string, unknown>
}

export interface SubgraphEdge {
  type: string
  sourceLabel: string
  sourceKey: string
  targetLabel: string
  targetKey: string
  properties: Record<string, unknown>
}

export interface Subgraph {
  nodes: SubgraphNode[]
  edges: SubgraphEdge[]
  truncated: boolean
  backend: string
  root: { label: string; key: string }
}

// ---- 规则 / 项目事实 / 疑点 ----
export interface RuleVersion {
  id: string
  ruleId: string
  version: string
  name: string
  domainPack: string
  applicableCondition: Record<string, unknown>
  judgementLogic: Record<string, unknown>
  conclusion: Record<string, unknown>
  legalBasis: Record<string, unknown>
  priority: number
  effectiveFrom: string
  effectiveTo: string | null
  status: 'draft' | 'active' | 'disabled'
  checksum: string
  validation: Record<string, unknown>
  createdAt: string
}

export interface RuleDefinition {
  id: string
  ruleId: string
  name: string
  domainPack: string
  status: string
  latestVersion: string | null
  createdAt: string
  updatedAt: string
  versions: RuleVersion[]
}

export interface RuleSummary {
  id: string
  ruleId: string
  name: string
  domainPack: string
  status: string
  latestVersion: string | null
  priority: number | null
  findingType: string | null
  versionCount: number
  createdAt: string
  updatedAt: string
}

export interface RuleIssue {
  code: string
  message: string
  path: string
}

export interface RuleConflict {
  existingRuleId: string
  existingVersion: string | null
  existingPriority: number | null
  candidatePriority: number
  message: string
  overlap: Record<string, unknown>
}

export interface RuleValidationResult {
  valid: boolean
  ruleId?: string | null
  version?: string | null
  errors: RuleIssue[]
  warnings: RuleIssue[]
  conflicts: RuleConflict[]
  dryRun: {
    skipped?: boolean
    reason?: string
    source?: string
    objectCount?: number
    applicableCount?: number
    hitCount?: number
    results?: Array<Record<string, unknown>>
  }
  normalized: Record<string, unknown> | null
}

export interface ProjectFact {
  id: string
  projectId: string
  objectType: string
  objectKey: string
  stage: string | null
  projectType: string | null
  attributes: Record<string, unknown>
  evidence: Array<Record<string, unknown>>
  source: string
  createdAt: string
  updatedAt: string
}

export interface Finding {
  id: string
  projectId: string
  screeningJobId: string | null
  objectType: string
  objectKey: string
  findingType: string
  riskLevel: 'low' | 'medium' | 'high' | 'critical' | string
  description: string
  ruleDefinitionId: string
  ruleVersionId: string
  ruleId: string
  ruleVersion: string
  ruleChecksum: string
  priority: number
  status: string
  ruleSnapshot: Record<string, unknown>
  evidence: Array<Record<string, unknown>>
  createdAt: string
}

export interface InferenceTrace {
  id: string
  projectId: string
  screeningJobId: string | null
  findingId: string | null
  ruleDefinitionId: string
  ruleVersionId: string
  ruleId: string
  ruleVersion: string
  ruleChecksum: string
  objectType: string
  objectKey: string
  findingType: string
  decision: 'SELECTED' | 'SUPPRESSED' | string
  reason: string | null
  suppressedByTraceId: string | null
  stepCount: number
  steps: Array<Record<string, unknown>>
  factSnapshot: Record<string, unknown>
  legalBasis: Array<Record<string, unknown>>
  engine: string
  createdAt: string
}

export interface FindingDetail extends Finding {
  traces: InferenceTrace[]
}

export interface FindingTrace {
  findingId: string
  objectType: string
  objectKey: string
  findingType: string
  selectedTraceId: string | null
  traces: InferenceTrace[]
}

// ---- 条款比对 / 影响 / 变更集 ----
export type ChangeType = 'ADDED' | 'MODIFIED' | 'REPEALED' | 'SPLIT' | 'MERGED'

export interface ClauseDiff {
  id: string
  projectId: string
  documentId: string
  fromVersionId: string
  toVersionId: string
  clauseNo: string
  changeType: ChangeType | string
  fromClauseIds: string[]
  toClauseIds: string[]
  similarity: number
  needsReview: boolean
  reviewStatus: string
  reviewNote: string | null
  reviewedBy: string | null
  reviewedAt: string | null
  detail: Record<string, unknown>
  createdAt: string
  fromTitle: string[]
  toTitle: string[]
  fromContent: string[]
  toContent: string[]
}

export interface VersionCompare {
  documentId: string
  fromVersion: DocumentVersion
  toVersion: DocumentVersion
  summary: Record<string, number>
  diffs: ClauseDiff[]
  needsReview: ClauseDiff[]
}

export interface ImpactItem {
  itemType: string
  objectType: string
  objectId: string | null
  label: string
  count: number
  protected: boolean
  action: string | null
  detail: Record<string, unknown>
}

export interface ImpactPreview {
  documentId: string
  fromVersionId: string
  toVersionId: string
  summary: Record<string, number>
  items: ImpactItem[]
}

export interface ChangeSet {
  id: string
  projectId: string
  documentId: string
  fromVersionId: string
  toVersionId: string
  title: string | null
  status: 'draft' | 'applied' | 'rolled_back' | string
  summary: Record<string, unknown>
  createdBy: string | null
  appliedBy: string | null
  appliedAt: string | null
  rolledBackBy: string | null
  rolledBackAt: string | null
  errorMessage: string | null
  createdAt: string
  updatedAt: string
}

export interface GraphSnapshot {
  id: string
  changeSetId: string
  status: string
  digest: string
  nodeCount: number
  edgeCount: number
  clauseCount: number
  restoredAt: string | null
  createdAt: string
  payload: Record<string, unknown>
}

export interface ChangeSetDetail extends ChangeSet {
  diffs: ClauseDiff[]
  items: ImpactItem[]
  snapshots: GraphSnapshot[]
  indexOutbox: Array<Record<string, unknown>>
}

export interface ChangeSetApplyResult {
  alreadyApplied: boolean
  changeSetId: string
  status: string
  snapshotId: string | null
  stats: Record<string, number>
}

export interface ChangeSetRollbackResult {
  alreadyRolledBack: boolean
  changeSetId: string
  status: string
  snapshotId: string | null
  restored: Record<string, number>
  validityRowsRemoved: number
  validityStatesRestored: number
  indexesReverted: number
  findingsChanged: number
}

// ---- 本体 / 质量闸门 / 融合 ----
export interface ValidationIssue {
  category: 'CONSISTENCY' | 'COMPLETENESS' | 'FORMAT' | string
  errorCode: string
  severity: 'ERROR' | 'WARNING' | string
  message: string
  suggestion: string
  candidateIndex: number | null
  candidateKind: string | null
  entityType: string | null
  entityKey: string | null
  predicate: string | null
  field: string | null
  locator: Record<string, unknown>
}

export interface ValidationReport {
  id: string
  batchId: string | null
  ontologyVersionId: string | null
  attempt: number
  status: 'PASSED' | 'BLOCKED' | string
  errorCount: number
  warningCount: number
  issueCount: number
  summary: Record<string, unknown>
  createdAt: string
  issues: ValidationIssue[]
}

export interface BuildBatch {
  id: string
  projectId: string
  documentId: string | null
  versionId: string | null
  source: string
  sourceName: string | null
  status: 'RECEIVED' | 'BLOCKED' | 'PASSED' | 'PROJECTED' | 'FAILED' | string
  ontologyVersionId: string | null
  validationReportId: string | null
  jobId: string | null
  candidateCount: number
  entityCount: number
  fusedEntityCount: number
  tripleCount: number
  fusedTripleCount: number
  summary: Record<string, unknown>
  errorMessage: string | null
  createdAt: string
  updatedAt: string
}

export interface BuildBatchDetail extends BuildBatch {
  report: ValidationReport | null
  reports: ValidationReport[]
  graph: Record<string, unknown>
}

export interface QualityPrecheck {
  status: 'PASSED' | 'BLOCKED' | string
  ontology: Record<string, unknown>
  report: Record<string, unknown>
  fusion: Record<string, unknown> | null
}

export interface FusionCandidate {
  id: string
  projectId: string
  batchId: string | null
  candidateType: 'ENTITY_MERGE' | 'TRIPLE_CONFLICT' | string
  entityType: string | null
  leftKey: string
  leftLabel: string
  leftPayload: Record<string, unknown>
  rightKey: string
  rightLabel: string
  rightPayload: Record<string, unknown>
  predicate: string | null
  similarity: number
  matchReason: string
  confidence: number
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | string
  decidedBy: string | null
  decidedAt: string | null
  createdAt: string
}

export interface EntityAlias {
  id: string
  projectId: string
  entityType: string
  canonicalKey: string
  aliasValue: string
  normalizedAlias: string
  source: string
  batchId: string | null
  decisionId: string | null
  createdAt: string
}

export interface EntityMergeRecord {
  id: string
  projectId: string
  entityType: string
  canonicalKey: string
  canonicalLabel: string
  mergedCount: number
  mergedValues: string[]
  matchReason: string
  batchId: string | null
  decisionId: string | null
  status: string
  createdAt: string
}

export interface EntityMergeDetail {
  projectId: string
  entityType: string | null
  canonicalKey: string | null
  merges: EntityMergeRecord[]
  aliases: EntityAlias[]
}

export interface OntologyVersion {
  id: string
  domainPack: string
  version: string
  status: string
  checksum: string
  compatibility: Record<string, unknown>
  note: string | null
  publishedAt: string | null
  createdAt: string
}

export interface FusionDecisionResult {
  candidateId: string
  status: string
  decisionId: string
  mergeRecordCreated: number
}

// ---- 混合检索 / 双引擎筛查 / 引用校验 ----
export type RetrievalMode = 'bm25' | 'vector' | 'relation' | 'hybrid'

export interface RetrievalFilters {
  documentIds?: string[]
  versionIds?: string[]
  clauseTypes?: string[]
  validityStatus?: 'ACTIVE' | 'REPEALED' | 'ALL'
}

export interface RetrievalHit {
  clauseId: string
  documentId: string
  documentTitle: string
  versionId: string
  versionNo: number
  clauseNo: string
  clauseType: string
  title: string | null
  snippet: string
  content: string
  page: number | null
  bbox: number[] | null
  paragraphIndex: number | null
  validityStatus: string
  channels: string[]
  channelRanks: Record<string, number>
  scores: Record<string, number>
  score: number
  rrfScore: number | null
  rank: number
  matchedTerms: string[]
}

export interface RetrievalSearchResult {
  runId: string
  query: string
  mode: RetrievalMode | string
  hits: RetrievalHit[]
  diagnostics: Record<string, unknown>
}

export interface RetrievalRun {
  id: string
  projectId: string
  query: string
  mode: string
  filters: Record<string, unknown>
  topK: number
  resultCount: number
  embeddingProvider: string
  isModel: boolean
  elapsedMs: number
  diagnostics: Record<string, unknown>
  createdAt: string
}

export interface EngineState {
  status: 'SUCCEEDED' | 'FAILED' | 'SKIPPED' | string
  error: string | null
  findingCount: number
  durationMs: number
  engine?: string
  provider?: string
  providerName?: string
  isModel?: boolean
  note?: string
}

export interface ScreeningRun {
  id: string
  projectId: string
  jobId: string | null
  asOf: string | null
  status: 'RUNNING' | 'COMPLETED' | 'DEGRADED' | 'FAILED' | string
  provider: string
  providerName: string
  isModel: boolean
  engines: Record<string, EngineState>
  stats: Record<string, unknown>
  fusionSummary: Record<string, unknown>
  errorMessage: string | null
  startedAt: string | null
  finishedAt: string | null
  createdAt: string
}

export interface ModelFinding {
  id: string
  projectId: string
  screeningRunId: string
  jobId: string | null
  provider: string
  providerName: string
  isModel: boolean
  objectType: string
  objectKey: string
  stage: string | null
  findingType: string
  riskLevel: string
  description: string
  confidence: number
  evidence: Array<Record<string, unknown>>
  citationStatus: string
  citationSummary: Record<string, unknown>
  raw: Record<string, unknown>
  createdAt: string
}

export interface CitationIssue {
  code: string
  message: string
  field: string | null
}

export interface CitationCheck {
  id: string
  projectId: string
  screeningRunId: string | null
  fusedFindingId: string | null
  targetType: string
  targetId: string
  clauseId: string | null
  clauseNo: string | null
  documentId: string | null
  versionNo: number | null
  page: number | null
  bbox: number[] | null
  paragraphIndex: number | null
  quote: string | null
  existenceOk: boolean
  consistencyOk: boolean
  coordinateOk: boolean
  accepted: boolean
  issues: CitationIssue[]
  createdAt: string
}

export interface CitationReport {
  scope: string
  scopeId: string
  status: string
  total: number
  accepted: number
  rejected: number
  byCode: Record<string, number>
  checks: CitationCheck[]
}

export interface FusedFinding {
  id: string
  projectId: string
  screeningRunId: string
  jobId: string | null
  stage: string | null
  objectType: string
  objectKey: string
  findingType: string
  riskLevel: string
  description: string
  confidence: number
  status: 'ALIGNED' | 'RULE_ONLY' | 'MODEL_ONLY' | 'CONFLICT' | string
  incomplete: boolean
  requiresReview: boolean
  reviewStatus: string
  conflictLevel: string
  engineStatus: Record<string, EngineState>
  citationStatus: string
  citationSummary: Record<string, unknown>
  ruleFindingIds: string[]
  modelFindingIds: string[]
  evidence: Array<Record<string, unknown>>
  conflict: Record<string, unknown>
  createdAt: string
}

export interface ScreeningRunDetail extends ScreeningRun {
  modelFindings: ModelFinding[]
  fusedFindings: FusedFinding[]
}

export interface FusedFindingDetail extends FusedFinding {
  modelFindings: ModelFinding[]
  citationChecks: CitationCheck[]
}

// ---- 人工复核 / 报告 / 统计 ----
export interface ReviewItem {
  id: string
  projectId: string
  screeningRunId: string
  jobId: string | null
  stage: string | null
  objectType: string
  objectKey: string
  findingType: string
  riskLevel: string
  riskLabel: string | null
  description: string
  confidence: number
  status: string
  incomplete: boolean
  requiresReview: boolean
  reviewStatus: string
  reviewDecision: string
  reviewDecisionLabel: string | null
  reviewNote: string | null
  reviewedBy: string | null
  reviewedAt: string | null
  conflictLevel: string
  engineStatus: Record<string, unknown>
  citationStatus: string
  citationSummary: Record<string, unknown>
  ruleFindingIds: string[]
  modelFindingIds: string[]
  evidence: Array<Record<string, unknown>>
  conflict: Record<string, unknown>
  createdAt: string
  updatedAt: string | null
}

export interface ReviewClause {
  clauseId: string | null
  clauseNo: string | null
  title: string | null
  content: string | null
  page: number | null
  bbox: number[] | null
  paragraphIndex: number | null
  documentId: string | null
  documentTitle: string | null
  versionNo: number | null
  quote: string | null
  quotes: string[]
  resolved: boolean
  reason: string | null
}

export interface ReviewRecordItem {
  id: string
  batchId: string | null
  action: string
  fromStatus: string
  toStatus: string
  opinion: string | null
  actorId: string | null
  snapshot: Record<string, unknown>
  createdAt: string
}

export interface ReviewDetail {
  item: ReviewItem
  clauses: ReviewClause[]
  ruleFindings: Finding[]
  ruleBasis: Array<Record<string, unknown>>
  modelFindings: ModelFinding[]
  traces: InferenceTrace[]
  citationChecks: CitationCheck[]
  history: ReviewRecordItem[]
}

export interface ReviewActionRecord {
  id: string
  batchId: string | null
  action: string
  fromStatus: string
  toStatus: string
  opinion: string | null
  actorId: string | null
  createdAt: string
}

export interface ReviewBatchResult {
  batchId: string
  projectId: string
  action: string
  targetCount: number
  succeededCount: number
  skippedCount: number
  opinion: string | null
  actorId: string | null
  recordIds: string[]
  skipped: Array<Record<string, unknown>>
  records: ReviewActionRecord[]
  createdAt: string
}

export interface ReportTemplate {
  templateId: string
  version: string
  name: string
  reportType: string
  format: string
  description: string | null
  ref: string | null
  digest: string
  variables: Array<Record<string, unknown>>
  sections: Array<Record<string, unknown>>
  exportPolicy: Record<string, unknown>
}

export interface ReportVersionSummary {
  id: string
  reportId: string
  versionNo: number
  digest: string
  note: string | null
  createdBy: string | null
  summary: Record<string, unknown>
  createdAt: string
}

export interface ReportContentColumn {
  key: string
  label: string
  width?: number
}

export interface ReportContentSection {
  id: string
  type: 'cover' | 'key_values' | 'paragraphs' | 'table'
  title: string
  fields?: Array<{ name: string; label: string; value: string }>
  paragraphs?: string[]
  columns?: ReportContentColumn[]
  rows?: Array<Record<string, string>>
}

export interface ReportContent {
  templateId: string
  templateVersion: string
  templateName: string
  reportType: string
  title: string
  generatedAt: string
  sections: ReportContentSection[]
}

export interface ReportVersionDetail extends ReportVersionSummary {
  content: ReportContent
  findingsSnapshot: Array<Record<string, unknown>>
  context: Record<string, unknown>
}

export interface ReportApproval {
  id: string
  reportId: string
  reportVersionId: string | null
  action: string
  fromStatus: string
  toStatus: string
  opinion: string | null
  actorId: string | null
  createdAt: string
}

export interface ReportExport {
  id: string
  projectId: string
  reportId: string
  reportVersionId: string | null
  format: string
  status: string
  fileName: string
  sizeBytes: number
  sha256: string | null
  watermark: string
  fontMode: string | null
  fontEmbedded: boolean
  isOfficial: boolean
  generatedBy: string | null
  errorMessage: string | null
  metadataJson: Record<string, unknown>
  downloadUrl: string | null
  createdAt: string
}

export interface ReportItem {
  id: string
  projectId: string
  templateId: string
  templateVersion: string
  templateDigest: string
  reportType: string
  title: string
  screeningRunId: string | null
  status: string
  versionNo: number
  currentVersionId: string | null
  filters: Record<string, unknown>
  context: Record<string, unknown>
  summary: Record<string, unknown>
  ruleVersionIds: string[]
  createdBy: string | null
  reviewedBy: string | null
  reviewedAt: string | null
  reviewOpinion: string | null
  approvedBy: string | null
  approvedAt: string | null
  approvalOpinion: string | null
  createdAt: string
  updatedAt: string
}

export interface ReportDetail extends ReportItem {
  versions: ReportVersionSummary[]
  approvals: ReportApproval[]
  exports: ReportExport[]
  currentVersion: ReportVersionDetail | null
}

export interface ReportCompare {
  fromVersionId: string
  toVersionId: string
  fromVersionNo: number
  toVersionNo: number
  fromDigest: string
  toDigest: string
  contentChanged: boolean
  summary: Record<string, number>
  added: Array<Record<string, unknown>>
  removed: Array<Record<string, unknown>>
  conclusionChanges: Array<Record<string, unknown>>
}

export interface OperationsStats {
  projectId: string
  runId: string | null
  runStatus: string | null
  screeningDate: string | null
  definitions: Record<string, string>
  totals: Record<string, number>
  ruleHits: { total: number; byRule: Array<Record<string, unknown>> }
  ruleFeedback: Array<Record<string, unknown>>
  distribution: {
    byStage: Record<string, number>
    byType: Record<string, number>
    byRisk: Record<string, number>
    byRiskLabel?: Record<string, number>
    byFusedStatus: Record<string, number>
  }
  highFrequencyEntities: Array<Record<string, unknown>>
  engineConsistency: Record<string, unknown>
  citation: Record<string, unknown>
  reviewRecords: Record<string, number>
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(message: string, status: number, code: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

const TOKEN_KEY = 'compliance-kg.token'

export function getStoredToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? ''
}

export function storeToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearStoredToken(): void {
  localStorage.removeItem(TOKEN_KEY)
}

interface RequestOptions {
  method?: string
  body?: unknown
  tenantId?: string
  anonymous?: boolean
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (options.tenantId) headers['X-Tenant-Id'] = options.tenantId
  const token = getStoredToken()
  if (token && !options.anonymous) headers['Authorization'] = `Bearer ${token}`

  const response = await fetch(`${BASE}${path}`, {
    method: options.method ?? 'GET',
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  })

  const text = await response.text()
  const data = text ? JSON.parse(text) : null

  if (!response.ok) {
    const error = data?.error ?? {}
    if (response.status === 401) {
      clearStoredToken()
      window.dispatchEvent(new CustomEvent('auth:unauthorized'))
    }
    if (response.status === 403) {
      window.dispatchEvent(
        new CustomEvent('auth:forbidden', {
          detail: { message: error.message ?? '权限不足' },
        }),
      )
    }
    throw new ApiError(
      error.message ?? `请求失败（HTTP ${response.status}）`,
      response.status,
      error.code ?? 'HTTP_ERROR',
    )
  }
  return data as T
}

// ---- 认证与系统管理 ----
export interface AuthConfig {
  authMode: 'header' | 'token' | string
  issuer: string
  clientId: string
  redirectUri: string
  audience: string
  scopes: string[]
  mockIdpEnabled: boolean
  jwksEnabled: boolean
  tokenTtl: number
  demoUsers: Array<{ subject: string; name: string; email: string; roles: string[] }>
}

export interface MeInfo {
  subject: string
  tenantId: string
  roles: string[]
  permissions: string[]
  email: string | null
  name: string | null
  authMode: string
  tokenExpiresAt: number | null
}

export interface AdminUser {
  id: string
  tenantId: string
  email: string
  displayName: string
  role: string
  isActive: boolean
  createdAt: string
}

export interface RoleInfo {
  name: string
  permissions: string[]
  displayName: string
}

export interface AuditLogEntry {
  id: string
  tenantId: string
  actorId: string | null
  action: string
  objectType: string
  objectId: string | null
  detail: Record<string, unknown>
  createdAt: string
}

export const api = {
  getAuthConfig: () => request<AuthConfig>('/v1/auth/config', { anonymous: true }),
  mockLogin: (payload: { tenantId: string; subject: string; roles: string[]; email?: string; name?: string }) =>
    request<{ accessToken: string; tokenType: string; expiresIn: number; claims: Record<string, unknown> }>(
      '/v1/auth/mock-login',
      { method: 'POST', body: payload, anonymous: true },
    ),
  getMe: (tenantId?: string) => request<MeInfo>('/v1/auth/me', { tenantId }),
  getSystemInfo: (tenantId: string) =>
    request<{
      version: string
      authMode: string
      database: string
      graphBackend: string
      metricsEnabled: boolean
      mockIdpEnabled: boolean
      tenantId: string
    }>('/v1/system/info', { tenantId }),

  // ---- 系统管理 ----
  listUsers: (tenantId: string) => request<AdminUser[]>('/v1/admin/users', { tenantId }),
  createUser: (
    tenantId: string,
    payload: { email: string; displayName: string; role: string; isActive?: boolean },
  ) => request<AdminUser>('/v1/admin/users', { method: 'POST', body: payload, tenantId }),
  updateUser: (
    tenantId: string,
    userId: string,
    payload: { role?: string; isActive?: boolean },
  ) =>
    request<AdminUser>(`/v1/admin/users/${userId}`, {
      method: 'PATCH',
      body: payload,
      tenantId,
    }),
  listRoles: (tenantId: string) => request<RoleInfo[]>('/v1/admin/roles', { tenantId }),
  listAuditLogs: (
    tenantId: string,
    params: { action?: string; actorId?: string; objectType?: string; limit?: number } = {},
  ) => {
    const query = new URLSearchParams()
    if (params.action) query.set('action', params.action)
    if (params.actorId) query.set('actorId', params.actorId)
    if (params.objectType) query.set('objectType', params.objectType)
    query.set('limit', String(params.limit ?? 100))
    return request<AuditLogEntry[]>(`/v1/admin/audit-logs?${query.toString()}`, { tenantId })
  },

  listTenants: () => request<Tenant[]>('/v1/tenants'),
  createTenant: (payload: { name: string; slug: string }) =>
    request<Tenant>('/v1/tenants', { method: 'POST', body: payload }),

  listProjects: (tenantId: string) =>
    request<Project[]>('/v1/projects', { tenantId }),
  createProject: (
    tenantId: string,
    payload: { name: string; code?: string; description?: string },
  ) => request<Project>('/v1/projects', { method: 'POST', body: payload, tenantId }),

  listJobs: (tenantId: string, projectId?: string) =>
    request<Job[]>(
      `/v1/jobs${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`,
      { tenantId },
    ),
  createJob: (
    tenantId: string,
    projectId: string,
    payload: { jobType: string; payload?: Record<string, unknown> },
  ) => request<Job>(`/v1/projects/${projectId}/jobs`, { method: 'POST', body: payload, tenantId }),

  graphHealth: () => request<GraphHealth>('/v1/graph/health'),
  listNodes: (tenantId: string, label?: string) =>
    request<GraphNode[]>(
      `/v1/graph/nodes?limit=20${label ? `&label=${encodeURIComponent(label)}` : ''}`,
      { tenantId },
    ),
  upsertNode: (
    tenantId: string,
    payload: { label: string; key: string; properties: Record<string, unknown> },
  ) => request<GraphNode>('/v1/graph/nodes', { method: 'POST', body: payload, tenantId }),

  // ---- 文档与条款 ----
  listDocuments: (tenantId: string, projectId?: string) =>
    request<DocumentItem[]>(
      `/v1/documents${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`,
      { tenantId },
    ),
  getDocument: (tenantId: string, documentId: string) =>
    request<DocumentItem>(`/v1/documents/${documentId}`, { tenantId }),
  getClauseTree: (tenantId: string, documentId: string) =>
    request<ClauseItem[]>(`/v1/documents/${documentId}/clauses`, { tenantId }),
  getClause: (tenantId: string, clauseId: string) =>
    request<ClauseDetail>(`/v1/clauses/${clauseId}`, { tenantId }),
  retryVersion: (tenantId: string, documentId: string, versionId: string) =>
    request<UploadResult>(
      `/v1/documents/${documentId}/versions/${versionId}/retry`,
      { method: 'POST', tenantId },
    ),
  uploadDocument: async (
    tenantId: string,
    projectId: string,
    file: File,
    options: { docType?: string; documentId?: string } = {},
  ): Promise<{ status: number; data: UploadResult }> => {
    const form = new FormData()
    form.append('file', file)
    form.append('docType', options.docType ?? 'REGULATION')
    if (options.documentId) form.append('documentId', options.documentId)
    const response = await fetch(`${BASE}/v1/projects/${projectId}/documents`, {
      method: 'POST',
      headers: { 'X-Tenant-Id': tenantId },
      body: form,
    })
    const text = await response.text()
    const data = text ? JSON.parse(text) : null
    if (!response.ok) {
      const error = data?.error ?? {}
      throw new ApiError(
        error.message ?? `上传失败（HTTP ${response.status}）`,
        response.status,
        error.code ?? 'HTTP_ERROR',
      )
    }
    return { status: response.status, data: data as UploadResult }
  },

  // ---- 子图 ----
  documentSubgraph: (tenantId: string, documentId: string, depth = 3) =>
    request<Subgraph>(`/v1/graph/documents/${documentId}/subgraph?depth=${depth}`, { tenantId }),
  clauseSubgraph: (tenantId: string, clauseId: string, depth = 2) =>
    request<Subgraph>(`/v1/graph/clauses/${clauseId}/subgraph?depth=${depth}`, { tenantId }),

  // ---- 规则 ----
  listRules: (tenantId: string, domainPack?: string) =>
    request<RuleSummary[]>(
      `/v1/rules${domainPack ? `?domainPack=${encodeURIComponent(domainPack)}` : ''}`,
      { tenantId },
    ),
  getRule: (tenantId: string, ruleId: string) =>
    request<RuleDefinition>(`/v1/rules/${ruleId}`, { tenantId }),
  createRuleVersion: (tenantId: string, rule: Record<string, unknown>) =>
    request<RuleDefinition>('/v1/rules/versions', { method: 'POST', body: rule, tenantId }),
  validateRule: (
    tenantId: string,
    ruleId: string,
    payload: { rule?: Record<string, unknown>; versionId?: string; sampleFacts?: Array<Record<string, unknown>> },
  ) => request<RuleValidationResult>(`/v1/rules/${ruleId}/validate`, { method: 'POST', body: payload, tenantId }),
  updateRuleStatus: (tenantId: string, ruleId: string, version: string, status: string) =>
    request<RuleDefinition>(`/v1/rules/${ruleId}/versions/${version}/status`, {
      method: 'POST',
      body: { status },
      tenantId,
    }),

  // ---- 项目事实 ----
  listFacts: (tenantId: string, projectId: string) =>
    request<ProjectFact[]>(`/v1/projects/${projectId}/facts`, { tenantId }),
  importFacts: (tenantId: string, projectId: string, facts: Array<Record<string, unknown>>, replace = false) =>
    request<{ projectId: string; imported: number; total: number; replaced: boolean }>(
      `/v1/projects/${projectId}/facts`,
      { method: 'POST', body: { facts, replace }, tenantId },
    ),
  importSampleFacts: (tenantId: string, projectId: string) =>
    request<{ projectId: string; imported: number; total: number; replaced: boolean }>(
      `/v1/projects/${projectId}/facts/sample`,
      { method: 'POST', tenantId },
    ),

  // ---- 筛查与疑点 ----
  createScreening: (
    tenantId: string,
    projectId: string,
    payload: { ruleIds?: string[]; ruleVersionIds?: string[]; asOf?: string } = {},
  ) =>
    request<{ jobId: string; status: string; jobType: string; projectId: string | null }>(
      `/v1/projects/${projectId}/screenings`,
      { method: 'POST', body: payload, tenantId },
    ),
  getJob: (tenantId: string, jobId: string) =>
    request<Job>(`/v1/jobs/${jobId}`, { tenantId }),
  listFindings: (
    tenantId: string,
    params: { projectId?: string; jobId?: string; riskLevel?: string; status?: string } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value) query.set(key, value)
    })
    return request<Finding[]>(`/v1/findings${query.toString() ? `?${query}` : ''}`, { tenantId })
  },
  getFinding: (tenantId: string, findingId: string) =>
    request<FindingDetail>(`/v1/findings/${findingId}`, { tenantId }),
  getFindingTrace: (tenantId: string, findingId: string) =>
    request<FindingTrace>(`/v1/findings/${findingId}/trace`, { tenantId }),

  // ---- 条款比对 / 影响 / 变更集 ----
  compareVersions: (
    tenantId: string,
    documentId: string,
    params: { fromVersionId?: string; toVersionId?: string } = {},
  ) => {
    const query = new URLSearchParams()
    if (params.fromVersionId) query.set('fromVersionId', params.fromVersionId)
    if (params.toVersionId) query.set('toVersionId', params.toVersionId)
    return request<VersionCompare>(
      `/v1/documents/${documentId}/versions/compare${query.toString() ? `?${query}` : ''}`,
      { tenantId },
    )
  },
  previewImpact: (
    tenantId: string,
    documentId: string,
    params: { fromVersionId?: string; toVersionId?: string } = {},
  ) => {
    const query = new URLSearchParams()
    if (params.fromVersionId) query.set('fromVersionId', params.fromVersionId)
    if (params.toVersionId) query.set('toVersionId', params.toVersionId)
    return request<ImpactPreview>(
      `/v1/documents/${documentId}/impact-preview${query.toString() ? `?${query}` : ''}`,
      { tenantId },
    )
  },
  createChangeSet: (
    tenantId: string,
    documentId: string,
    payload: { fromVersionId: string; toVersionId: string; title?: string },
  ) =>
    request<ChangeSetDetail>(`/v1/documents/${documentId}/change-sets`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  listChangeSets: (
    tenantId: string,
    params: { documentId?: string; projectId?: string; status?: string } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value) query.set(key, value)
    })
    return request<ChangeSet[]>(`/v1/change-sets${query.toString() ? `?${query}` : ''}`, {
      tenantId,
    })
  },
  getChangeSet: (tenantId: string, changeSetId: string) =>
    request<ChangeSetDetail>(`/v1/change-sets/${changeSetId}`, { tenantId }),
  applyChangeSet: (tenantId: string, changeSetId: string, force = false) =>
    request<ChangeSetApplyResult>(`/v1/change-sets/${changeSetId}/apply`, {
      method: 'POST',
      body: { force },
      tenantId,
    }),
  rollbackChangeSet: (tenantId: string, changeSetId: string) =>
    request<ChangeSetRollbackResult>(`/v1/change-sets/${changeSetId}/rollback`, {
      method: 'POST',
      tenantId,
    }),
  listSnapshots: (tenantId: string, changeSetId: string) =>
    request<GraphSnapshot[]>(`/v1/change-sets/${changeSetId}/snapshots`, { tenantId }),
  listClauseDiffs: (
    tenantId: string,
    params: {
      documentId?: string
      changeSetId?: string
      needsReview?: boolean
      reviewStatus?: string
      changeType?: string
    } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '') query.set(key, String(value))
    })
    return request<ClauseDiff[]>(`/v1/clause-diffs${query.toString() ? `?${query}` : ''}`, {
      tenantId,
    })
  },
  reviewClauseDiff: (
    tenantId: string,
    diffId: string,
    payload: { decision: 'CONFIRMED' | 'REJECTED'; note?: string; targetClauseIds?: string[] },
  ) =>
    request<ClauseDiff>(`/v1/clause-diffs/${diffId}/review`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),

  // ---- 本体 / 质量闸门 / 融合 ----
  listOntologies: (tenantId: string, domainPack = 'audit') =>
    request<OntologyVersion[]>(
      `/v1/ontologies?domainPack=${encodeURIComponent(domainPack)}`,
      { tenantId },
    ),
  getQualitySample: (tenantId: string, name: 'bad' | 'good') =>
    request<Record<string, unknown>>(`/v1/quality/samples/${name}`, { tenantId }),
  precheckQuality: (
    tenantId: string,
    projectId: string,
    payload: Record<string, unknown>,
  ) =>
    request<QualityPrecheck>(`/v1/projects/${projectId}/quality/precheck`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  createBuildBatch: (
    tenantId: string,
    projectId: string,
    payload: Record<string, unknown>,
  ) =>
    request<BuildBatchDetail>(`/v1/projects/${projectId}/build-batches`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  listBuildBatches: (
    tenantId: string,
    projectId: string,
    params: { status?: string; documentId?: string } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value) query.set(key, value)
    })
    return request<BuildBatch[]>(
      `/v1/projects/${projectId}/build-batches${query.toString() ? `?${query}` : ''}`,
      { tenantId },
    )
  },
  getBuildBatch: (tenantId: string, batchId: string) =>
    request<BuildBatchDetail>(`/v1/build-batches/${batchId}`, { tenantId }),
  getBuildBatchReport: (tenantId: string, batchId: string) =>
    request<ValidationReport>(`/v1/build-batches/${batchId}/report`, { tenantId }),
  rerunBuildBatch: (
    tenantId: string,
    batchId: string,
    payload: Record<string, unknown>,
  ) =>
    request<BuildBatchDetail>(`/v1/build-batches/${batchId}/rerun`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  listFusionCandidates: (
    tenantId: string,
    projectId: string,
    params: { status?: string; candidateType?: string; batchId?: string } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value) query.set(key, value)
    })
    return request<FusionCandidate[]>(
      `/v1/projects/${projectId}/fusion/candidates${query.toString() ? `?${query}` : ''}`,
      { tenantId },
    )
  },
  approveFusionCandidate: (tenantId: string, candidateId: string, reason?: string) =>
    request<FusionDecisionResult>(`/v1/fusion-candidates/${candidateId}/approve`, {
      method: 'POST',
      body: { reason },
      tenantId,
    }),
  rejectFusionCandidate: (tenantId: string, candidateId: string, reason?: string) =>
    request<FusionDecisionResult>(`/v1/fusion-candidates/${candidateId}/reject`, {
      method: 'POST',
      body: { reason },
      tenantId,
    }),
  listEntityMerges: (
    tenantId: string,
    projectId: string,
    params: { entityType?: string; canonicalKey?: string } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value) query.set(key, value)
    })
    return request<EntityMergeDetail>(
      `/v1/projects/${projectId}/fusion/merges${query.toString() ? `?${query}` : ''}`,
      { tenantId },
    )
  },

  // ---- 混合检索 / 双引擎筛查 / 引用校验 ----
  searchRetrieval: (
    tenantId: string,
    projectId: string,
    payload: {
      query: string
      mode: RetrievalMode
      topK?: number
      filters?: RetrievalFilters
    },
  ) =>
    request<RetrievalSearchResult>(`/v1/projects/${projectId}/retrieval/search`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  listRetrievalRuns: (tenantId: string, projectId: string, limit = 20) =>
    request<RetrievalRun[]>(
      `/v1/projects/${projectId}/retrieval/runs?limit=${limit}`,
      { tenantId },
    ),
  createDualScreening: (
    tenantId: string,
    projectId: string,
    payload: {
      provider?: string
      ruleIds?: string[]
      ruleVersionIds?: string[]
      asOf?: string
    } = {},
  ) =>
    request<{ jobId: string; status: string; jobType: string; projectId: string | null }>(
      `/v1/projects/${projectId}/screenings/dual`,
      { method: 'POST', body: payload, tenantId },
    ),
  listScreeningRuns: (
    tenantId: string,
    projectId: string,
    params: { status?: string; limit?: number } = {},
  ) => {
    const query = new URLSearchParams({ projectId })
    Object.entries(params).forEach(([key, value]) => {
      if (value) query.set(key, String(value))
    })
    return request<ScreeningRun[]>(`/v1/screening-runs?${query}`, { tenantId })
  },
  getScreeningRun: (tenantId: string, runId: string) =>
    request<ScreeningRunDetail>(`/v1/screening-runs/${runId}`, { tenantId }),
  listFusedFindings: (
    tenantId: string,
    projectId: string,
    params: {
      status?: string
      riskLevel?: string
      requiresReview?: boolean
      runId?: string
    } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '') {
        query.set(key, String(value))
      }
    })
    return request<FusedFinding[]>(
      `/v1/projects/${projectId}/fused-findings${query.toString() ? `?${query}` : ''}`,
      { tenantId },
    )
  },
  getFusedFinding: (tenantId: string, fusedId: string) =>
    request<FusedFindingDetail>(`/v1/fused-findings/${fusedId}`, { tenantId }),
  getRunCitationReport: (tenantId: string, runId: string) =>
    request<CitationReport>(`/v1/screening-runs/${runId}/citation-report`, {
      tenantId,
    }),
  getFusedCitationReport: (tenantId: string, fusedId: string) =>
    request<CitationReport>(`/v1/fused-findings/${fusedId}/citation-report`, {
      tenantId,
    }),

  // ---- 人工复核 ----
  listReviewItems: (
    tenantId: string,
    projectId: string,
    params: {
      stage?: string
      riskLevel?: string
      reviewStatus?: string
      status?: string
      keyword?: string
      runId?: string
      requiresReview?: boolean
      limit?: number
    } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '') {
        query.set(key, String(value))
      }
    })
    return request<ReviewItem[]>(
      `/v1/projects/${projectId}/review/items${query.toString() ? `?${query}` : ''}`,
      { tenantId },
    )
  },
  getReviewItem: (tenantId: string, findingId: string) =>
    request<ReviewDetail>(`/v1/review/items/${findingId}`, { tenantId }),
  reviewItemAction: (
    tenantId: string,
    findingId: string,
    payload: { action: string; opinion?: string },
  ) =>
    request<{ item: ReviewItem; record: ReviewActionRecord }>(
      `/v1/review/items/${findingId}/actions`,
      { method: 'POST', body: payload, tenantId },
    ),
  batchReview: (
    tenantId: string,
    projectId: string,
    payload: { targetIds: string[]; action: string; opinion?: string },
  ) =>
    request<ReviewBatchResult>(`/v1/projects/${projectId}/review/batch`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  listReviewHistory: (tenantId: string, projectId: string, limit = 100) =>
    request<ReviewRecordItem[]>(
      `/v1/projects/${projectId}/review/history?limit=${limit}`,
      { tenantId },
    ),
  getReviewSummary: (tenantId: string, projectId: string, runId?: string) =>
    request<Record<string, number | string | null>>(
      `/v1/projects/${projectId}/review/summary${runId ? `?runId=${runId}` : ''}`,
      { tenantId },
    ),

  // ---- 报告 ----
  listReportTemplates: (tenantId: string) =>
    request<ReportTemplate[]>('/v1/report-templates', { tenantId }),
  createReport: (
    tenantId: string,
    projectId: string,
    payload: {
      templateId: string
      screeningRunId?: string
      title?: string
      findingIds?: string[]
    },
  ) =>
    request<ReportDetail>(`/v1/projects/${projectId}/reports`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  listReports: (
    tenantId: string,
    projectId: string,
    params: { status?: string; templateId?: string; reportType?: string } = {},
  ) => {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value) query.set(key, value)
    })
    return request<ReportItem[]>(
      `/v1/projects/${projectId}/reports${query.toString() ? `?${query}` : ''}`,
      { tenantId },
    )
  },
  getReport: (tenantId: string, reportId: string) =>
    request<ReportDetail>(`/v1/reports/${reportId}`, { tenantId }),
  regenerateReport: (tenantId: string, reportId: string) =>
    request<ReportDetail>(`/v1/reports/${reportId}/versions`, {
      method: 'POST',
      tenantId,
    }),
  getReportVersion: (tenantId: string, reportId: string, versionId: string) =>
    request<ReportVersionDetail>(`/v1/reports/${reportId}/versions/${versionId}`, {
      tenantId,
    }),
  compareReportVersions: (tenantId: string, reportId: string) =>
    request<ReportCompare>(`/v1/reports/${reportId}/compare`, { tenantId }),
  submitReportReview: (tenantId: string, reportId: string, opinion?: string) =>
    request<ReportDetail>(`/v1/reports/${reportId}/submit-review`, {
      method: 'POST',
      body: { opinion },
      tenantId,
    }),
  reviewReport: (
    tenantId: string,
    reportId: string,
    payload: { decision: 'APPROVE' | 'REJECT'; opinion?: string },
  ) =>
    request<ReportDetail>(`/v1/reports/${reportId}/review`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  approveReport: (
    tenantId: string,
    reportId: string,
    payload: { decision: 'APPROVE' | 'REJECT'; opinion?: string },
  ) =>
    request<ReportDetail>(`/v1/reports/${reportId}/approve`, {
      method: 'POST',
      body: payload,
      tenantId,
    }),
  exportReport: (tenantId: string, reportId: string, format: string) =>
    request<ReportExport>(`/v1/reports/${reportId}/export`, {
      method: 'POST',
      body: { format },
      tenantId,
    }),
  listReportExports: (tenantId: string, projectId: string) =>
    request<ReportExport[]>(`/v1/report-exports?projectId=${projectId}`, {
      tenantId,
    }),
  downloadReportExport: async (tenantId: string, exportId: string) => {
    const response = await fetch(`${BASE}/v1/report-exports/${exportId}/download`, {
      headers: {
        'X-Tenant-Id': tenantId,
        ...(getStoredToken() ? { Authorization: `Bearer ${getStoredToken()}` } : {}),
      },
    })
    if (!response.ok) {
      const text = await response.text()
      const data = text ? JSON.parse(text) : null
      const error = data?.error ?? {}
      throw new ApiError(
        error.message ?? `下载失败（HTTP ${response.status}）`,
        response.status,
        error.code ?? 'HTTP_ERROR',
      )
    }
    const blob = await response.blob()
    const disposition = response.headers.get('Content-Disposition') ?? ''
    const match = /filename\*=UTF-8''([^;]+)/.exec(disposition)
    const fileName = match ? decodeURIComponent(match[1]) : `report-${exportId}`
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = fileName
    anchor.click()
    URL.revokeObjectURL(url)
  },

  // ---- 运营统计 ----
  getOperationsStats: (tenantId: string, projectId: string, runId?: string) =>
    request<OperationsStats>(
      `/v1/projects/${projectId}/operations/stats${runId ? `?runId=${runId}` : ''}`,
      { tenantId },
    ),
}
