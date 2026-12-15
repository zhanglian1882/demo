<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  api,
  type Project,
  type ReviewDetail,
  type ReviewItem,
  type ReviewRecordItem,
} from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const items = ref<ReviewItem[]>([])
const history = ref<ReviewRecordItem[]>([])
const summary = ref<Record<string, unknown>>({})
const loading = ref(false)
const busy = ref(false)
const selected = ref<ReviewItem[]>([])

const stageFilter = ref('')
const riskFilter = ref('')
const reviewFilter = ref('')
const fusedFilter = ref('')
const keyword = ref('')

const drawerVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<ReviewDetail | null>(null)
const action = ref('CONFIRM')
const opinion = ref('')

const batchAction = ref('CONFIRM')
const batchOpinion = ref('')

const tenantId = computed(() => appState.tenantId)
const stages = computed(() =>
  Array.from(new Set(items.value.map((item) => item.stage).filter(Boolean))) as string[],
)
const pendingCount = computed(
  () => items.value.filter((item) => item.reviewDecision === 'PENDING').length,
)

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

async function loadItems() {
  if (!tenantId.value || !projectId.value) return
  loading.value = true
  try {
    items.value = await api.listReviewItems(tenantId.value, projectId.value, {
      stage: stageFilter.value || undefined,
      riskLevel: riskFilter.value || undefined,
      reviewStatus: reviewFilter.value || undefined,
      status: fusedFilter.value || undefined,
      keyword: keyword.value || undefined,
    })
  } catch (error) {
    ElMessage.error(`加载疑点失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function loadSummaryAndHistory() {
  if (!tenantId.value || !projectId.value) return
  try {
    const [summaryData, historyData] = await Promise.all([
      api.getReviewSummary(tenantId.value, projectId.value),
      api.listReviewHistory(tenantId.value, projectId.value, 50),
    ])
    summary.value = summaryData
    history.value = historyData
  } catch (error) {
    ElMessage.error(`加载复核概览失败：${(error as Error).message}`)
  }
}

async function refreshAll() {
  await Promise.all([loadItems(), loadSummaryAndHistory()])
}

async function openDetail(row: ReviewItem) {
  drawerVisible.value = true
  detailLoading.value = true
  detail.value = null
  action.value = row.reviewDecision === 'CONFIRMED' ? 'SUPPLEMENT' : 'CONFIRM'
  opinion.value = ''
  try {
    detail.value = await api.getReviewItem(tenantId.value, row.id)
  } catch (error) {
    ElMessage.error(`加载复核详情失败：${(error as Error).message}`)
  } finally {
    detailLoading.value = false
  }
}

async function submitAction() {
  if (!detail.value) return
  if (['FALSE_POSITIVE', 'SUPPLEMENT'].includes(action.value) && !opinion.value.trim()) {
    ElMessage.warning('误报与补充说明必须填写复核意见')
    return
  }
  busy.value = true
  try {
    const result = await api.reviewItemAction(tenantId.value, detail.value.item.id, {
      action: action.value,
      opinion: opinion.value || undefined,
    })
    ElMessage.success(`复核已记录：${result.record.fromStatus} → ${result.record.toStatus}`)
    opinion.value = ''
    await openDetail(result.item)
    await refreshAll()
  } catch (error) {
    ElMessage.error(`提交复核失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function submitBatch() {
  if (selected.value.length === 0) {
    ElMessage.warning('请先勾选要批量复核的疑点')
    return
  }
  if (['FALSE_POSITIVE', 'SUPPLEMENT'].includes(batchAction.value) && !batchOpinion.value.trim()) {
    ElMessage.warning('批量误报/补充说明必须填写复核意见')
    return
  }
  busy.value = true
  try {
    const result = await api.batchReview(tenantId.value, projectId.value, {
      targetIds: selected.value.map((item) => item.id),
      action: batchAction.value,
      opinion: batchOpinion.value || undefined,
    })
    ElMessage.success(
      `批量复核完成：成功 ${result.succeededCount} 条，跳过 ${result.skippedCount} 条`,
    )
    batchOpinion.value = ''
    selected.value = []
    await refreshAll()
  } catch (error) {
    ElMessage.error(`批量复核失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

function riskTag(level: string) {
  if (level === 'critical') return 'danger'
  if (level === 'high') return 'warning'
  if (level === 'medium') return 'primary'
  return 'info'
}

function decisionTag(decision: string) {
  if (decision === 'CONFIRMED') return 'success'
  if (decision === 'FALSE_POSITIVE') return 'danger'
  if (decision === 'NOT_REQUIRED') return 'info'
  return 'warning'
}

function citationTag(status: string) {
  if (status === 'ACCEPTED') return 'success'
  if (status === 'REJECTED') return 'danger'
  if (status === 'PARTIAL') return 'warning'
  return 'info'
}

function onSelectionChange(rows: ReviewItem[]) {
  selected.value = rows
}

function formatTime(value: string | null) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

function asJson(value: unknown) {
  return JSON.stringify(value ?? {}, null, 2)
}

watch(projectId, async () => {
  selected.value = []
  await refreshAll()
})
watch([stageFilter, riskFilter, reviewFilter, fusedFilter], loadItems)
watch(keyword, () => {
  if (keyword.value === '') void loadItems()
})

onMounted(async () => {
  await loadProjects()
  await refreshAll()
})
</script>

<template>
  <div>
    <h2 class="page-title">人工复核工作台</h2>
    <p class="page-subtitle">
      疑点按项目、环节、风险与复核状态筛选；详情展示条款原文与页码/bbox/段落坐标、规则与模型依据、
      推理链回放、引用校验结果。确认、误报、补充说明均逐条留痕，状态流转可追溯。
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
        <span>环节</span>
        <el-select v-model="stageFilter" clearable placeholder="全部" style="width: 120px">
          <el-option v-for="stage in stages" :key="stage" :label="stage" :value="stage" />
        </el-select>
        <span>风险</span>
        <el-select v-model="riskFilter" clearable placeholder="全部" style="width: 110px">
          <el-option label="严重" value="critical" />
          <el-option label="高" value="high" />
          <el-option label="中" value="medium" />
          <el-option label="低" value="low" />
        </el-select>
        <span>复核状态</span>
        <el-select v-model="reviewFilter" clearable placeholder="全部" style="width: 130px">
          <el-option label="待复核" value="PENDING" />
          <el-option label="确认疑点" value="CONFIRMED" />
          <el-option label="误报" value="FALSE_POSITIVE" />
          <el-option label="无需复核" value="NOT_REQUIRED" />
        </el-select>
        <span>融合状态</span>
        <el-select v-model="fusedFilter" clearable placeholder="全部" style="width: 130px">
          <el-option label="ALIGNED" value="ALIGNED" />
          <el-option label="CONFLICT" value="CONFLICT" />
          <el-option label="RULE_ONLY" value="RULE_ONLY" />
          <el-option label="MODEL_ONLY" value="MODEL_ONLY" />
        </el-select>
        <el-input
          v-model="keyword"
          placeholder="对象/疑点类型/描述"
          clearable
          style="width: 200px"
          @keyup.enter="loadItems"
        />
        <el-button :loading="loading" @click="refreshAll">刷新</el-button>
      </div>
      <div class="toolbar" style="margin-top: 8px">
        <el-tag type="warning">待复核 {{ pendingCount }}</el-tag>
        <el-tag type="success">已确认 {{ summary.confirmed ?? 0 }}</el-tag>
        <el-tag type="danger">误报 {{ summary.falsePositives ?? 0 }}</el-tag>
        <el-tag effect="plain">误报率 {{ Number(summary.falsePositiveRate ?? 0).toFixed(2) }}</el-tag>
        <el-tag effect="plain">规则命中 {{ summary.ruleHits ?? 0 }}</el-tag>
        <div class="spacer" />
        <span style="font-size: 12px; color: #909399">已勾选 {{ selected.length }} 条</span>
      </div>
    </el-card>

    <el-card class="section-card" shadow="never" style="margin-top: 12px">
      <div class="toolbar" style="margin-bottom: 8px">
        <strong>批量复核</strong>
        <el-select v-model="batchAction" style="width: 140px" size="small">
          <el-option label="确认疑点" value="CONFIRM" />
          <el-option label="标记误报" value="FALSE_POSITIVE" />
          <el-option label="补充说明" value="SUPPLEMENT" />
        </el-select>
        <el-input
          v-model="batchOpinion"
          placeholder="复核意见（误报/补充说明必填）"
          style="width: 320px"
          size="small"
        />
        <el-button type="primary" size="small" :loading="busy" @click="submitBatch">
          应用批量复核
        </el-button>
      </div>

      <el-table
        :data="items"
        v-loading="loading"
        size="small"
        empty-text="暂无疑点"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="42" />
        <el-table-column label="复核结论" width="110">
          <template #default="{ row }">
            <el-tag :type="decisionTag(row.reviewDecision)" size="small">
              {{ row.reviewDecisionLabel || row.reviewDecision }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="风险" width="70">
          <template #default="{ row }">
            <el-tag :type="riskTag(row.riskLevel)" size="small">{{ row.riskLabel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="环节" width="80">
          <template #default="{ row }">{{ row.stage || '—' }}</template>
        </el-table-column>
        <el-table-column label="对象 / 疑点" min-width="250">
          <template #default="{ row }">
            <div><strong>{{ row.objectKey }}</strong> · {{ row.findingType }}</div>
            <div style="font-size: 12px; color: #909399">
              {{ row.objectType }} · {{ row.status }} · 置信度
              {{ Number(row.confidence).toFixed(3) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="结论" min-width="220" show-overflow-tooltip />
        <el-table-column label="引用" width="95">
          <template #default="{ row }">
            <el-tag :type="citationTag(row.citationStatus)" size="small">
              {{ row.citationStatus }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作人 / 时间" width="160">
          <template #default="{ row }">
            <div>{{ row.reviewedBy || '—' }}</div>
            <div style="font-size: 11px; color: #909399">{{ formatTime(row.reviewedAt) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row)">复核</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="section-card" shadow="never" style="margin-top: 12px">
      <strong>最近复核记录</strong>
      <el-table :data="history" size="small" empty-text="暂无复核记录" style="margin-top: 8px">
        <el-table-column prop="action" label="动作" width="130" />
        <el-table-column label="状态流转" width="200">
          <template #default="{ row }">{{ row.fromStatus }} → {{ row.toStatus }}</template>
        </el-table-column>
        <el-table-column prop="opinion" label="意见" min-width="240" show-overflow-tooltip />
        <el-table-column prop="actorId" label="操作人" width="130" />
        <el-table-column label="时间" width="170">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-drawer v-model="drawerVisible" title="疑点复核详情" size="72%">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <h3 style="margin-top: 0">{{ detail.item.findingType }}</h3>
          <p>{{ detail.item.description }}</p>
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="对象">
              {{ detail.item.objectType }} / {{ detail.item.objectKey }}
            </el-descriptions-item>
            <el-descriptions-item label="环节">{{ detail.item.stage || '—' }}</el-descriptions-item>
            <el-descriptions-item label="融合状态">
              <el-tag size="small">{{ detail.item.status }}</el-tag>
              <el-tag
                v-if="detail.item.conflictLevel !== 'NONE'"
                type="danger"
                size="small"
                style="margin-left: 4px"
              >
                冲突 {{ detail.item.conflictLevel }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="风险 / 置信度">
              <el-tag :type="riskTag(detail.item.riskLevel)" size="small">
                {{ detail.item.riskLabel }}
              </el-tag>
              {{ Number(detail.item.confidence).toFixed(3) }}
            </el-descriptions-item>
            <el-descriptions-item label="复核状态">
              <el-tag :type="decisionTag(detail.item.reviewDecision)" size="small">
                {{ detail.item.reviewDecisionLabel }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="引用校验">
              <el-tag :type="citationTag(detail.item.citationStatus)" size="small">
                {{ detail.item.citationStatus }}
              </el-tag>
            </el-descriptions-item>
          </el-descriptions>

          <h4>复核操作</h4>
          <div class="toolbar">
            <el-select v-model="action" style="width: 150px">
              <el-option label="确认疑点" value="CONFIRM" />
              <el-option label="标记误报" value="FALSE_POSITIVE" />
              <el-option label="补充说明" value="SUPPLEMENT" />
              <el-option label="重新打开" value="REOPEN" />
            </el-select>
            <el-input
              v-model="opinion"
              type="textarea"
              :rows="2"
              placeholder="复核意见（误报/补充说明必填）"
              style="flex: 1"
            />
            <el-button type="primary" :loading="busy" @click="submitAction">提交复核</el-button>
          </div>

          <h4>条款原文与坐标</h4>
          <el-table :data="detail.clauses" size="small" empty-text="无条款证据">
            <el-table-column label="条款" width="130">
              <template #default="{ row }">
                <div>{{ row.clauseNo || row.clauseId || '—' }}</div>
                <div style="font-size: 11px; color: #909399">{{ row.documentTitle }}</div>
              </template>
            </el-table-column>
            <el-table-column label="定位" width="170">
              <template #default="{ row }">
                <div v-if="row.page">第 {{ row.page }} 页</div>
                <div v-if="row.paragraphIndex">段落 {{ row.paragraphIndex }}</div>
                <div v-if="row.bbox" style="font-size: 11px; color: #909399">
                  bbox={{ JSON.stringify(row.bbox) }}
                </div>
                <el-tag v-if="!row.resolved" type="danger" size="small">未解析</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="原文" min-width="360">
              <template #default="{ row }">
                <div v-if="row.content" style="white-space: pre-wrap">{{ row.content }}</div>
                <div v-else style="color: #f56c6c">{{ row.reason || '条款正本不可用' }}</div>
                <div v-if="row.quote" style="font-size: 12px; color: #606266; margin-top: 4px">
                  引文：{{ row.quote }}
                </div>
              </template>
            </el-table-column>
          </el-table>

          <h4>规则依据</h4>
          <el-table :data="detail.ruleBasis" size="small" empty-text="无规则依据">
            <el-table-column label="规则" min-width="200">
              <template #default="{ row }">
                <strong>{{ row.ruleId }}</strong> v{{ row.ruleVersion }}
                <div style="font-size: 12px; color: #909399">{{ row.ruleName }}</div>
              </template>
            </el-table-column>
            <el-table-column prop="legalBasisText" label="条款引用" min-width="220" />
            <el-table-column prop="checksum" label="规则校验和" width="160" show-overflow-tooltip />
          </el-table>
          <pre v-if="detail.ruleBasis.length" class="json-block">{{ asJson(detail.ruleBasis[0]) }}</pre>

          <h4>模型依据（本地启发式，非大模型）</h4>
          <el-table :data="detail.modelFindings" size="small" empty-text="无模型结论">
            <el-table-column prop="provider" label="provider" width="110" />
            <el-table-column prop="findingType" label="疑点类型" min-width="160" />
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

          <h4>推理链回放</h4>
          <el-table :data="detail.traces" size="small" empty-text="无推理链">
            <el-table-column prop="ruleId" label="规则" width="160" />
            <el-table-column prop="decision" label="裁决" width="100" />
            <el-table-column prop="stepCount" label="步骤" width="60" />
            <el-table-column label="判断步骤" min-width="360">
              <template #default="{ row }">
                <pre class="json-inline">{{ asJson(row.steps) }}</pre>
              </template>
            </el-table-column>
          </el-table>

          <h4>引用校验</h4>
          <el-table :data="detail.citationChecks" size="small" empty-text="无引用证据">
            <el-table-column label="结果" width="80">
              <template #default="{ row }">
                <el-tag :type="row.accepted ? 'success' : 'danger'" size="small">
                  {{ row.accepted ? '通过' : '拒绝' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="条款 / 坐标" min-width="200">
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
                {{ row.existenceOk ? '✓' : '✗' }} / {{ row.consistencyOk ? '✓' : '✗' }} /
                {{ row.coordinateOk ? '✓' : '✗' }}
              </template>
            </el-table-column>
            <el-table-column label="问题码" min-width="220">
              <template #default="{ row }">
                <el-tag
                  v-for="issue in row.issues"
                  :key="issue.code"
                  type="danger"
                  size="small"
                  effect="plain"
                  style="margin-right: 4px"
                >
                  {{ issue.code }}
                </el-tag>
                <span v-if="!row.issues.length" style="color: #67c23a">无</span>
              </template>
            </el-table-column>
            <el-table-column prop="quote" label="引文" min-width="220" show-overflow-tooltip />
          </el-table>

          <h4>复核历史</h4>
          <el-table :data="detail.history" size="small" empty-text="暂无复核记录">
            <el-table-column prop="action" label="动作" width="130" />
            <el-table-column label="状态流转" width="200">
              <template #default="{ row }">{{ row.fromStatus }} → {{ row.toStatus }}</template>
            </el-table-column>
            <el-table-column prop="opinion" label="意见" min-width="240" />
            <el-table-column prop="actorId" label="操作人" width="130" />
            <el-table-column label="时间" width="170">
              <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.json-block {
  background: #0f172a;
  color: #e2e8f0;
  padding: 10px;
  border-radius: 8px;
  font-size: 12px;
  max-height: 180px;
  overflow: auto;
}
.json-inline {
  margin: 0;
  font-size: 11px;
  max-height: 140px;
  overflow: auto;
  white-space: pre-wrap;
}
</style>
