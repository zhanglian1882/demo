<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  api,
  type Finding,
  type FindingDetail,
  type Job,
  type Project,
  type ProjectFact,
} from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const facts = ref<ProjectFact[]>([])
const findings = ref<Finding[]>([])
const loading = ref(false)
const busy = ref(false)
const riskFilter = ref('')
const lastJob = ref<Job | null>(null)
const lastJobId = ref('')

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<FindingDetail | null>(null)

let timer: number | undefined

const tenantId = computed(() => appState.tenantId)
const running = computed(
  () => lastJob.value?.status === 'QUEUED' || lastJob.value?.status === 'RUNNING',
)
const jobStats = computed(() => {
  const summary = (lastJob.value?.result?.summary ?? {}) as Record<string, unknown>
  return {
    hits: Number(summary.hits ?? 0),
    findings: Number(summary.findings ?? 0),
    suppressed: Number(summary.suppressed ?? 0),
  }
})
const jobWarnings = computed(() => {
  const list = lastJob.value?.result?.warnings
  return Array.isArray(list) ? list.map(String) : []
})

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

async function loadFacts() {
  if (!tenantId.value || !projectId.value) return
  try {
    facts.value = await api.listFacts(tenantId.value, projectId.value)
  } catch (error) {
    ElMessage.error(`加载项目事实失败：${(error as Error).message}`)
  }
}

async function loadFindings() {
  if (!tenantId.value || !projectId.value) return
  loading.value = true
  try {
    findings.value = await api.listFindings(tenantId.value, {
      projectId: projectId.value,
      riskLevel: riskFilter.value || undefined,
      jobId: lastJobId.value || undefined,
    })
  } catch (error) {
    ElMessage.error(`加载疑点失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function refreshAll() {
  await Promise.all([loadFacts(), loadFindings()])
}

async function importSampleFacts() {
  if (!projectId.value) return
  busy.value = true
  try {
    const result = await api.importSampleFacts(tenantId.value, projectId.value)
    ElMessage.success(`已导入内置样例事实 ${result.imported} 条（总 ${result.total} 条）`)
    await refreshAll()
  } catch (error) {
    ElMessage.error(`导入样例事实失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function startScreening() {
  if (!projectId.value) return
  busy.value = true
  try {
    const accepted = await api.createScreening(tenantId.value, projectId.value)
    lastJobId.value = accepted.jobId
    ElMessage.success(`筛查任务已受理（202），jobId ${accepted.jobId.slice(0, 8)}…`)
    await pollJob()
  } catch (error) {
    ElMessage.error(`发起筛查失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function importAndScreen() {
  if (!projectId.value) return
  try {
    await api.importSampleFacts(tenantId.value, projectId.value)
    await startScreening()
  } catch (error) {
    ElMessage.error(`一键演示失败：${(error as Error).message}`)
  }
}

async function pollJob() {
  if (!lastJobId.value) return
  for (let index = 0; index < 20; index += 1) {
    const job = await api.getJob(tenantId.value, lastJobId.value)
    lastJob.value = job
    if (job.status === 'SUCCEEDED' || job.status === 'FAILED' || job.status === 'CANCELLED') {
      if (job.status === 'SUCCEEDED') {
        const summary = (job.result?.summary ?? {}) as Record<string, unknown>
        ElMessage.success(
          `筛查完成：命中 ${summary.hits ?? 0}，疑点 ${summary.findings ?? 0}，抑制 ${summary.suppressed ?? 0}`,
        )
      } else {
        ElMessage.error(`筛查任务失败：${job.errorMessage ?? job.status}`)
      }
      await loadFindings()
      return
    }
    await new Promise((resolve) => setTimeout(resolve, 1500))
  }
}

async function openFinding(finding: Finding) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await api.getFinding(tenantId.value, finding.id)
  } catch (error) {
    ElMessage.error(`加载疑点详情失败：${(error as Error).message}`)
  } finally {
    detailLoading.value = false
  }
}

function toggleOnlyCurrent(value: string | number | boolean) {
  if (!value) {
    lastJobId.value = ''
    void loadFindings()
  }
}

function riskTag(level: string) {
  if (level === 'critical') return 'danger'
  if (level === 'high') return 'warning'
  if (level === 'medium') return 'primary'
  return 'info'
}

function formatTime(value: string | null) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

function asJson(value: unknown) {
  return JSON.stringify(value, null, 2)
}

watch(projectId, async () => {
  lastJob.value = null
  lastJobId.value = ''
  detail.value = null
  await refreshAll()
})

watch(riskFilter, loadFindings)

onMounted(async () => {
  await loadProjects()
  await refreshAll()
  timer = window.setInterval(() => {
    if (running.value) void pollJob()
  }, 3000)
})

onUnmounted(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div>
    <h2 class="page-title">规则筛查与疑点</h2>
    <p class="page-subtitle">
      从 PostgreSQL 读取项目事实 → 按规则版本执行白名单算子 → 同一对象同一疑点类型按优先级裁决 →
      输出统一 Finding 与可回放的 InferenceTrace（规则版本、事实、判断步骤、条款出处与坐标）。
    </p>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <span>项目</span>
        <el-select v-model="projectId" placeholder="选择项目" style="width: 240px">
          <el-option
            v-for="p in projects"
            :key="p.id"
            :label="`${p.name}（${p.code || '无编号'}）`"
            :value="p.id"
          />
        </el-select>
        <el-button :loading="busy" @click="importSampleFacts">导入内置样例事实</el-button>
        <el-button type="primary" :loading="busy" @click="startScreening">发起规则筛查</el-button>
        <el-button :loading="busy" @click="importAndScreen">一键导入并筛查</el-button>
        <div class="spacer" />
        <el-tag effect="plain">事实 {{ facts.length }} 条</el-tag>
        <el-tag v-if="lastJob" :type="lastJob.status === 'SUCCEEDED' ? 'success' : lastJob.status === 'FAILED' ? 'danger' : 'warning'">
          任务 {{ lastJob.status }} · 命中 {{ jobStats.hits }} / 疑点 {{ jobStats.findings }} / 抑制 {{ jobStats.suppressed }}
        </el-tag>
      </div>

      <el-alert
        v-if="running"
        type="warning"
        :closable="false"
        show-icon
        title="筛查任务执行中：Worker 完成后会自动刷新疑点列表"
        style="margin-bottom: 10px"
      />
      <el-alert
        v-if="jobWarnings.length"
        type="warning"
        :closable="false"
        show-icon
        :title="jobWarnings[0]"
        style="margin-bottom: 10px"
      />

      <div class="toolbar" style="margin-bottom: 8px">
        <span>风险等级</span>
        <el-select v-model="riskFilter" clearable placeholder="全部" style="width: 140px">
          <el-option label="critical" value="critical" />
          <el-option label="high" value="high" />
          <el-option label="medium" value="medium" />
          <el-option label="low" value="low" />
        </el-select>
        <el-checkbox :model-value="!!lastJobId" @change="toggleOnlyCurrent">
          只看本次筛查（{{ lastJobId ? lastJobId.slice(0, 8) : '全部' }}）
        </el-checkbox>
        <div class="spacer" />
        <el-button :loading="loading" @click="loadFindings">刷新疑点</el-button>
      </div>

      <el-table :data="findings" v-loading="loading" size="small" empty-text="暂无疑点">
        <el-table-column label="风险" width="80" align="center">
          <template #default="{ row }">
            <el-tag :type="riskTag(row.riskLevel)" size="small">{{ row.riskLevel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="findingType" label="疑点类型" min-width="150" />
        <el-table-column prop="objectKey" label="对象" width="150" />
        <el-table-column prop="description" label="结论" min-width="260" show-overflow-tooltip />
        <el-table-column label="规则版本（冻结）" min-width="190">
          <template #default="{ row }">
            {{ row.ruleId }}@{{ row.ruleVersion }}
            <div style="font-size: 11px; color: #909399">priority {{ row.priority }}</div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="160">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openFinding(row)">详情 / 推理链</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-drawer v-model="detailVisible" title="疑点详情与推理链" size="62%">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <h3 style="margin-top: 0">{{ detail.findingType }}</h3>
          <p>{{ detail.description }}</p>
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="对象">
              {{ detail.objectType }} / {{ detail.objectKey }}
            </el-descriptions-item>
            <el-descriptions-item label="风险等级">
              <el-tag :type="riskTag(detail.riskLevel)" size="small">{{ detail.riskLevel }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="规则版本（已冻结）">
              {{ detail.ruleId }}@{{ detail.ruleVersion }}
            </el-descriptions-item>
            <el-descriptions-item label="优先级">{{ detail.priority }}</el-descriptions-item>
            <el-descriptions-item label="规则校验和">
              <code>{{ detail.ruleChecksum }}</code>
            </el-descriptions-item>
            <el-descriptions-item label="筛查任务">
              {{ detail.screeningJobId?.slice(0, 8) ?? '—' }}…
            </el-descriptions-item>
          </el-descriptions>

          <h4>条款依据与坐标</h4>
          <el-table :data="detail.evidence.filter((item) => item.type === 'clause')" size="small">
            <el-table-column prop="ref" label="引用" min-width="220" />
            <el-table-column label="是否定位" width="100">
              <template #default="{ row }">
                <el-tag :type="row.resolved ? 'success' : 'info'" size="small">
                  {{ row.resolved ? '已定位' : '未定位' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="documentTitle" label="文档" min-width="160" />
            <el-table-column prop="clauseNo" label="条款" width="90" />
            <el-table-column label="页码 / bbox" min-width="180">
              <template #default="{ row }">
                <span v-if="row.page">{{ row.page }} 页 · {{ row.bbox }}</span>
                <span v-else style="color: #909399">{{ row.note || '—' }}</span>
              </template>
            </el-table-column>
          </el-table>

          <h4>事实快照</h4>
          <pre class="json-block">{{ asJson(detail.evidence.find((item) => item.type === 'fact') ?? {}) }}</pre>

          <h4>推理链（同对象同疑点类型的多规则裁决）</h4>
          <div v-for="trace in detail.traces" :key="trace.id" class="trace-card">
            <div class="trace-head">
              <el-tag :type="trace.decision === 'SELECTED' ? 'success' : 'info'" size="small">
                {{ trace.decision }}
              </el-tag>
              <strong>{{ trace.ruleId }}@{{ trace.ruleVersion }}</strong>
              <span style="color: #909399; font-size: 12px">{{ trace.engine }}</span>
              <div class="spacer" />
              <span style="font-size: 12px; color: #606266">{{ trace.reason }}</span>
            </div>
            <div v-for="step in trace.steps" :key="String(step.index)" class="trace-step">
              <el-tag size="small" effect="plain">#{{ step.index }} {{ step.action }}</el-tag>
              <el-tag size="small" :type="step.result === 'VIOLATION' || step.result === 'MISSING' ? 'danger' : 'success'">
                {{ step.result }}
              </el-tag>
              <span class="step-detail">{{ asJson(step.detail) }}</span>
            </div>
            <div v-if="trace.legalBasis.length" class="trace-legal">
              <span v-for="item in trace.legalBasis" :key="String(item.ref)" class="legal-chip">
                {{ item.ref }}
                <em v-if="item.resolved">p{{ item.page }}</em>
              </span>
            </div>
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.trace-card {
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 10px;
  background: #fafbfc;
}
.trace-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.trace-step {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  margin-bottom: 4px;
  font-size: 12px;
}
.step-detail {
  color: #606266;
  white-space: pre-wrap;
  word-break: break-all;
}
.trace-legal {
  margin-top: 8px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.legal-chip {
  background: #eef2ff;
  border-radius: 4px;
  padding: 2px 8px;
  font-size: 12px;
}
.legal-chip em {
  color: #2f54eb;
  font-style: normal;
  margin-left: 4px;
}
.json-block {
  background: #0f172a;
  color: #e2e8f0;
  padding: 12px;
  border-radius: 8px;
  font-size: 12px;
  max-height: 260px;
  overflow: auto;
}
</style>
