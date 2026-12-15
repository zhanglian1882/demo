<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type OperationsStats, type Project, type ScreeningRun } from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const runs = ref<ScreeningRun[]>([])
const runId = ref('')
const stats = ref<OperationsStats | null>(null)
const loading = ref(false)

const tenantId = computed(() => appState.tenantId)
const totals = computed(() => stats.value?.totals ?? {})
const distribution = computed(() => stats.value?.distribution)
const engine = computed(
  () => (stats.value?.engineConsistency ?? {}) as Record<string, unknown>,
)
const citation = computed(() => (stats.value?.citation ?? {}) as Record<string, unknown>)

function percent(value: unknown) {
  return `${(Number(value ?? 0) * 100).toFixed(2)}%`
}

function numberValue(value: unknown) {
  return Number(value ?? 0)
}

function entries(value: Record<string, number> | undefined) {
  return Object.entries(value ?? {})
}

function riskEntries(row: Record<string, unknown>) {
  return Object.entries((row.riskLevels ?? {}) as Record<string, number>)
}

function typeList(row: Record<string, unknown>) {
  return ((row.findingTypes ?? []) as string[]).join('、')
}

function runRows() {
  return (engine.value.runs as Array<Record<string, unknown>> | undefined) ?? []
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

async function loadRuns() {
  if (!tenantId.value || !projectId.value) return
  try {
    runs.value = await api.listScreeningRuns(tenantId.value, projectId.value, { limit: 20 })
  } catch (error) {
    ElMessage.error(`加载筛查运行失败：${(error as Error).message}`)
  }
}

async function loadStats() {
  if (!tenantId.value || !projectId.value) return
  loading.value = true
  try {
    stats.value = await api.getOperationsStats(
      tenantId.value,
      projectId.value,
      runId.value || undefined,
    )
  } catch (error) {
    ElMessage.error(`加载运营统计失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

watch(projectId, async () => {
  runId.value = ''
  await Promise.all([loadRuns(), loadStats()])
})
watch(runId, loadStats)

onMounted(async () => {
  await loadProjects()
  await Promise.all([loadRuns(), loadStats()])
})
</script>

<template>
  <div v-loading="loading">
    <h2 class="page-title">运营统计与规则反馈</h2>
    <p class="page-subtitle">
      默认口径为项目最近一次筛查运行：规则命中数、误报数与误报率、疑点分布（环节/类型/风险）、
      高发主体、模型与规则一致性，以及误报按规则反馈的统计。口径说明由后端随数据返回。
    </p>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <span>项目</span>
        <el-select v-model="projectId" placeholder="选择项目" style="width: 220px">
          <el-option
            v-for="project in projects"
            :key="project.id"
            :label="`${project.name}（${project.code || '无编号'}）`"
            :value="project.id"
          />
        </el-select>
        <span>筛查运行</span>
        <el-select v-model="runId" clearable placeholder="最近一次" style="width: 260px">
          <el-option
            v-for="run in runs"
            :key="run.id"
            :label="`${run.id.slice(0, 8)}… ${run.status} / ${run.providerName}`"
            :value="run.id"
          />
        </el-select>
        <el-button :loading="loading" @click="loadStats">刷新统计</el-button>
        <div class="spacer" />
        <el-tag v-if="stats?.runId" effect="plain">运行 {{ stats.runId.slice(0, 8) }}…</el-tag>
        <el-tag v-if="stats?.runStatus" type="success">{{ stats.runStatus }}</el-tag>
      </div>
    </el-card>

    <div class="stat-grid" v-if="stats">
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">融合疑点</div>
        <div class="stat-value">{{ numberValue(totals.findings) }}</div>
        <div class="stat-hint">规则命中 {{ numberValue(totals.ruleHits) }}</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">已复核</div>
        <div class="stat-value">{{ numberValue(totals.reviewed) }}</div>
        <div class="stat-hint">待复核 {{ numberValue(totals.pendingReview) }}</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">确认疑点</div>
        <div class="stat-value">{{ numberValue(totals.confirmed) }}</div>
        <div class="stat-hint">无需复核 {{ numberValue(totals.notRequired) }}</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">误报</div>
        <div class="stat-value">{{ numberValue(totals.falsePositives) }}</div>
        <div class="stat-hint">误报率 {{ percent(totals.falsePositiveRate) }}</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">模型与规则一致性</div>
        <div class="stat-value">{{ percent(engine.consistencyRate) }}</div>
        <div class="stat-hint">
          ALIGNED {{ numberValue(engine.aligned) }} · 冲突 {{ numberValue(engine.conflict) }}
        </div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">引用校验通过率</div>
        <div class="stat-value">{{ percent(citation.acceptanceRate) }}</div>
        <div class="stat-hint">ACCEPTED / 全部融合结论</div>
      </el-card>
    </div>

    <el-row :gutter="12" style="margin-top: 12px" v-if="stats">
      <el-col :span="8">
        <el-card class="section-card" shadow="never">
          <strong>按环节分布</strong>
          <el-table :data="entries(distribution?.byStage)" size="small" style="margin-top: 8px">
            <el-table-column prop="0" label="环节" />
            <el-table-column prop="1" label="数量" width="80" />
          </el-table>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card class="section-card" shadow="never">
          <strong>按风险分布</strong>
          <el-table :data="entries(distribution?.byRisk)" size="small" style="margin-top: 8px">
            <el-table-column prop="0" label="风险" />
            <el-table-column prop="1" label="数量" width="80" />
          </el-table>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card class="section-card" shadow="never">
          <strong>按疑点类型分布</strong>
          <el-table :data="entries(distribution?.byType)" size="small" style="margin-top: 8px">
            <el-table-column prop="0" label="疑点类型" />
            <el-table-column prop="1" label="数量" width="80" />
          </el-table>
        </el-card>
      </el-col>
    </el-row>

    <el-card class="section-card" shadow="never" style="margin-top: 12px" v-if="stats">
      <strong>高发主体（Top {{ stats.highFrequencyEntities.length }}）</strong>
      <el-table :data="stats.highFrequencyEntities" size="small" style="margin-top: 8px">
        <el-table-column prop="objectType" label="对象类型" width="120" />
        <el-table-column prop="objectKey" label="主体" min-width="160" />
        <el-table-column prop="count" label="疑点数" width="80" />
        <el-table-column prop="confirmed" label="确认" width="70" />
        <el-table-column prop="falsePositive" label="误报" width="70" />
        <el-table-column label="风险分布" min-width="180">
          <template #default="{ row }">
            <el-tag
              v-for="[risk, count] in riskEntries(row)"
              :key="risk"
              size="small"
              effect="plain"
              style="margin-right: 4px"
            >
              {{ risk }}×{{ count }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="疑点类型" min-width="220">
          <template #default="{ row }">
            <span style="font-size: 12px">{{ typeList(row) }}</span>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="section-card" shadow="never" style="margin-top: 12px" v-if="stats">
      <strong>误报回流规则统计</strong>
      <p class="stat-hint">
        误报按融合结论的 ruleFindingIds 反查规则；分母为该规则命中数，用于判断规则阈值是否需要调整。
      </p>
      <el-table :data="stats.ruleFeedback" size="small" style="margin-top: 8px">
        <el-table-column prop="ruleId" label="规则" min-width="190" />
        <el-table-column prop="ruleVersion" label="版本" width="90" />
        <el-table-column prop="ruleName" label="名称" min-width="170" />
        <el-table-column prop="hits" label="命中" width="70" />
        <el-table-column prop="confirmed" label="确认" width="70" />
        <el-table-column prop="falsePositives" label="误报" width="70" />
        <el-table-column label="误报率" width="100">
          <template #default="{ row }">{{ percent(row.falsePositiveRate) }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="section-card" shadow="never" style="margin-top: 12px" v-if="stats">
      <strong>筛查运行与引擎状态</strong>
      <el-table :data="runRows()" size="small" style="margin-top: 8px" empty-text="暂无运行">
        <el-table-column label="运行" width="110">
          <template #default="{ row }">{{ String(row.runId).slice(0, 8) }}…</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="120" />
        <el-table-column prop="providerName" label="模型 provider" width="160" />
        <el-table-column label="isModel" width="90">
          <template #default="{ row }">{{ String(row.isModel) }}</template>
        </el-table-column>
        <el-table-column label="引擎状态" min-width="240">
          <template #default="{ row }">
            <span style="font-size: 12px">{{ JSON.stringify(row.engines) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="融合摘要" min-width="220">
          <template #default="{ row }">
            <span style="font-size: 12px">{{ JSON.stringify(row.fusionSummary) }}</span>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="section-card" shadow="never" style="margin-top: 12px" v-if="stats">
      <strong>统计口径</strong>
      <el-descriptions :column="1" border size="small" style="margin-top: 8px">
        <el-descriptions-item
          v-for="(text, key) in stats.definitions"
          :key="key"
          :label="String(key)"
        >
          {{ text }}
        </el-descriptions-item>
      </el-descriptions>
    </el-card>
  </div>
</template>

<style scoped>
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
  margin-top: 12px;
}
.stat-card {
  border-radius: 10px;
}
.stat-label {
  font-size: 12px;
  color: #909399;
}
.stat-value {
  font-size: 26px;
  font-weight: 600;
  color: #1f2d3d;
  margin: 4px 0;
}
.stat-hint {
  font-size: 12px;
  color: #909399;
}
</style>
