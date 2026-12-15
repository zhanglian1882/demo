<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  api,
  type BuildBatch,
  type BuildBatchDetail,
  type OntologyVersion,
  type Project,
  type QualityPrecheck,
  type ValidationIssue,
} from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const batches = ref<BuildBatch[]>([])
const selected = ref<BuildBatchDetail | null>(null)
const precheckResult = ref<QualityPrecheck | null>(null)
const ontology = ref<OntologyVersion | null>(null)
const payloadText = ref('')
const loading = ref(false)
const acting = ref(false)
const statusFilter = ref('')

const tenantId = computed(() => appState.tenantId)
const categoryLabels: Record<string, string> = {
  CONSISTENCY: '一致性',
  COMPLETENESS: '完整性',
  FORMAT: '格式',
}
const categoryTags: Record<string, string> = {
  CONSISTENCY: 'danger',
  COMPLETENESS: 'warning',
  FORMAT: 'primary',
}
const statusTags: Record<string, string> = {
  BLOCKED: 'danger',
  PASSED: 'warning',
  PROJECTED: 'success',
  FAILED: 'danger',
  RECEIVED: 'info',
}

const groupedIssues = computed(() => {
  const rows = selected.value?.report?.issues ?? []
  return ['CONSISTENCY', 'COMPLETENESS', 'FORMAT'].map((category) => ({
    category,
    label: categoryLabels[category],
    issues: rows.filter((item) => item.category === category),
  }))
})

const fusionStats = computed(() => {
  const stats = (selected.value?.summary?.fusion ?? {}) as Record<string, unknown>
  return stats
})

const precheckCodes = computed(() => {
  const summary = (precheckResult.value?.report?.summary ?? {}) as Record<string, unknown>
  return (summary.byCode ?? {}) as Record<string, number>
})

function statusTag(status: string) {
  return statusTags[status] ?? 'info'
}

function formatTime(value: string | null | undefined) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

function locatorText(issue: ValidationIssue) {
  const locator = issue.locator || {}
  const parts: string[] = []
  if (locator.clauseNo) parts.push(`条款 ${locator.clauseNo}`)
  if (locator.clauseId) parts.push(`clauseId ${String(locator.clauseId).slice(0, 8)}…`)
  if (locator.page) parts.push(`第 ${locator.page} 页`)
  if (issue.candidateIndex !== null && issue.candidateIndex !== undefined) {
    parts.push(`${issue.candidateKind ?? '候选'}#${issue.candidateIndex}`)
  }
  return parts.join(' · ') || '—'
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

async function loadOntology() {
  if (!tenantId.value) return
  try {
    const versions = await api.listOntologies(tenantId.value)
    ontology.value = versions.find((item) => item.status === 'published') ?? versions[0] ?? null
  } catch (error) {
    ElMessage.error(`加载本体失败：${(error as Error).message}`)
  }
}

async function loadBatches() {
  if (!tenantId.value || !projectId.value) return
  loading.value = true
  try {
    batches.value = await api.listBuildBatches(tenantId.value, projectId.value, {
      status: statusFilter.value || undefined,
    })
  } catch (error) {
    ElMessage.error(`加载批次失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

function parsePayload(): Record<string, unknown> | null {
  try {
    return JSON.parse(payloadText.value)
  } catch (error) {
    ElMessage.error(`候选集 JSON 解析失败：${(error as Error).message}`)
    return null
  }
}

async function loadSample(name: 'bad' | 'good') {
  if (!tenantId.value) return
  try {
    const sample = await api.getQualitySample(tenantId.value, name)
    payloadText.value = JSON.stringify(sample, null, 2)
    precheckResult.value = null
    ElMessage.success(name === 'bad' ? '已加载故意有问题的样例' : '已加载可通过的样例')
  } catch (error) {
    ElMessage.error(`加载样例失败：${(error as Error).message}`)
  }
}

async function runPrecheck() {
  const payload = parsePayload()
  if (!payload || !projectId.value) return
  acting.value = true
  try {
    precheckResult.value = await api.precheckQuality(tenantId.value, projectId.value, payload)
    const status = precheckResult.value.status
    ElMessage[status === 'PASSED' ? 'success' : 'warning'](
      status === 'PASSED' ? '预检通过（未落库）' : '预检发现阻断性问题（未落库）',
    )
  } catch (error) {
    ElMessage.error(`预检失败：${(error as Error).message}`)
  } finally {
    acting.value = false
  }
}

async function submitBatch() {
  const payload = parsePayload()
  if (!payload || !projectId.value) return
  acting.value = true
  try {
    const batch = await api.createBuildBatch(tenantId.value, projectId.value, payload)
    ElMessage[batch.status === 'BLOCKED' ? 'warning' : 'success'](
      batch.status === 'BLOCKED'
        ? `批次 ${batch.id.slice(0, 8)}… 已拒入（BLOCKED），未写图`
        : `批次 ${batch.id.slice(0, 8)}… 已通过并融合（${batch.status}）`,
    )
    selected.value = batch
    await loadBatches()
  } catch (error) {
    ElMessage.error(`提交批次失败：${(error as Error).message}`)
  } finally {
    acting.value = false
  }
}

async function openBatch(batch: BuildBatch) {
  try {
    selected.value = await api.getBuildBatch(tenantId.value, batch.id)
  } catch (error) {
    ElMessage.error(`加载批次详情失败：${(error as Error).message}`)
  }
}

async function rerunSelected() {
  const payload = parsePayload()
  if (!payload || !selected.value) return
  acting.value = true
  try {
    selected.value = await api.rerunBuildBatch(tenantId.value, selected.value.id, payload)
    ElMessage.success(`已重跑并更新批次状态：${selected.value.status}`)
    await loadBatches()
  } catch (error) {
    ElMessage.error(`重跑失败：${(error as Error).message}`)
  } finally {
    acting.value = false
  }
}

watch([projectId, statusFilter], () => {
  selected.value = null
  loadBatches()
})
onMounted(async () => {
  await Promise.all([loadProjects(), loadOntology()])
  await loadBatches()
})
</script>

<template>
  <div>
    <div class="page-title">质量闸门与构建批次</div>
    <p class="page-subtitle">
      抽取结果先经过一致性 / 完整性 / 格式校验；存在 ERROR 时整批拒入、不写图，修复后可重跑。
      质量报告按错误类型分组，并定位到条款与候选索引。
    </p>

    <div class="toolbar">
      <span>项目</span>
      <el-select v-model="projectId" placeholder="选择项目" style="width: 260px">
        <el-option v-for="item in projects" :key="item.id" :label="item.name" :value="item.id" />
      </el-select>
      <span>批次状态</span>
      <el-select v-model="statusFilter" placeholder="全部" clearable style="width: 160px">
        <el-option label="BLOCKED" value="BLOCKED" />
        <el-option label="PASSED" value="PASSED" />
        <el-option label="PROJECTED" value="PROJECTED" />
        <el-option label="FAILED" value="FAILED" />
      </el-select>
      <el-tag v-if="ontology" type="info">
        本体 {{ ontology.domainPack }}@{{ ontology.version }}
      </el-tag>
      <div class="spacer" />
      <el-button :loading="loading" @click="loadBatches">刷新批次</el-button>
    </div>

    <div class="section-card">
      <div class="toolbar">
        <strong>候选集预检 / 提交</strong>
        <el-button size="small" @click="loadSample('bad')">加载问题样例</el-button>
        <el-button size="small" @click="loadSample('good')">加载通过样例</el-button>
        <div class="spacer" />
        <el-button size="small" :loading="acting" @click="runPrecheck">质量预检（不落库）</el-button>
        <el-button size="small" type="primary" :loading="acting" @click="submitBatch">
          提交构建批次
        </el-button>
      </div>
      <el-input
        v-model="payloadText"
        type="textarea"
        :rows="8"
        placeholder='粘贴候选集 JSON：{"clauses": [...], "entities": [...], "triples": [...]}'
      />
      <div v-if="precheckResult" style="margin-top: 12px">
        <el-alert
          :type="precheckResult.status === 'PASSED' ? 'success' : 'error'"
          :title="`预检结果：${precheckResult.status}`"
          :closable="false"
        />
        <div style="margin-top: 8px">
          <el-tag
            v-for="(count, code) in precheckCodes"
            :key="code"
            style="margin: 4px 6px 0 0"
            type="info"
          >
            {{ code }} × {{ count }}
          </el-tag>
        </div>
        <pre v-if="precheckResult.fusion" class="json-block">
{{ JSON.stringify(precheckResult.fusion, null, 2) }}</pre>
      </div>
    </div>

    <div class="section-card">
      <div class="toolbar">
        <strong>批次列表</strong>
        <span class="muted">点击行查看质量报告</span>
      </div>
      <el-table :data="batches" size="small" @row-click="openBatch">
        <el-table-column label="批次" width="150">
          <template #default="{ row }">{{ row.id.slice(0, 8) }}…</template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="source" label="来源" width="150" />
        <el-table-column label="实体（前→后）" width="150">
          <template #default="{ row }">{{ row.entityCount }} → {{ row.fusedEntityCount }}</template>
        </el-table-column>
        <el-table-column label="三元组（前→后）" width="160">
          <template #default="{ row }">{{ row.tripleCount }} → {{ row.fusedTripleCount }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="180">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column prop="sourceName" label="名称" min-width="200" />
      </el-table>
    </div>

    <div v-if="selected" class="section-card">
      <div class="toolbar">
        <strong>批次详情</strong>
        <el-tag :type="statusTag(selected.status)">{{ selected.status }}</el-tag>
        <span class="muted">报告 {{ selected.report?.id?.slice(0, 8) ?? '—' }}…</span>
        <div class="spacer" />
        <el-button
          v-if="['BLOCKED', 'FAILED'].includes(selected.status)"
          size="small"
          type="warning"
          :loading="acting"
          @click="rerunSelected"
        >
          修复后重跑
        </el-button>
      </div>
      <el-alert
        v-if="selected.errorMessage"
        type="error"
        :title="selected.errorMessage"
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-descriptions :column="4" size="small" border>
        <el-descriptions-item label="候选">{{ selected.candidateCount }}</el-descriptions-item>
        <el-descriptions-item label="实体">
          {{ selected.entityCount }} → {{ selected.fusedEntityCount }}
        </el-descriptions-item>
        <el-descriptions-item label="三元组">
          {{ selected.tripleCount }} → {{ selected.fusedTripleCount }}
        </el-descriptions-item>
        <el-descriptions-item label="报告状态">
          {{ selected.report?.status ?? '—' }}
        </el-descriptions-item>
      </el-descriptions>

      <div v-if="Object.keys(fusionStats).length" class="fusion-stats">
        <el-tag type="success">自动归并组 {{ fusionStats.mergeGroups ?? 0 }}</el-tag>
        <el-tag type="info">去重三元组 {{ fusionStats.duplicateTriplesRemoved ?? 0 }}</el-tag>
        <el-tag type="warning">冲突 {{ fusionStats.conflictCandidates ?? 0 }}</el-tag>
        <el-tag type="danger">待裁决 {{ fusionStats.pendingReviewCandidates ?? 0 }}</el-tag>
      </div>

      <el-collapse v-if="selected.report">
        <el-collapse-item
          v-for="group in groupedIssues"
          :key="group.category"
          :name="group.category"
        >
          <template #title>
            <el-tag :type="categoryTags[group.category]" style="margin-right: 8px">
              {{ group.label }}
            </el-tag>
            <span class="muted">{{ group.issues.length }} 条</span>
          </template>
          <el-table :data="group.issues" size="small">
            <el-table-column prop="errorCode" label="错误码" width="210" />
            <el-table-column label="级别" width="90">
              <template #default="{ row }">
                <el-tag :type="row.severity === 'ERROR' ? 'danger' : 'warning'" size="small">
                  {{ row.severity }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="message" label="问题" min-width="260" />
            <el-table-column prop="suggestion" label="修复建议" min-width="220" />
            <el-table-column label="定位" width="220">
              <template #default="{ row }">{{ locatorText(row) }}</template>
            </el-table-column>
            <el-table-column label="字段" width="130">
              <template #default="{ row }">{{ row.field ?? '—' }}</template>
            </el-table-column>
          </el-table>
        </el-collapse-item>
      </el-collapse>
    </div>
  </div>
</template>

<style scoped>
.muted {
  color: #7a8699;
  font-size: 12px;
}
.fusion-stats {
  display: flex;
  gap: 8px;
  margin: 12px 0;
  flex-wrap: wrap;
}
.json-block {
  margin-top: 8px;
  background: #f7f9fc;
  border: 1px solid #e6eaf2;
  border-radius: 6px;
  padding: 10px;
  font-size: 12px;
  max-height: 220px;
  overflow: auto;
}
</style>
