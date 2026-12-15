<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  api,
  type CitationReport,
  type FusedFinding,
  type FusedFindingDetail,
  type Job,
  type Project,
  type ProjectFact,
  type ScreeningRunDetail,
} from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const provider = ref('heuristic')
const facts = ref<ProjectFact[]>([])
const loading = ref(false)
const busy = ref(false)
const lastJob = ref<Job | null>(null)
const lastJobId = ref('')
const run = ref<ScreeningRunDetail | null>(null)
const fused = ref<FusedFinding[]>([])
const citationReport = ref<CitationReport | null>(null)
const statusFilter = ref('')
const reviewFilter = ref(false)

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<FusedFindingDetail | null>(null)

let timer: number | undefined
const tenantId = computed(() => appState.tenantId)
const running = computed(
  () => lastJob.value?.status === 'QUEUED' || lastJob.value?.status === 'RUNNING',
)
const ruleEngine = computed(() => run.value?.engines?.rule)
const modelEngine = computed(() => run.value?.engines?.model)
const stats = computed(() => (run.value?.stats ?? {}) as Record<string, unknown>)
const fusionSummary = computed(
  () => (run.value?.fusionSummary ?? {}) as Record<string, unknown>,
)

const providerOptions = [
  { label: '本地启发式（isModel=false）', value: 'heuristic' },
  { label: 'NullModel（模拟不可用）', value: 'null' },
]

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

async function loadLatestRun() {
  if (!tenantId.value || !projectId.value) return
  try {
    const runs = await api.listScreeningRuns(tenantId.value, projectId.value, { limit: 10 })
    if (runs.length === 0) {
      run.value = null
      fused.value = []
      citationReport.value = null
      return
    }
    await loadRun(runs[0].id)
  } catch (error) {
    ElMessage.error(`加载筛查运行失败：${(error as Error).message}`)
  }
}

async function loadRun(runId: string) {
  run.value = await api.getScreeningRun(tenantId.value, runId)
  fused.value = await api.listFusedFindings(tenantId.value, projectId.value, {
    runId,
    status: statusFilter.value || undefined,
    requiresReview: reviewFilter.value ? true : undefined,
  })
  citationReport.value = await api.getRunCitationReport(tenantId.value, runId)
}

async function refreshFused() {
  if (!run.value) return
  try {
    fused.value = await api.listFusedFindings(tenantId.value, projectId.value, {
      runId: run.value.id,
      status: statusFilter.value || undefined,
      requiresReview: reviewFilter.value ? true : undefined,
    })
  } catch (error) {
    ElMessage.error(`加载融合结论失败：${(error as Error).message}`)
  }
}

async function importSampleFacts() {
  if (!projectId.value) return
  busy.value = true
  try {
    const result = await api.importSampleFacts(tenantId.value, projectId.value)
    ElMessage.success(`已导入样例事实 ${result.imported} 条（总 ${result.total} 条）`)
    await loadFacts()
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
    const accepted = await api.createDualScreening(tenantId.value, projectId.value, {
      provider: provider.value,
    })
    lastJobId.value = accepted.jobId
    ElMessage.success(`双引擎筛查已受理（202），jobId ${accepted.jobId.slice(0, 8)}…`)
    await pollJob()
  } catch (error) {
    ElMessage.error(`发起双引擎筛查失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function importAndScreen() {
  await importSampleFacts()
  await startScreening()
}

async function pollJob() {
  if (!lastJobId.value) return
  for (let index = 0; index < 30; index += 1) {
    const job = await api.getJob(tenantId.value, lastJobId.value)
    lastJob.value = job
    if (job.status === 'SUCCEEDED' || job.status === 'FAILED' || job.status === 'CANCELLED') {
      if (job.status === 'SUCCEEDED') {
        const result = (job.result ?? {}) as Record<string, unknown>
        const runId = String(result.screeningRunId ?? '')
        const status = String(result.status ?? '')
        ElMessage.success(`筛查完成：${status}（运行 ${runId.slice(0, 8)}…）`)
        if (runId) await loadRun(runId)
        else await loadLatestRun()
      } else {
        ElMessage.error(`筛查任务失败：${job.errorMessage ?? job.status}`)
        await loadLatestRun()
      }
      return
    }
    await new Promise((resolve) => setTimeout(resolve, 1500))
  }
}

async function openFused(item: FusedFinding) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await api.getFusedFinding(tenantId.value, item.id)
  } catch (error) {
    ElMessage.error(`加载融合结论详情失败：${(error as Error).message}`)
  } finally {
    detailLoading.value = false
  }
}

function riskTag(level: string) {
  if (level === 'critical') return 'danger'
  if (level === 'high') return 'warning'
  if (level === 'medium') return 'primary'
  return 'info'
}

function statusTag(status: string) {
  if (status === 'ALIGNED') return 'success'
  if (status === 'CONFLICT') return 'danger'
  return 'warning'
}

function citationTag(status: string) {
  if (status === 'ACCEPTED') return 'success'
  if (status === 'REJECTED') return 'danger'
  if (status === 'PARTIAL') return 'warning'
  return 'info'
}

function engineTag(status?: string) {
  if (status === 'SUCCEEDED') return 'success'
  if (status === 'FAILED') return 'danger'
  return 'info'
}

function formatTime(value: string | null) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

function asJson(value: unknown) {
  return JSON.stringify(value ?? {}, null, 2)
}

watch(projectId, async () => {
  lastJob.value = null
  lastJobId.value = ''
  detail.value = null
  await Promise.all([loadFacts(), loadLatestRun()])
})

watch([statusFilter, reviewFilter], refreshFused)

onMounted(async () => {
  await loadProjects()
  await Promise.all([loadFacts(), loadLatestRun()])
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
    <h2 class="page-title">双引擎筛查与融合结论</h2>
    <p class="page-subtitle">
      规则引擎与模型 provider 并行执行：任一方失败另一方继续返回并标记 incomplete/degraded，
      两边都失败任务 FAILED；结论按对象、环节、疑点类型与证据重叠对齐，冲突进入人工复核，
      引用校验任一项失败即不能作为放行依据。
    </p>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <span>项目</span>
        <el-select v-model="projectId" placeholder="选择项目" style="width: 230px">
          <el-option
            v-for="project in projects"
            :key="project.id"
            :label="`${project.name}（${project.code || '无编号'}）`"
            :value="project.id"
          />
        </el-select>
        <span>模型 provider</span>
        <el-select v-model="provider" style="width: 240px">
          <el-option
            v-for="option in providerOptions"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
        <el-button :loading="busy" @click="importSampleFacts">导入样例事实</el-button>
        <el-button type="primary" :loading="busy" @click="startScreening">发起双引擎筛查</el-button>
        <el-button :loading="busy" @click="importAndScreen">一键导入并筛查</el-button>
        <div class="spacer" />
        <el-tag effect="plain">事实 {{ facts.length }} 条</el-tag>
        <el-tag
          v-if="lastJob"
          :type="lastJob.status === 'SUCCEEDED' ? 'success' : lastJob.status === 'FAILED' ? 'danger' : 'warning'"
        >
          任务 {{ lastJob.status }}
        </el-tag>
      </div>

      <el-alert
        v-if="provider === 'heuristic'"
        type="info"
        :closable="false"
        show-icon
        title="当前为本地启发式 provider（provider=heuristic，isModel=false），不调用公网大模型"
        style="margin-top: 8px"
      />
      <el-alert
        v-if="running"
        type="warning"
        :closable="false"
        show-icon
        title="双引擎执行中：Worker 完成后自动加载运行状态与融合结论"
        style="margin-top: 8px"
      />
    </el-card>

    <el-card v-if="run" class="section-card" shadow="never" style="margin-top: 12px">
      <div class="toolbar">
        <strong>运行 {{ run.id.slice(0, 8) }}…</strong>
        <el-tag
          :type="run.status === 'COMPLETED' ? 'success' : run.status === 'FAILED' ? 'danger' : 'warning'"
        >
          {{ run.status }}
        </el-tag>
        <el-tag effect="plain">{{ run.providerName }}</el-tag>
        <el-tag type="info">isModel={{ run.isModel }}</el-tag>
        <div class="spacer" />
        <span style="font-size: 12px; color: #909399">
          {{ formatTime(run.startedAt) }} → {{ formatTime(run.finishedAt) }}
        </span>
      </div>

      <div class="engine-grid">
        <div class="engine-card" :class="ruleEngine?.status === 'FAILED' ? 'engine-failed' : ''">
          <div class="engine-head">
            <strong>规则引擎</strong>
            <el-tag :type="engineTag(ruleEngine?.status)" size="small">
              {{ ruleEngine?.status ?? '—' }}
            </el-tag>
          </div>
          <div class="engine-body">
            结论 {{ ruleEngine?.findingCount ?? 0 }} 条 · {{ ruleEngine?.durationMs ?? 0 }} ms
          </div>
          <div v-if="ruleEngine?.error" class="engine-error">{{ ruleEngine.error }}</div>
        </div>
        <div class="engine-card" :class="modelEngine?.status === 'FAILED' ? 'engine-failed' : ''">
          <div class="engine-head">
            <strong>模型引擎</strong>
            <el-tag :type="engineTag(modelEngine?.status)" size="small">
              {{ modelEngine?.status ?? '—' }}
            </el-tag>
          </div>
          <div class="engine-body">
            {{ modelEngine?.providerName ?? run.providerName }} ·
            结论 {{ modelEngine?.findingCount ?? 0 }} 条 · {{ modelEngine?.durationMs ?? 0 }} ms
          </div>
          <div v-if="modelEngine?.note" class="engine-note">{{ modelEngine.note }}</div>
          <div v-if="modelEngine?.error" class="engine-error">{{ modelEngine.error }}</div>
        </div>
      </div>

      <el-alert
        v-if="run.status === 'DEGRADED'"
        type="warning"
        :closable="false"
        show-icon
        title="单引擎失败：结果已标记 incomplete，不能视为双引擎一致结论"
        style="margin-top: 10px"
      />

      <div class="toolbar" style="margin-top: 10px">
        <el-tag effect="plain">融合 {{ String(stats.fusedFindings ?? 0) }}</el-tag>
        <el-tag type="success">一致 {{ String(fusionSummary.aligned ?? 0) }}</el-tag>
        <el-tag type="danger">冲突 {{ String(fusionSummary.conflicts ?? 0) }}</el-tag>
        <el-tag type="warning">待复核 {{ String(fusionSummary.requiresReview ?? 0) }}</el-tag>
        <el-tag type="info">不完整 {{ String(fusionSummary.incomplete ?? 0) }}</el-tag>
        <div class="spacer" />
        <el-tag v-if="citationReport" :type="citationTag(citationReport.status)">
          引用校验 {{ citationReport.status }} · {{ citationReport.accepted }}/{{ citationReport.total }}
        </el-tag>
      </div>

      <div v-if="citationReport && Object.keys(citationReport.byCode).length" class="toolbar">
        <span style="font-size: 12px; color: #909399">引用问题：</span>
        <el-tag
          v-for="(count, code) in citationReport.byCode"
          :key="code"
          type="danger"
          effect="plain"
          size="small"
        >
          {{ code }} × {{ count }}
        </el-tag>
      </div>
    </el-card>

    <el-card class="section-card" shadow="never" style="margin-top: 12px">
      <div class="toolbar" style="margin-bottom: 8px">
        <span>融合结论</span>
        <el-select v-model="statusFilter" clearable placeholder="全部状态" style="width: 150px" size="small">
          <el-option label="ALIGNED" value="ALIGNED" />
          <el-option label="CONFLICT" value="CONFLICT" />
          <el-option label="RULE_ONLY" value="RULE_ONLY" />
          <el-option label="MODEL_ONLY" value="MODEL_ONLY" />
        </el-select>
        <el-checkbox v-model="reviewFilter">仅看待复核</el-checkbox>
        <div class="spacer" />
        <el-button size="small" @click="refreshFused">刷新</el-button>
        <el-button size="small" @click="loadLatestRun">加载最新运行</el-button>
      </div>

      <el-table :data="fused" v-loading="loading" size="small" empty-text="暂无融合结论">
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status)" size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="风险" width="80">
          <template #default="{ row }">
            <el-tag :type="riskTag(row.riskLevel)" size="small">{{ row.riskLevel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="对象 / 疑点" min-width="220">
          <template #default="{ row }">
            <div><strong>{{ row.objectKey }}</strong> · {{ row.findingType }}</div>
            <div style="font-size: 12px; color: #909399">
              {{ row.objectType }} · {{ row.stage || '未标注环节' }}
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="结论" min-width="240" show-overflow-tooltip />
        <el-table-column label="置信度" width="90" align="center">
          <template #default="{ row }">{{ Number(row.confidence).toFixed(3) }}</template>
        </el-table-column>
        <el-table-column label="引用" width="100">
          <template #default="{ row }">
            <el-tag :type="citationTag(row.citationStatus)" size="small">
              {{ row.citationStatus }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="标记" width="170">
          <template #default="{ row }">
            <el-tag v-if="row.incomplete" type="warning" size="small" style="margin-right: 4px">不完整</el-tag>
            <el-tag v-if="row.requiresReview" type="danger" size="small" style="margin-right: 4px">
              待复核
            </el-tag>
            <el-tag v-if="row.conflictLevel !== 'NONE'" effect="plain" size="small">
              冲突 {{ row.conflictLevel }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openFused(row)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-drawer v-model="detailVisible" title="融合结论与引用校验" size="65%">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <h3 style="margin-top: 0">{{ detail.findingType }}</h3>
          <p>{{ detail.description }}</p>
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="对象">
              {{ detail.objectType }} / {{ detail.objectKey }}
            </el-descriptions-item>
            <el-descriptions-item label="环节">{{ detail.stage || '—' }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="statusTag(detail.status)" size="small">{{ detail.status }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="风险 / 置信度">
              <el-tag :type="riskTag(detail.riskLevel)" size="small">{{ detail.riskLevel }}</el-tag>
              {{ Number(detail.confidence).toFixed(3) }}
            </el-descriptions-item>
            <el-descriptions-item label="引用校验">
              <el-tag :type="citationTag(detail.citationStatus)" size="small">
                {{ detail.citationStatus }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="复核">
              {{ detail.reviewStatus }}
              <span v-if="detail.requiresReview" style="color: #f56c6c">（需要人工复核）</span>
            </el-descriptions-item>
          </el-descriptions>

          <h4>冲突与引擎对齐</h4>
          <pre class="json-block">{{ asJson(detail.conflict) }}</pre>

          <h4>引擎状态</h4>
          <pre class="json-block">{{ asJson(detail.engineStatus) }}</pre>

          <h4>模型结论（provider={{ run?.provider ?? '—' }}）</h4>
          <el-table :data="detail.modelFindings" size="small" empty-text="无模型结论">
            <el-table-column prop="findingType" label="疑点类型" min-width="150" />
            <el-table-column prop="objectKey" label="对象" width="130" />
            <el-table-column prop="riskLevel" label="风险" width="80" />
            <el-table-column prop="confidence" label="置信度" width="90" />
            <el-table-column label="引用" width="100">
              <template #default="{ row }">
                <el-tag :type="citationTag(row.citationStatus)" size="small">
                  {{ row.citationStatus }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="说明" min-width="220" show-overflow-tooltip />
          </el-table>

          <h4>逐条引用校验</h4>
          <el-table :data="detail.citationChecks" size="small" empty-text="无引用证据">
            <el-table-column label="结果" width="80">
              <template #default="{ row }">
                <el-tag :type="row.accepted ? 'success' : 'danger'" size="small">
                  {{ row.accepted ? '通过' : '拒绝' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="targetType" label="目标" width="130" />
            <el-table-column label="条款 / 坐标" min-width="190">
              <template #default="{ row }">
                <div>{{ row.clauseNo || row.clauseId || '—' }}</div>
                <div style="font-size: 11px; color: #909399">
                  {{ row.page ? `第 ${row.page} 页` : '' }}
                  {{ row.paragraphIndex ? `段落 ${row.paragraphIndex}` : '' }}
                  {{ row.bbox ? `bbox=${JSON.stringify(row.bbox)}` : '' }}
                </div>
              </template>
            </el-table-column>
            <el-table-column label="存在/一致/坐标" width="130">
              <template #default="{ row }">
                {{ row.existenceOk ? '✓' : '✗' }} /
                {{ row.consistencyOk ? '✓' : '✗' }} /
                {{ row.coordinateOk ? '✓' : '✗' }}
              </template>
            </el-table-column>
            <el-table-column label="问题码" min-width="200">
              <template #default="{ row }">
                <el-tag
                  v-for="issue in row.issues"
                  :key="issue.code"
                  type="danger"
                  effect="plain"
                  size="small"
                  style="margin-right: 4px"
                >
                  {{ issue.code }}
                </el-tag>
                <span v-if="!row.issues.length" style="color: #67c23a">无</span>
              </template>
            </el-table-column>
            <el-table-column prop="quote" label="引文" min-width="220" show-overflow-tooltip />
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.engine-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
  margin-top: 12px;
}
.engine-card {
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 12px;
  background: #fafbfc;
}
.engine-card.engine-failed {
  border-color: #fbc4c4;
  background: #fff5f5;
}
.engine-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.engine-body {
  font-size: 12px;
  color: #606266;
}
.engine-note {
  font-size: 12px;
  color: #909399;
  margin-top: 4px;
}
.engine-error {
  font-size: 12px;
  color: #f56c6c;
  margin-top: 6px;
  word-break: break-all;
}
.json-block {
  background: #0f172a;
  color: #e2e8f0;
  padding: 12px;
  border-radius: 8px;
  font-size: 12px;
  max-height: 220px;
  overflow: auto;
}
</style>
