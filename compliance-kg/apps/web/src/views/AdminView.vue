<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type AdminUser, type AuditLogEntry, type RoleInfo } from '../api'
import { appState, authState, hasPermission, loadTenants } from '../state'

const activeTab = ref('users')
const loading = ref(false)
const users = ref<AdminUser[]>([])
const roles = ref<RoleInfo[]>([])
const logs = ref<AuditLogEntry[]>([])
const systemInfo = ref<Record<string, unknown> | null>(null)

const auditFilter = ref({ action: '', actorId: '', objectType: '', limit: 100 })
const createDialog = ref(false)
const createForm = ref({ email: '', displayName: '', role: 'AUDITOR', isActive: true })

const tenantId = computed(() => authState.me?.tenantId || appState.tenantId)
const allowed = computed(() => hasPermission('system.manage'))
const actionPresets = [
  'auth.login.succeeded',
  'auth.login.failed',
  'auth.token.issued',
  'auth.role.changed',
  'auth.user.created',
  'auth.user.updated',
  'rule.version.created',
  'rule.status.changed',
  'report.exported',
  'report.export.downloaded',
  'graph.write.failed',
]

async function guard() {
  if (!tenantId.value) {
    await loadTenants()
    if (!tenantId.value && appState.tenants.length > 0) {
      appState.tenantId = appState.tenants[0].id
    }
  }
}

async function loadUsers() {
  if (!tenantId.value) return
  loading.value = true
  try {
    users.value = await api.listUsers(tenantId.value)
  } catch (error) {
    ElMessage.error(`加载用户失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function loadRoles() {
  if (!tenantId.value) return
  try {
    roles.value = await api.listRoles(tenantId.value)
  } catch (error) {
    ElMessage.error(`加载角色失败：${(error as Error).message}`)
  }
}

async function loadLogs() {
  if (!tenantId.value) return
  loading.value = true
  try {
    logs.value = await api.listAuditLogs(tenantId.value, {
      action: auditFilter.value.action || undefined,
      actorId: auditFilter.value.actorId || undefined,
      objectType: auditFilter.value.objectType || undefined,
      limit: auditFilter.value.limit,
    })
  } catch (error) {
    ElMessage.error(`加载审计日志失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function loadSystemInfo() {
  if (!tenantId.value) return
  try {
    systemInfo.value = await api.getSystemInfo(tenantId.value)
  } catch (error) {
    systemInfo.value = { error: (error as Error).message }
  }
}

async function createUser() {
  if (!tenantId.value) return
  try {
    await api.createUser(tenantId.value, createForm.value)
    ElMessage.success('用户已创建')
    createDialog.value = false
    createForm.value = { email: '', displayName: '', role: 'AUDITOR', isActive: true }
    await loadUsers()
  } catch (error) {
    ElMessage.error(`创建失败：${(error as Error).message}`)
  }
}

async function changeRole(user: AdminUser, role: string) {
  if (!tenantId.value) return
  try {
    await api.updateUser(tenantId.value, user.id, { role })
    ElMessage.success('角色已更新（已写审计日志）')
    await loadUsers()
  } catch (error) {
    ElMessage.error(`更新失败：${(error as Error).message}`)
  }
}

async function toggleActive(user: AdminUser) {
  if (!tenantId.value) return
  try {
    await api.updateUser(tenantId.value, user.id, { isActive: !user.isActive })
    await loadUsers()
  } catch (error) {
    ElMessage.error(`更新失败：${(error as Error).message}`)
  }
}

onMounted(async () => {
  await guard()
  if (!allowed.value) return
  await Promise.all([loadUsers(), loadRoles(), loadLogs(), loadSystemInfo()])
})
</script>

<template>
  <div v-if="!allowed" class="admin-page">
    <el-result icon="warning" title="403 权限不足" sub-title="系统管理需要 system.manage 权限（仅 ADMIN 角色）">
      <template #extra>
        <el-alert
          type="info"
          :closable="false"
          title="当前登录主体"
          :description="`角色：${authState.me?.roles.join(' / ') || '开发模式（ADMIN）'}；权限：${authState.me?.permissions.length ?? '全部'}`"
        />
      </template>
    </el-result>
  </div>

  <div v-else class="admin-page" v-loading="loading">
    <div class="admin-head">
      <h2>系统管理</h2>
      <el-descriptions v-if="systemInfo" :column="4" size="small" border>
        <el-descriptions-item label="认证模式">{{ systemInfo.authMode }}</el-descriptions-item>
        <el-descriptions-item label="数据库">{{ systemInfo.database }}</el-descriptions-item>
        <el-descriptions-item label="图后端">{{ systemInfo.graphBackend }}</el-descriptions-item>
        <el-descriptions-item label="Mock IdP">{{ systemInfo.mockIdpEnabled ? '启用' : '关闭' }}</el-descriptions-item>
      </el-descriptions>
    </div>

    <el-tabs v-model="activeTab">
      <el-tab-pane label="用户" name="users">
        <div class="toolbar">
          <el-button type="primary" @click="createDialog = true">新建用户</el-button>
          <el-button @click="loadUsers">刷新</el-button>
        </div>
        <el-table :data="users" size="small" border>
          <el-table-column prop="email" label="邮箱" min-width="200" />
          <el-table-column prop="displayName" label="显示名" width="140" />
          <el-table-column label="角色" width="180">
            <template #default="{ row }">
              <el-select
                :model-value="row.role"
                size="small"
                @change="(value: string) => changeRole(row, value)"
              >
                <el-option v-for="role in roles" :key="role.name" :label="role.name" :value="role.name" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="row.isActive ? 'success' : 'info'" size="small">
                {{ row.isActive ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="120">
            <template #default="{ row }">
              <el-button link type="primary" @click="toggleActive(row)">
                {{ row.isActive ? '停用' : '启用' }}
              </el-button>
            </template>
          </el-table-column>
          <el-table-column prop="createdAt" label="创建时间" width="190" />
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="角色与权限" name="roles">
        <el-table :data="roles" size="small" border>
          <el-table-column prop="name" label="角色" width="120" />
          <el-table-column prop="displayName" label="说明" min-width="220" />
          <el-table-column label="权限点" min-width="360">
            <template #default="{ row }">
              <el-tag v-for="item in row.permissions" :key="item" size="small" class="perm-tag">
                {{ item }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="审计日志" name="audit">
        <div class="toolbar">
          <el-select v-model="auditFilter.action" clearable placeholder="动作" style="width: 240px">
            <el-option v-for="item in actionPresets" :key="item" :label="item" :value="item" />
          </el-select>
          <el-input v-model="auditFilter.actorId" placeholder="操作人 ID" style="width: 180px" clearable />
          <el-input v-model="auditFilter.objectType" placeholder="对象类型" style="width: 160px" clearable />
          <el-button type="primary" @click="loadLogs">查询</el-button>
          <el-button @click="loadLogs">刷新</el-button>
        </div>
        <el-table :data="logs" size="small" border>
          <el-table-column prop="createdAt" label="时间" width="200" />
          <el-table-column prop="action" label="动作" width="220" />
          <el-table-column prop="actorId" label="操作人" width="140" />
          <el-table-column prop="objectType" label="对象" width="140" />
          <el-table-column prop="objectId" label="对象 ID" width="240" />
          <el-table-column label="详情" min-width="260">
            <template #default="{ row }">
              <code class="detail">{{ JSON.stringify(row.detail) }}</code>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="createDialog" title="新建用户" width="520px">
      <el-form label-width="96px">
        <el-form-item label="邮箱">
          <el-input v-model="createForm.email" placeholder="name@example.com" />
        </el-form-item>
        <el-form-item label="显示名">
          <el-input v-model="createForm.displayName" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="createForm.role" style="width: 100%">
            <el-option v-for="role in roles" :key="role.name" :label="role.name" :value="role.name" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" @click="createUser">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.admin-page {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.admin-head {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.toolbar {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
  align-items: center;
}
.perm-tag {
  margin: 2px 4px 2px 0;
}
.detail {
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
