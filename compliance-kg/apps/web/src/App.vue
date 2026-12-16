<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  appState,
  authState,
  hasPermission,
  isTokenMode,
  loadAuthConfig,
  loadTenants,
  logout,
  refreshMe,
  seedDemoTenants,
  setTenant,
} from './state'

const router = useRouter()
const loading = ref(false)
const seeding = ref(false)

async function refresh() {
  loading.value = true
  try {
    await loadTenants()
  } catch (error) {
    ElMessage.error(`加载租户失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function seed() {
  seeding.value = true
  try {
    await seedDemoTenants()
    ElMessage.success('示例租户已就绪（tenant-a / tenant-b）')
  } catch (error) {
    ElMessage.error(`创建示例租户失败：${(error as Error).message}`)
  } finally {
    seeding.value = false
  }
}

function onUnauthorized() {
  ElMessage.warning('登录已失效或缺少令牌，请重新登录')
  authState.me = null
  if (router.currentRoute.value.path !== '/login') {
    router.push({ path: '/login', query: { redirect: router.currentRoute.value.fullPath } })
  }
}

function onForbidden(event: Event) {
  const detail = (event as CustomEvent<{ message?: string }>).detail
  ElMessage.error(`403 权限不足：${detail?.message ?? '当前角色无此权限'}`)
}

async function boot() {
  await refresh()
  try {
    if (!authState.config) await loadAuthConfig()
    if (authState.token && !authState.me) await refreshMe()
  } catch {
    // 认证配置加载失败不阻塞控制台（页面会显示后端错误）
  }
}

function doLogout() {
  logout()
  router.push('/login')
}

onMounted(() => {
  window.addEventListener('auth:unauthorized', onUnauthorized)
  window.addEventListener('auth:forbidden', onForbidden)
  boot()
})
onUnmounted(() => {
  window.removeEventListener('auth:unauthorized', onUnauthorized)
  window.removeEventListener('auth:forbidden', onForbidden)
})
</script>

<template>
  <el-container class="app-shell">
    <el-header class="app-header">
      <div class="brand">
        <strong>合规知识图谱平台</strong>
        <span>控制台 · 文档、筛查、复核与报告</span>
      </div>
      <nav class="app-nav">
        <router-link to="/">项目列表</router-link>
        <router-link to="/documents">文档与条款</router-link>
        <router-link to="/search">混合检索</router-link>
        <router-link to="/screening">双引擎筛查</router-link>
        <router-link to="/review">人工复核</router-link>
        <router-link to="/reports">报告与导出</router-link>
        <router-link to="/operations">运营统计</router-link>
        <router-link to="/quality">质量闸门</router-link>
        <router-link to="/fusion">融合裁决</router-link>
        <router-link v-if="hasPermission('rule.manage')" to="/rules">规则管理</router-link>
        <router-link to="/findings">筛查与疑点</router-link>
        <router-link to="/changes">版本变更</router-link>
        <router-link to="/graph">图谱视图</router-link>
        <router-link to="/smoke">图库冒烟</router-link>
        <router-link v-if="hasPermission('system.manage')" to="/admin">系统管理</router-link>
      </nav>
      <div class="header-spacer" />
      <div v-if="isTokenMode()" class="auth-area">
        <template v-if="authState.me">
          <el-tag size="small" type="success">{{ authState.me.subject }}</el-tag>
          <el-tag size="small" type="info">{{ authState.me.roles.join(' / ') }}</el-tag>
          <el-button link @click="doLogout">退出</el-button>
        </template>
        <el-button v-else type="primary" link @click="router.push('/login')">登录</el-button>
      </div>
      <div v-else class="tenant-picker">
        <span>当前租户</span>
        <el-select
          :model-value="appState.tenantId"
          placeholder="请选择租户"
          style="width: 220px"
          :loading="loading"
          @change="setTenant"
        >
          <el-option
            v-for="tenant in appState.tenants"
            :key="tenant.id"
            :label="`${tenant.name}（${tenant.slug}）`"
            :value="tenant.id"
          />
        </el-select>
        <el-button v-if="appState.tenants.length === 0" type="primary" link @click="seed">
          {{ seeding ? '创建中…' : '创建示例租户' }}
        </el-button>
        <el-button link @click="refresh">刷新</el-button>
      </div>
    </el-header>

    <el-main class="app-main">
      <el-empty
        v-if="!appState.tenantId"
        description="暂无租户上下文：请先创建或选择租户（后端所有业务接口都必须带租户上下文）"
      />
      <router-view v-else />
    </el-main>

    <el-footer class="app-footer">
      数据经 /v1 接口读取，租户隔离由仓储层 + PostgreSQL RLS 强制；令牌模式按权限点鉴权；
      长任务返回 202，由 worker 异步执行。
    </el-footer>
  </el-container>
</template>
