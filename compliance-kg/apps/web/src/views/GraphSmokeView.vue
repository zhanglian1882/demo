<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type GraphHealth, type GraphNode } from '../api'
import { appState } from '../state'

const health = ref<GraphHealth | null>(null)
const nodes = ref<GraphNode[]>([])
const loading = ref(false)
const writing = ref(false)
const healthError = ref('')

const form = reactive({
  label: 'AuditClause',
  key: 'clause-001',
  title: '示例条款：投标保证金不得超过控制价的 2%',
})

const tenantId = computed(() => appState.tenantId)
const isStubBackend = computed(() => health.value?.backend === 'memory')

async function loadHealth() {
  healthError.value = ''
  try {
    health.value = await api.graphHealth()
  } catch (error) {
    health.value = null
    healthError.value = (error as Error).message
  }
}

async function loadNodes() {
  if (!tenantId.value) return
  loading.value = true
  try {
    nodes.value = await api.listNodes(tenantId.value, form.label.trim() || undefined)
  } catch (error) {
    ElMessage.error(`读取图节点失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function writeNode() {
  if (!form.key.trim()) {
    ElMessage.warning('节点业务标识必填')
    return
  }
  writing.value = true
  try {
    await api.upsertNode(tenantId.value, {
      label: form.label.trim() || 'AuditClause',
      key: form.key.trim(),
      properties: { title: form.title, stage: '投标', packId: 'audit' },
    })
    ElMessage.success('节点已写入图库（MERGE，幂等）')
    await loadNodes()
  } catch (error) {
    ElMessage.error(`写入失败：${(error as Error).message}`)
  } finally {
    writing.value = false
  }
}

async function refresh() {
  await Promise.all([loadHealth(), loadNodes()])
}

watch(tenantId, refresh)
onMounted(refresh)
</script>

<template>
  <div>
    <h2 class="page-title">图谱冒烟</h2>
    <p class="page-subtitle">
      验证图存储连通性、最小写入与按租户读取。节点属性含 tenant_id，读取强制按租户过滤。
    </p>

    <el-alert
      v-if="isStubBackend"
      type="warning"
      show-icon
      :closable="false"
      title="当前为内存桩后端（memory），不是 Neo4j"
      description="本环境没有 Docker / Java，无法启动 Neo4j 5。页面数据仅用于验证接口链路，不能作为图库可用性证据。启动 infra/compose 并设置 GRAPH_BACKEND=neo4j 后重试。"
      style="margin-bottom: 16px"
    />

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <strong>图库连通性</strong>
        <div class="spacer" />
        <el-button size="small" @click="loadHealth">重新检测</el-button>
      </div>
      <el-descriptions v-if="health" :column="3" border size="small">
        <el-descriptions-item label="后端">
          <el-tag :type="isStubBackend ? 'warning' : 'primary'" size="small">
            {{ health.backend }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="可用">
          <el-tag :type="health.available ? 'success' : 'danger'" size="small">
            {{ health.available ? '是' : '否' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="详情">{{ health.detail }}</el-descriptions-item>
      </el-descriptions>
      <el-text v-else type="danger">无法获取图库状态：{{ healthError }}</el-text>
    </el-card>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <strong>写入示例节点</strong>
        <div class="spacer" />
        <el-button size="small" :loading="loading" @click="loadNodes">刷新节点</el-button>
      </div>
      <el-form label-width="96px" style="max-width: 640px">
        <el-form-item label="图标签">
          <el-input v-model="form.label" maxlength="64" />
        </el-form-item>
        <el-form-item label="业务标识">
          <el-input v-model="form.key" maxlength="128" />
        </el-form-item>
        <el-form-item label="标题属性">
          <el-input v-model="form.title" type="textarea" :rows="2" maxlength="300" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="writing" @click="writeNode">写入图库</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never">
      <div class="toolbar">
        <strong>当前租户节点</strong>
        <div class="spacer" />
        <el-text type="info" size="small">共 {{ nodes.length }} 个（最多 20 个）</el-text>
      </div>
      <el-table :data="nodes" :loading="loading" empty-text="当前租户暂无图节点" size="small" stripe>
        <el-table-column prop="label" label="标签" width="140" />
        <el-table-column prop="key" label="业务标识" width="200" />
        <el-table-column label="属性" min-width="320">
          <template #default="{ row }">
            <span class="mono">{{ JSON.stringify(row.properties) }}</span>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>
