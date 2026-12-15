import { reactive } from 'vue'
import { api, type Tenant } from './api'

const STORAGE_KEY = 'compliance-kg.tenantId'

export const appState = reactive({
  tenants: [] as Tenant[],
  tenantId: localStorage.getItem(STORAGE_KEY) ?? '',
  backendOnline: false,
})

export function setTenant(tenantId: string) {
  appState.tenantId = tenantId
  localStorage.setItem(STORAGE_KEY, tenantId)
}

export function currentTenant(): Tenant | undefined {
  return appState.tenants.find((tenant) => tenant.id === appState.tenantId)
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
