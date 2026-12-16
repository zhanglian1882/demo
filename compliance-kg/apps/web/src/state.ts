import { reactive } from 'vue'
import {
  api,
  clearStoredToken,
  getStoredToken,
  storeToken,
  type AuthConfig,
  type MeInfo,
  type Tenant,
} from './api'

const STORAGE_KEY = 'compliance-kg.tenantId'

export const appState = reactive({
  tenants: [] as Tenant[],
  tenantId: localStorage.getItem(STORAGE_KEY) ?? '',
  backendOnline: false,
})

/**
 * 认证状态：
 * - header 模式（默认开发模式）：不需要登录，租户由顶部选择器提供；
 * - token 模式：登录后保存 JWT 与 /v1/auth/me 结果，前端按 permissions 控制入口。
 */
export const authState = reactive({
  token: getStoredToken(),
  config: null as AuthConfig | null,
  me: null as MeInfo | null,
})

export function setTenant(tenantId: string) {
  appState.tenantId = tenantId
  localStorage.setItem(STORAGE_KEY, tenantId)
}

export function currentTenant(): Tenant | undefined {
  return appState.tenants.find((tenant) => tenant.id === appState.tenantId)
}

export function hasPermission(permission: string): boolean {
  // 开发模式（header）后端按 ADMIN 处理，前端不限制入口
  if (authState.config?.authMode !== 'token') return true
  return authState.me?.permissions.includes(permission) ?? false
}

export function isTokenMode(): boolean {
  return authState.config?.authMode === 'token'
}

export async function loadAuthConfig(): Promise<AuthConfig> {
  authState.config = await api.getAuthConfig()
  return authState.config
}

export async function refreshMe(): Promise<void> {
  if (!getStoredToken()) {
    authState.me = null
    return
  }
  try {
    authState.me = await api.getMe()
    if (authState.me.tenantId) setTenant(authState.me.tenantId)
  } catch (error) {
    logout()
    throw error
  }
}

export async function login(payload: {
  tenantId: string
  subject: string
  roles: string[]
  email?: string
  name?: string
}): Promise<void> {
  const result = await api.mockLogin(payload)
  storeToken(result.accessToken)
  authState.token = result.accessToken
  await refreshMe()
}

export function logout(): void {
  clearStoredToken()
  authState.token = ''
  authState.me = null
}

export async function loadTenants(): Promise<void> {
  appState.tenants = await api.listTenants()
  const exists = appState.tenants.some((tenant) => tenant.id === appState.tenantId)
  if (!exists && appState.tenants.length > 0) {
    setTenant(appState.tenants[0].id)
  }
  appState.backendOnline = true
}

/** 创建两个示例租户，便于直接验证租户隔离 */
export async function seedDemoTenants(): Promise<void> {
  const seeds = [
    { name: '甲公司审计部', slug: 'tenant-a' },
    { name: '乙公司审计部', slug: 'tenant-b' },
  ]
  for (const seed of seeds) {
    try {
      await api.createTenant(seed)
    } catch (error) {
      const status = (error as { status?: number }).status
      if (status !== 409) throw error
    }
  }
  await loadTenants()
}
