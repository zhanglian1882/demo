<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { appState, loadTenants, seedDemoTenants, setTenant } from './state'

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

onMounted(refresh)
</script>

<template>
  <el-container class="app-shell">
    <el-header class="app-header">
      <div class="brand">
        <strong>合规知识图谱平台</strong>
        <span>第一阶段控制台 · 项目、文档与图谱</span>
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
        <router-link to="/rules">规则管理</router-link>
        <router-link to="/findings">筛查与疑点</router-link>
        <router-link to="/changes">版本变更</router-link>
        <router-link to="/graph">图谱视图</router-link>
        <router-link to="/smoke">图库冒烟</router-link>
      </nav>
      <div class="header-spacer" />
      <div class="tenant-picker">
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
        description="暂无租户上下文：请先创建或选择租户（后端所有业务接口都必须带 X-Tenant-Id）"
      />
      <router-view v-else />
    </el-main>

    <el-footer class="app-footer">
      数据经 /v1 接口读取，租户隔离由后端仓储层强制；长任务返回 202，由 worker 异步执行。
    </el-footer>
  </el-container>
</template>
