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

interface RequestOptions {
  method?: string
  body?: unknown
  tenantId?: string
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (options.tenantId) headers['X-Tenant-Id'] = options.tenantId

  const response = await fetch(`${BASE}${path}`, {
    method: options.method ?? 'GET',
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  })

  const text = await response.text()
  const data = text ? JSON.parse(text) : null

  if (!response.ok) {
    const error = data?.error ?? {}
    throw new ApiError(
      error.message ?? `请求失败（HTTP ${response.status}）`,
      response.status,
      error.code ?? 'HTTP_ERROR',
    )
  }
  return data as T
}

export const api = {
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
}
