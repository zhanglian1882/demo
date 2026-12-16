<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  appState,
  authState,
  loadAuthConfig,
  loadTenants,
  login,
  seedDemoTenants,
  setTenant,
} from '../state'

const route = useRoute()
const router = useRouter()
const loading = ref(false)
const subject = ref('u-auditor')
const email = ref('auditor@example.com')
const name = ref('审计复核人')
const roles = ref<string[]>(['AUDITOR'])
const selectedDemo = ref('')

const isTokenMode = computed(() => authState.config?.authMode === 'token')
const demos = computed(() => authState.config?.demoUsers ?? [])
const redirect = computed(() => (route.query.redirect as string) || '/')

async function boot() {
  loading.value = true
  try {
    if (!authState.config) await loadAuthConfig()
    await loadTenants()
    if (appState.tenants.length === 0) await seedDemoTenants()
    if (appState.tenants.length > 0 && !appState.tenantId) setTenant(appState.tenants[0].id)
  } catch (error) {
    ElMessage.error(`加载认证配置失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

function applyDemo(subjectValue: string) {
  const demo = demos.value.find((item) => item.subject === subjectValue)
  if (!demo) return
  subject.value = demo.subject
  roles.value = [...demo.roles]
  email.value = demo.email
  name.value = demo.name
}

async function submit() {
  if (!appState.tenantId) {
    ElMessage.warning('请选择租户')
    return
  }
  loading.value = true
  try {
    await login({
      tenantId: appState.tenantId,
      subject: subject.value,
      roles: roles.value,
      email: email.value || undefined,
      name: name.value || undefined,
    })
    ElMessage.success('登录成功（本地 Mock IdP 签发令牌）')
    router.push(redirect.value)
  } catch (error) {
    ElMessage.error(`登录失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

onMounted(boot)
</script>

<template>
  <div class="login-page" v-loading="loading">
    <el-card class="login-card">
      <template #header>
        <div class="login-header">
          <strong>合规知识图谱平台 · 登录</strong>
          <el-tag v-if="isTokenMode" type="warning" size="small">OIDC + RBAC</el-tag>
          <el-tag v-else type="info" size="small">开发模式</el-tag>
        </div>
      </template>

      <el-alert
        v-if="!isTokenMode"
        type="info"
        :closable="false"
        show-icon
        title="当前为请求头开发模式（AUTH_MODE=header）"
        description="无需登录，租户由顶部选择器提供；后端按 ADMIN 角色处理。切换到 AUTH_MODE=token 后本页用于令牌登录。"
      />
      <el-button v-if="!isTokenMode" type="primary" @click="router.push('/')">进入控制台</el-button>

      <template v-else>
        <el-alert
          type="warning"
          :closable="false"
          show-icon
          title="本地 Mock IdP（无公网 IdP）"
          description="本环境未接公网 IdP，登录使用本地 Mock IdP 签发的 HS256 测试令牌；生产请配置 OIDC_ISSUER / OIDC_JWKS_URI 并关闭 MOCK_IDP_ENABLED。"
        />
        <el-form label-width="96px" class="login-form" @submit.prevent="submit">
          <el-form-item label="租户">
            <el-select
              :model-value="appState.tenantId"
              placeholder="选择租户"
              style="width: 100%"
              @change="setTenant"
            >
              <el-option
                v-for="tenant in appState.tenants"
                :key="tenant.id"
                :label="`${tenant.name}（${tenant.slug}）`"
                :value="tenant.id"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="演示账号">
            <el-select
              v-model="selectedDemo"
              clearable
              placeholder="选择演示账号自动填充"
              style="width: 100%"
              @change="applyDemo"
            >
              <el-option
                v-for="demo in demos"
                :key="demo.subject"
                :label="`${demo.name}（${demo.roles.join('/')}）`"
                :value="demo.subject"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="用户标识">
            <el-input v-model="subject" maxlength="36" />
          </el-form-item>
          <el-form-item label="角色">
            <el-select v-model="roles" multiple style="width: 100%">
              <el-option label="ADMIN（全部权限）" value="ADMIN" />
              <el-option label="AUDITOR（复核 + 审批）" value="AUDITOR" />
              <el-option label="OPERATOR（复核 + 生成/导出）" value="OPERATOR" />
              <el-option label="VIEWER（只读）" value="VIEWER" />
            </el-select>
          </el-form-item>
          <el-form-item label="显示名">
            <el-input v-model="name" maxlength="120" />
          </el-form-item>
          <el-form-item label="邮箱">
            <el-input v-model="email" maxlength="255" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="loading" @click="submit">登录</el-button>
            <el-button link @click="router.push('/')">返回</el-button>
          </el-form-item>
        </el-form>
      </template>
    </el-card>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  justify-content: center;
  padding-top: 48px;
}
.login-card {
  width: 560px;
}
.login-header {
  display: flex;
  align-items: center;
  gap: 12px;
}
.login-form {
  margin-top: 16px;
}
</style>
