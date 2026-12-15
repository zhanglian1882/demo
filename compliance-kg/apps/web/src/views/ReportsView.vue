<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  api,
  type Project,
  type ReportCompare,
  type ReportDetail,
  type ReportExport,
  type ReportItem,
  type ReportTemplate,
  type ScreeningRun,
} from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const templates = ref<ReportTemplate[]>([])
const templateId = ref('')
const runs = ref<ScreeningRun[]>([])
const runId = ref('')
const reports = ref<ReportItem[]>([])
const statusFilter = ref('')
const loading = ref(false)
const busy = ref(false)

const drawerVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<ReportDetail | null>(null)
const opinion = ref('')
const compare = ref<ReportCompare | null>(null)

const tenantId = computed(() => appState.tenantId)
const currentSection = computed(() => detail.value?.currentVersion?.content?.sections ?? [])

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

async function loadTemplates() {
  if (!tenantId.value) return
  try {
    templates.value = await api.listReportTemplates(tenantId.value)
    if (!templateId.value && templates.value.length > 0) {
      templateId.value = templates.value[0].templateId
    }
  } catch (error) {
    ElMessage.error(`加载报告模板失败：${(error as Error).message}`)
  }
}

async function loadRuns() {
  if (!tenantId.value || !projectId.value) return
  try {
    runs.value = await api.listScreeningRuns(tenantId.value, projectId.value, { limit: 20 })
    if (!runId.value && runs.value.length > 0) {
      runId.value = runs.value[0].id
    }
  } catch (error) {
    ElMessage.error(`加载筛查运行失败：${(error as Error).message}`)
  }
}

async function loadReports() {
  if (!tenantId.value || !projectId.value) return
  loading.value = true
  try {
    reports.value = await api.listReports(tenantId.value, projectId.value, {
      status: statusFilter.value || undefined,
    })
  } catch (error) {
    ElMessage.error(`加载报告台账失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function generateReport() {
  if (!templateId.value) {
    ElMessage.warning('请先选择报告模板')
    return
  }
  busy.value = true
  try {
    const created = await api.createReport(tenantId.value, projectId.value, {
      templateId: templateId.value,
      screeningRunId: runId.value || undefined,
    })
    ElMessage.success(`报告草稿已生成（v${created.versionNo}）`)
    await loadReports()
    await openReport(created.id)
  } catch (error) {
    ElMessage.error(`生成报告失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function openReport(reportId: string) {
  drawerVisible.value = true
  detailLoading.value = true
  detail.value = null
  compare.value = null
  opinion.value = ''
  try {
    detail.value = await api.getReport(tenantId.value, reportId)
  } catch (error) {
    ElMessage.error(`加载报告失败：${(error as Error).message}`)
  } finally {
    detailLoading.value = false
  }
}

async function reloadDetail() {
  if (!detail.value) return
  detail.value = await api.getReport(tenantId.value, detail.value.id)
  await loadReports()
}

async function submitReview() {
  if (!detail.value) return
  busy.value = true
  try {
    detail.value = await api.submitReportReview(tenantId.value, detail.value.id, opinion.value)
    ElMessage.success('报告已提交复核')
    opinion.value = ''
    await loadReports()
  } catch (error) {
    ElMessage.error(`提交复核失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function review(decision: 'APPROVE' | 'REJECT') {
  if (!detail.value) return
  if (decision === 'REJECT' && !opinion.value.trim()) {
    ElMessage.warning('驳回必须填写意见')
    return
  }
  busy.value = true
  try {
    detail.value = await api.reviewReport(tenantId.value, detail.value.id, {
      decision,
      opinion: opinion.value || undefined,
    })
    ElMessage.success(`报告复核已${decision === 'APPROVE' ? '通过' : '驳回'}`)
    opinion.value = ''
    await loadReports()
  } catch (error) {
    ElMessage.error(`复核失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function approve(decision: 'APPROVE' | 'REJECT') {
  if (!detail.value) return
  if (decision === 'REJECT' && !opinion.value.trim()) {
    ElMessage.warning('驳回必须填写意见')
    return
  }
  busy.value = true
  try {
    detail.value = await api.approveReport(tenantId.value, detail.value.id, {
      decision,
      opinion: opinion.value || undefined,
    })
    ElMessage.success(`报告审批已${decision === 'APPROVE' ? '通过' : '驳回'}`)
    opinion.value = ''
    await loadReports()
  } catch (error) {
    ElMessage.error(`审批失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function regenerate() {
  if (!detail.value) return
  busy.value = true
  try {
    detail.value = await api.regenerateReport(tenantId.value, detail.value.id)
    ElMessage.success(`已生成新版本 v${detail.value.versionNo}，状态回到 DRAFT`)
    await loadReports()
  } catch (error) {
    ElMessage.error(`重新生成失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function compareVersions() {
  if (!detail.value) return
  busy.value = true
  try {
    compare.value = await api.compareReportVersions(tenantId.value, detail.value.id)
  } catch (error) {
    ElMessage.error(`版本对比失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function exportReport(format: string) {
  if (!detail.value) return
  busy.value = true
  try {
    const row = await api.exportReport(tenantId.value, detail.value.id, format)
    ElMessage.success(
      `已导出 ${format.toUpperCase()}：${row.fileName}（SHA-256 ${row.sha256?.slice(0, 12)}…）`,
    )
    await reloadDetail()
  } catch (error) {
    ElMessage.error(`导出失败：${(error as Error).message}`)
  } finally {
    busy.value = false
  }
}

async function download(row: ReportExport) {
  if (!row.downloadUrl) return
  try {
    await api.downloadReportExport(tenantId.value, row.id)
  } catch (error) {
    ElMessage.error(`下载失败：${(error as Error).message}`)
  }
}

function reportTag(status: string) {
  if (status === 'APPROVED') return 'success'
  if (status === 'REJECTED') return 'danger'
  if (status === 'PENDING_REVIEW' || status === 'REVIEWED') return 'warning'
  return 'info'
}

function exportTag(status: string) {
  if (status === 'SUCCEEDED') return 'success'
  if (status === 'UNAVAILABLE') return 'warning'
  return 'danger'
}

function summaryTotal(summary: Record<string, unknown>): number {
  return Number(summary.total ?? 0)
}

function summaryPending(summary: Record<string, unknown>): number {
  const review = summary.review as Record<string, unknown> | undefined
  return Number(review?.pending ?? 0)
}

function changesOf(
  row: Record<string, unknown>,
): Record<string, { from: unknown; to: unknown }> {
  return (row.changes ?? {}) as Record<string, { from: unknown; to: unknown }>
}

function formatTime(value: string | null) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

function formatSize(value: number) {
  if (!value) return '—'
  if (value > 1024 * 1024) return `${(value / 1024 / 1024).toFixed(2)} MB`
  return `${(value / 1024).toFixed(1)} KB`
}

watch(projectId, async () => {
  runId.value = ''
  detail.value = null
  drawerVisible.value = false
  await Promise.all([loadRuns(), loadReports()])
})
watch(statusFilter, loadReports)

onMounted(async () => {
  await Promise.all([loadProjects(), loadTemplates()])
  await Promise.all([loadRuns(), loadReports()])
})
</script>

<template>
  <div>
    <h2 class="page-title">报告与导出</h2>
    <p class="page-subtitle">
      报告模板来自 domain-packs/audit/report-templates，变量绑定 Findings、复核结论、规则版本与条款出处。
      生成草稿即保存版本快照；报告必须完成复核与审批，且疑点全部复核后才能正式导出，
      导出文件带水印与 SHA-256 指纹。
    </p>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <span>项目</span>
        <el-select v-model="projectId" placeholder="选择项目" style="width: 210px">
          <el-option
            v-for="project in projects"
            :key="project.id"
            :label="`${project.name}（${project.code || '无编号'}）`"
            :value="project.id"
          />
        </el-select>
        <span>模板</span>
        <el-select v-model="templateId" placeholder="选择模板" style="width: 230px">
          <el-option
            v-for="template in templates"
            :key="template.templateId"
            :label="`${template.name} v${template.version}`"
            :value="template.templateId"
          />
        </el-select>
        <span>筛查运行</span>
        <el-select v-model="runId" clearable placeholder="最近一次" style="width: 220px">
          <el-option
            v-for="run in runs"
            :key="run.id"
            :label="`${run.id.slice(0, 8)}… ${run.status} / ${run.providerName}`"
            :value="run.id"
          />
        </el-select>
        <el-button type="primary" :loading="busy" @click="generateReport">生成报告草稿</el-button>
        <div class="spacer" />
        <span>状态</span>
        <el-select v-model="statusFilter" clearable placeholder="全部" style="width: 140px">
          <el-option label="DRAFT" value="DRAFT" />
          <el-option label="PENDING_REVIEW" value="PENDING_REVIEW" />
          <el-option label="REVIEWED" value="REVIEWED" />
          <el-option label="APPROVED" value="APPROVED" />
          <el-option label="REJECTED" value="REJECTED" />
        </el-select>
      </div>
      <div class="template-hint" v-if="templates.length">
        <el-tag
          v-for="template in templates"
          :key="template.templateId"
          effect="plain"
          size="small"
          style="margin-right: 6px"
        >
          {{ template.name }}：{{ template.description }}
        </el-tag>
      </div>
    </el-card>

    <el-card class="section-card" shadow="never" style="margin-top: 12px">
      <strong>报告台账</strong>
      <el-table :data="reports" v-loading="loading" size="small" empty-text="暂无报告" style="margin-top: 8px">
        <el-table-column label="状态" width="130">
          <template #default="{ row }">
            <el-tag :type="reportTag(row.status)" size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="title" label="标题" min-width="240" show-overflow-tooltip />
        <el-table-column prop="templateId" label="模板" width="190" />
        <el-table-column label="版本" width="70">
          <template #default="{ row }">v{{ row.versionNo }}</template>
        </el-table-column>
        <el-table-column label="疑点 / 复核" width="150">
          <template #default="{ row }">
            疑点 {{ summaryTotal(row.summary) }} · 待复核 {{ summaryPending(row.summary) }}
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openReport(row.id)">打开</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-drawer v-model="drawerVisible" title="报告详情与审批" size="76%">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <div class="toolbar">
            <strong>{{ detail.title }}</strong>
            <el-tag :type="reportTag(detail.status)">{{ detail.status }}</el-tag>
            <el-tag effect="plain">{{ detail.templateId }} v{{ detail.templateVersion }}</el-tag>
            <el-tag effect="plain">v{{ detail.versionNo }}</el-tag>
            <div class="spacer" />
            <span style="font-size: 12px; color: #909399">
              模板指纹 {{ detail.templateDigest.slice(0, 12) }}…
            </span>
          </div>

          <div class="toolbar" style="margin-top: 8px">
            <el-button
              v-if="['DRAFT', 'REJECTED'].includes(detail.status)"
              type="primary"
              :loading="busy"
              @click="submitReview"
            >
              提交复核
            </el-button>
            <el-button
              v-if="detail.status === 'PENDING_REVIEW'"
              type="success"
              :loading="busy"
              @click="review('APPROVE')"
            >
              复核通过
            </el-button>
            <el-button
              v-if="detail.status === 'PENDING_REVIEW'"
              type="danger"
              :loading="busy"
              @click="review('REJECT')"
            >
              复核驳回
            </el-button>
            <el-button
              v-if="detail.status === 'REVIEWED'"
              type="success"
              :loading="busy"
              @click="approve('APPROVE')"
            >
              审批通过
            </el-button>
            <el-button
              v-if="detail.status === 'REVIEWED'"
              type="danger"
              :loading="busy"
              @click="approve('REJECT')"
            >
              审批驳回
            </el-button>
            <el-button :loading="busy" @click="regenerate">重新生成新版本</el-button>
            <el-button :loading="busy" @click="compareVersions">版本对比</el-button>
            <div class="spacer" />
            <el-button
              type="primary"
              plain
              :loading="busy"
              :disabled="detail.status !== 'APPROVED'"
              @click="exportReport('docx')"
            >
              导出 Word
            </el-button>
            <el-button
              type="success"
              plain
              :loading="busy"
              :disabled="detail.status !== 'APPROVED'"
              @click="exportReport('xlsx')"
            >
              导出 Excel
            </el-button>
            <el-button
              type="danger"
              plain
              :loading="busy"
              :disabled="detail.status !== 'APPROVED'"
              @click="exportReport('pdf')"
            >
              导出 PDF
            </el-button>
          </div>
          <el-input
            v-model="opinion"
            type="textarea"
            :rows="2"
            placeholder="复核/审批意见（驳回必填）"
            style="margin-top: 8px"
          />

          <el-alert
            v-if="detail.status !== 'APPROVED'"
            type="warning"
            :closable="false"
            show-icon
            title="未完成复核与审批，禁止正式导出"
            style="margin-top: 8px"
          />
          <el-alert
            v-else
            type="success"
            :closable="false"
            show-icon
            title="报告已审批；若疑点复核结论变化，请重新生成版本后再导出"
            style="margin-top: 8px"
          />

          <h4>报告正文预览（当前版本）</h4>
          <div class="report-preview">
            <template v-for="section in currentSection" :key="section.id">
              <h5>{{ section.title }}</h5>
              <div v-if="section.fields?.length" class="field-grid">
                <div v-for="field in section.fields" :key="field.name" class="field-item">
                  <span class="field-label">{{ field.label }}</span>
                  <span>{{ field.value }}</span>
                </div>
              </div>
              <p v-for="(line, index) in section.paragraphs" :key="index">{{ line }}</p>
              <el-table
                v-if="section.type === 'table'"
                :data="section.rows || []"
                size="small"
                border
                style="margin-top: 6px"
              >
                <el-table-column
                  v-for="column in section.columns || []"
                  :key="column.key"
                  :prop="column.key"
                  :label="column.label"
                  min-width="110"
                  show-overflow-tooltip
                />
              </el-table>
            </template>
          </div>

          <h4>版本与快照</h4>
          <el-table :data="detail.versions" size="small">
            <el-table-column label="版本" width="70">
              <template #default="{ row }">
                v{{ row.versionNo }}
                <el-tag
                  v-if="row.id === detail.currentVersionId"
                  type="success"
                  size="small"
                  style="margin-left: 4px"
                >
                  当前
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="digest" label="SHA-256" min-width="260" show-overflow-tooltip />
            <el-table-column prop="note" label="说明" min-width="160" />
            <el-table-column label="生成时间" width="170">
              <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
            </el-table-column>
          </el-table>

          <div v-if="compare" class="compare-box">
            <h4>版本对比 v{{ compare.fromVersionNo }} → v{{ compare.toVersionNo }}</h4>
            <div class="toolbar">
              <el-tag type="success">新增 {{ compare.summary.added }}</el-tag>
              <el-tag type="danger">移除 {{ compare.summary.removed }}</el-tag>
              <el-tag type="warning">结论变化 {{ compare.summary.changed }}</el-tag>
              <el-tag effect="plain">内容变化 {{ compare.contentChanged }}</el-tag>
            </div>
            <el-table :data="compare.conclusionChanges" size="small" empty-text="无疑点结论变化">
              <el-table-column prop="objectKey" label="对象" width="140" />
              <el-table-column prop="findingType" label="疑点类型" min-width="180" />
              <el-table-column label="变化" min-width="360">
                <template #default="{ row }">
                  <div v-for="(change, field) in changesOf(row)" :key="field">
                    {{ field }}：{{ change.from }} → {{ change.to }}
                  </div>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <h4>审批记录</h4>
          <el-table :data="detail.approvals" size="small" empty-text="暂无审批记录">
            <el-table-column prop="action" label="动作" width="150" />
            <el-table-column label="状态流转" width="220">
              <template #default="{ row }">{{ row.fromStatus }} → {{ row.toStatus }}</template>
            </el-table-column>
            <el-table-column prop="opinion" label="意见" min-width="220" />
            <el-table-column prop="actorId" label="操作人" width="130" />
            <el-table-column label="时间" width="170">
              <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
            </el-table-column>
          </el-table>

          <h4>导出记录</h4>
          <el-table :data="detail.exports" size="small" empty-text="暂无导出记录">
            <el-table-column label="格式" width="70">
              <template #default="{ row }">{{ row.format.toUpperCase() }}</template>
            </el-table-column>
            <el-table-column label="状态" width="110">
              <template #default="{ row }">
                <el-tag :type="exportTag(row.status)" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="fileName" label="文件" min-width="180" show-overflow-tooltip />
            <el-table-column label="大小" width="90">
              <template #default="{ row }">{{ formatSize(row.sizeBytes) }}</template>
            </el-table-column>
            <el-table-column label="SHA-256" min-width="200">
              <template #default="{ row }">
                <span style="font-size: 11px">{{ row.sha256 || '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="字体" width="150">
              <template #default="{ row }">
                <span style="font-size: 11px">{{ row.fontMode || '—' }}</span>
                <el-tag v-if="row.fontMode && !row.fontEmbedded" type="warning" size="small">
                  未嵌入
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="errorMessage" label="失败原因" min-width="160" show-overflow-tooltip />
            <el-table-column label="操作" width="80" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="row.downloadUrl"
                  link
                  type="primary"
                  @click="download(row)"
                >
                  下载
                </el-button>
                <span v-else style="color: #c0c4cc">—</span>
              </template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.template-hint {
  margin-top: 8px;
  font-size: 12px;
}
.report-preview {
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 12px 16px;
  background: #fafbfc;
  max-height: 520px;
  overflow: auto;
}
.report-preview h5 {
  margin: 10px 0 6px;
  color: #303133;
}
.report-preview p {
  margin: 4px 0;
  font-size: 13px;
  color: #606266;
}
.field-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 6px 16px;
}
.field-item {
  display: flex;
  gap: 8px;
  font-size: 13px;
}
.field-label {
  color: #909399;
  min-width: 80px;
}
.compare-box {
  margin-top: 12px;
  border-top: 1px dashed #dcdfe6;
  padding-top: 8px;
}
</style>
