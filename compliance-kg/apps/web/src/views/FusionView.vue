<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  api,
  type EntityMergeDetail,
  type FusionCandidate,
  type Project,
} from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const candidates = ref<FusionCandidate[]>([])
const merges = ref<EntityMergeDetail | null>(null)
const statusFilter = ref('PENDING')
const typeFilter = ref('')
const loading = ref(false)
const acting = ref(false)

const dialogVisible = ref(false)
const current = ref<FusionCandidate | null>(null)

const tenantId = computed(() => appState.tenantId)
const statusTags: Record<string, string> = {
  PENDING: 'warning',
  APPROVED: 'success',
  REJECTED: 'info',
  AUTO_MERGED: 'success',
}
const typeLabels: Record<string, string> = {
  ENTITY_MERGE: '实体合并',
  TRIPLE_CONFLICT: '三元组冲突',
}

function statusTag(status: string) {
  return statusTags[status] ?? 'info'
}

function formatTime(value: string | null | undefined) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

function pretty(payload: Record<string, unknown>) {
  return JSON.stringify(payload ?? {}, null, 2)
}

async function loadProjects() {
  if (!tenantId.value) return
  try {
    projects.value = await api.listProjects(tenantId.value)
    if (!projectId.value && projects.value.length > 0) {
      projectId.value = projects.value[0].id
    }
  } catch (error) {
    ElMessage.error(`加载项目失败：${(error as Error).message}`)
  }
}

async function loadCandidates() {
  if (!tenantId.value || !projectId.value) return
  loading.value = true
  try {
    candidates.value = await api.listFusionCandidates(tenantId.value, projectId.value, {
      status: statusFilter.value || undefined,
      candidateType: typeFilter.value || undefined,
    })
  } catch (error) {
    ElMessage.error(`加载融合候选失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function loadMerges() {
  if (!tenantId.value || !projectId.value) return
  try {
    merges.value = await api.listEntityMerges(tenantId.value, projectId.value)
  } catch (error) {
    ElMessage.error(`加载实体合并记录失败：${(error as Error).message}`)
  }
}

function openDetail(row: FusionCandidate) {
  current.value = row
  dialogVisible.value = true
}

async function decide(row: FusionCandidate, decision: 'approve' | 'reject') {
  const action = decision === 'approve' ? '批准合并' : '驳回'
  let reason = ''
  try {
    const result = await ElMessageBox.prompt(
      `确认${action}候选 ${row.leftKey} ↔ ${row.rightKey}？可填写裁决说明。`,
      `${action}融合候选`,
      { confirmButtonText: action, cancelButtonText: '取消', inputPlaceholder: '裁决说明（可选）' },
    )
    reason = result.value || ''
  } catch {
    return
  }
  acting.value = true
  try {
    if (decision === 'approve') {
      await api.approveFusionCandidate(tenantId.value, row.id, reason)
      ElMessage.success('已批准，实体别名与合并记录已写入')
    } else {
      await api.rejectFusionCandidate(tenantId.value, row.id, reason)
      ElMessage.success('已驳回，候选保持独立实体')
    }
    dialogVisible.value = false
    await Promise.all([loadCandidates(), loadMerges()])
  } catch (error) {
    ElMessage.error(`${action}失败：${(error as Error).message}`)
  } finally {
    acting.value = false
  }
}

watch([projectId, statusFilter, typeFilter], () => {
  loadCandidates()
  loadMerges()
})
onMounted(async () => {
  await loadProjects()
  await Promise.all([loadCandidates(), loadMerges()])
})
</script>

<template>
  <div>
    <div class="page-title">融合裁决</div>
    <p class="page-subtitle">
      强标识（业务键 / 统一社会信用代码 / 规范化名称）自动归并；字符串相似度处于
      0.75~0.92 的低置信候选进入人工队列，支持批准合并与驳回。同主体同谓词不同客体不覆盖，
      以冲突候选形式进入裁决。
    </p>

    <div class="toolbar">
      <span>项目</span>
      <el-select v-model="projectId" placeholder="选择项目" style="width: 240px">
        <el-option v-for="item in projects" :key="item.id" :label="item.name" :value="item.id" />
      </el-select>
      <span>状态</span>
      <el-select v-model="statusFilter" clearable placeholder="全部" style="width: 150px">
        <el-option label="PENDING" value="PENDING" />
        <el-option label="APPROVED" value="APPROVED" />
        <el-option label="REJECTED" value="REJECTED" />
      </el-select>
      <span>类型</span>
      <el-select v-model="typeFilter" clearable placeholder="全部" style="width: 170px">
        <el-option label="实体合并" value="ENTITY_MERGE" />
        <el-option label="三元组冲突" value="TRIPLE_CONFLICT" />
      </el-select>
      <div class="spacer" />
      <el-button :loading="loading" @click="loadCandidates">刷新</el-button>
    </div>

    <div class="section-card">
      <el-table :data="candidates" size="small" @row-click="openDetail">
        <el-table-column label="类型" width="130">
          <template #default="{ row }">{{ typeLabels[row.candidateType] ?? row.candidateType }}</template>
        </el-table-column>
        <el-table-column prop="entityType" label="实体类型" width="120" />
        <el-table-column label="左" min-width="200">
          <template #default="{ row }">
            <div>{{ row.leftLabel }}</div>
            <div class="mono">{{ row.leftKey }}</div>
          </template>
        </el-table-column>
        <el-table-column label="右" min-width="200">
          <template #default="{ row }">
            <div>{{ row.rightLabel }}</div>
            <div class="mono">{{ row.rightKey }}</div>
          </template>
        </el-table-column>
        <el-table-column label="相似度" width="100">
          <template #default="{ row }">{{ (row.similarity * 100).toFixed(1) }}%</template>
        </el-table-column>
        <el-table-column prop="matchReason" label="依据" width="170" />
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'PENDING'"
              link
              type="primary"
              :disabled="acting"
              @click.stop="decide(row, 'approve')"
            >
              批准
            </el-button>
            <el-button
              v-if="row.status === 'PENDING'"
              link
              type="danger"
              :disabled="acting"
              @click.stop="decide(row, 'reject')"
            >
              驳回
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && candidates.length === 0" description="暂无融合候选" />
    </div>

    <div class="section-card">
      <div class="toolbar">
        <strong>实体合并与别名</strong>
        <span class="muted">AUTO=自动归并；MANUAL=人工裁决写入</span>
      </div>
      <el-table :data="merges?.merges ?? []" size="small">
        <el-table-column prop="entityType" label="实体类型" width="120" />
        <el-table-column prop="canonicalKey" label="规范键" min-width="180" />
        <el-table-column prop="canonicalLabel" label="规范名称" min-width="180" />
        <el-table-column prop="mergedCount" label="合并数" width="90" />
        <el-table-column prop="matchReason" label="依据" width="150" />
        <el-table-column prop="status" label="来源" width="100" />
        <el-table-column label="被合并值" min-width="240">
          <template #default="{ row }">{{ (row.mergedValues || []).join('、') || '—' }}</template>
        </el-table-column>
        <el-table-column label="时间" width="180">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
      </el-table>
      <el-divider content-position="left">别名</el-divider>
      <el-table :data="merges?.aliases ?? []" size="small">
        <el-table-column prop="entityType" label="实体类型" width="120" />
        <el-table-column prop="canonicalKey" label="规范键" min-width="180" />
        <el-table-column prop="aliasValue" label="别名" min-width="200" />
        <el-table-column prop="normalizedAlias" label="规范化后" min-width="200" />
        <el-table-column prop="source" label="来源" width="100" />
      </el-table>
    </div>

    <el-dialog v-model="dialogVisible" title="融合候选对比" width="900px">
      <div v-if="current">
        <el-descriptions :column="4" size="small" border>
          <el-descriptions-item label="类型">
            {{ typeLabels[current.candidateType] ?? current.candidateType }}
          </el-descriptions-item>
          <el-descriptions-item label="实体类型">{{ current.entityType ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="谓词">{{ current.predicate ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="相似度">
            {{ (current.similarity * 100).toFixed(1) }}% / {{ current.matchReason }}
          </el-descriptions-item>
        </el-descriptions>
        <div class="compare-grid">
          <div>
            <h4>{{ current.leftLabel }}</h4>
            <div class="mono">{{ current.leftKey }}</div>
            <pre class="json-block">{{ pretty(current.leftPayload) }}</pre>
          </div>
          <div>
            <h4>{{ current.rightLabel }}</h4>
            <div class="mono">{{ current.rightKey }}</div>
            <pre class="json-block">{{ pretty(current.rightPayload) }}</pre>
          </div>
        </div>
        <div class="muted">创建时间：{{ formatTime(current.createdAt) }}</div>
      </div>
      <template #footer>
        <el-button @click="dialogVisible = false">关闭</el-button>
        <el-button
          v-if="current?.status === 'PENDING'"
          type="danger"
          :loading="acting"
          @click="current && decide(current, 'reject')"
        >
          驳回
        </el-button>
        <el-button
          v-if="current?.status === 'PENDING'"
          type="primary"
          :loading="acting"
          @click="current && decide(current, 'approve')"
        >
          批准合并
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.muted {
  color: #7a8699;
  font-size: 12px;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: #7a8699;
}
.compare-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin-top: 12px;
}
.json-block {
  background: #f7f9fc;
  border: 1px solid #e6eaf2;
  border-radius: 6px;
  padding: 10px;
  font-size: 12px;
  max-height: 260px;
  overflow: auto;
}
</style>
