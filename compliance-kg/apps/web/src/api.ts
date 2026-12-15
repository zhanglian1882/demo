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
}
