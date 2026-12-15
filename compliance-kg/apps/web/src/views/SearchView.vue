<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  api,
  type DocumentItem,
  type Project,
  type RetrievalHit,
  type RetrievalMode,
  type RetrievalSearchResult,
} from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const documents = ref<DocumentItem[]>([])
const documentIds = ref<string[]>([])
const query = ref('投标保证金')
const mode = ref<RetrievalMode>('hybrid')
const topK = ref(10)
const validityStatus = ref<'ACTIVE' | 'REPEALED' | 'ALL'>('ACTIVE')
const loading = ref(false)
const result = ref<RetrievalSearchResult | null>(null)
const dialogVisible = ref(false)
const activeHit = ref<RetrievalHit | null>(null)

const tenantId = computed(() => appState.tenantId)
const diagnostics = computed(() => result.value?.diagnostics ?? {})
const channels = computed(
  () => (diagnostics.value.channels ?? {}) as Record<string, number>,
)
const embedding = computed(
  () => (diagnostics.value.embedding ?? {}) as Record<string, unknown>,
)
const relationDiagnostics = computed(
  () => (diagnostics.value.relation ?? {}) as Record<string, unknown>,
)
const warnings = computed(() => {
  const items = diagnostics.value.warnings
  return Array.isArray(items) ? items.map(String) : []
})

const modeOptions: Array<{ label: string; value: RetrievalMode }> = [
  { label: 'BM25', value: 'bm25' },
  { label: '向量', value: 'vector' },
  { label: '关系', value: 'relation' },
  { label: '混合（RRF）', value: 'hybrid' },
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

async function loadDocuments() {
  if (!tenantId.value || !projectId.value) return
  try {
    documents.value = await api.listDocuments(tenantId.value, projectId.value)
    documentIds.value = []
  } catch (error) {
    ElMessage.error(`加载文档失败：${(error as Error).message}`)
  }
}

async function search() {
  if (!tenantId.value || !projectId.value) return
  if (!query.value.trim()) {
    ElMessage.warning('请输入查询词')
    return
  }
  loading.value = true
  try {
    result.value = await api.searchRetrieval(tenantId.value, projectId.value, {
      query: query.value,
      mode: mode.value,
      topK: topK.value,
      filters: {
        documentIds: documentIds.value,
        validityStatus: validityStatus.value,
      },
    })
    ElMessage.success(`检索完成：${result.value.hits.length} 条命中（${mode.value}）`)
  } catch (error) {
    ElMessage.error(`检索失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

function escapeHtml(text: string) {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function escapeRegExp(text: string) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function highlight(hit: RetrievalHit) {
  const safe = escapeHtml(hit.snippet || '')
  const terms = [...(hit.matchedTerms ?? [])]
    .filter((item) => item.length >= 2)
    .sort((left, right) => right.length - left.length)
  if (!terms.length) return safe
  const pattern = new RegExp(`(${terms.map(escapeRegExp).join('|')})`, 'gi')
  return safe.replace(pattern, '<mark>$1</mark>')
}

function channelTagType(channel: string) {
  if (channel === 'BM25') return 'primary'
  if (channel === 'VECTOR') return 'success'
  return 'warning'
}

function openHit(hit: RetrievalHit) {
  activeHit.value = hit
  dialogVisible.value = true
}

function formatScore(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return value.toFixed(4)
}

watch(projectId, async () => {
  result.value = null
  await loadDocuments()
})

onMounted(async () => {
  await loadProjects()
  await loadDocuments()
})
</script>

<template>
  <div>
    <h2 class="page-title">混合检索</h2>
    <p class="page-subtitle">
      BM25（纯 Python）+ 向量（本地确定性 hash/TF-IDF，不是 BGE）+ 图谱关系召回；
      三路均支持租户、项目与条款效力过滤，混合模式用 RRF 去重融合并截断。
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
        <span>模式</span>
        <el-radio-group v-model="mode" size="small">
          <el-radio-button
            v-for="option in modeOptions"
            :key="option.value"
            :label="option.value"
          >
            {{ option.label }}
          </el-radio-button>
        </el-radio-group>
        <div class="spacer" />
        <span>TopK</span>
        <el-input-number v-model="topK" :min="1" :max="50" size="small" />
      </div>

      <div class="toolbar" style="margin-top: 10px">
        <el-input
          v-model="query"
          placeholder="例如：投标保证金 / 合同签订期限 / 发票金额"
          style="max-width: 420px"
          clearable
          @keyup.enter="search"
        />
        <el-select v-model="validityStatus" style="width: 150px" size="small">
          <el-option label="仅有效条款" value="ACTIVE" />
          <el-option label="仅已废止" value="REPEALED" />
          <el-option label="全部效力" value="ALL" />
        </el-select>
        <el-select
          v-model="documentIds"
          multiple
          collapse-tags
          clearable
          placeholder="全部文档"
          style="min-width: 260px; flex: 1"
          size="small"
        >
          <el-option
            v-for="document in documents"
            :key="document.id"
            :label="document.title"
            :value="document.id"
          />
        </el-select>
        <el-button type="primary" :loading="loading" @click="search">检索</el-button>
      </div>

      <div v-if="result" class="toolbar" style="margin-top: 10px">
        <el-tag effect="plain">运行 {{ result.runId.slice(0, 8) }}…</el-tag>
        <el-tag
          v-for="(count, channel) in channels"
          :key="channel"
          :type="channelTagType(String(channel))"
          size="small"
        >
          {{ channel }} {{ count }}
        </el-tag>
        <el-tag type="info" size="small">
          向量 {{ String(embedding.provider ?? '—') }}（isModel={{ String(embedding.isModel) }}）
        </el-tag>
        <el-tag v-if="relationDiagnostics.backend" type="info" size="small">
          图 {{ String(relationDiagnostics.backend) }}
        </el-tag>
        <div class="spacer" />
        <span style="color: #909399; font-size: 12px">
          命中 {{ result.hits.length }} 条
        </span>
      </div>
      <el-alert
        v-for="warning in warnings"
        :key="warning"
        type="warning"
        :closable="false"
        show-icon
        :title="warning"
        style="margin-top: 8px"
      />
      <el-alert
        v-if="result && result.mode === 'vector'"
        type="info"
        :closable="false"
        show-icon
        title="向量由本地 hash/TF-IDF 生成，仅用于演示与回归，不代表语义模型效果"
        style="margin-top: 8px"
      />
    </el-card>

    <el-card class="section-card" shadow="never" style="margin-top: 12px">
      <el-table :data="result?.hits ?? []" v-loading="loading" size="small" empty-text="暂无命中">
        <el-table-column label="#" width="50" align="center">
          <template #default="{ row }">{{ row.rank }}</template>
        </el-table-column>
        <el-table-column label="条款" min-width="220">
          <template #default="{ row }">
            <div><strong>{{ row.documentTitle }}</strong> · {{ row.clauseNo }}</div>
            <div style="font-size: 12px; color: #909399">
              {{ row.title || row.clauseType }} · v{{ row.versionNo }} ·
              {{ row.page ? `第 ${row.page} 页` : row.paragraphIndex ? `段落 ${row.paragraphIndex}` : '无坐标' }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="通道" width="180">
          <template #default="{ row }">
            <el-tag
              v-for="channel in row.channels"
              :key="channel"
              :type="channelTagType(channel)"
              size="small"
              style="margin-right: 4px"
            >
              {{ channel }}#{{ row.channelRanks[channel] }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="分数" width="130">
          <template #default="{ row }">
            <div style="font-size: 12px">
              {{ row.rrfScore !== null ? `RRF ${formatScore(row.rrfScore)}` : `score ${formatScore(row.score)}` }}
            </div>
            <div style="font-size: 11px; color: #909399">
              {{ Object.entries(row.scores).map(([key, value]) => `${key}:${formatScore(Number(value))}`).join(' · ') }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="片段（高亮）" min-width="360">
          <template #default="{ row }">
            <span class="snippet" v-html="highlight(row)" />
          </template>
        </el-table-column>
        <el-table-column label="效力" width="90">
          <template #default="{ row }">
            <el-tag :type="row.validityStatus === 'REPEALED' ? 'danger' : 'success'" size="small">
              {{ row.validityStatus }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openHit(row)">全文</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" title="条款全文与定位" width="60%">
      <template v-if="activeHit">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="文档">{{ activeHit.documentTitle }}</el-descriptions-item>
          <el-descriptions-item label="条款">{{ activeHit.clauseNo }}</el-descriptions-item>
          <el-descriptions-item label="版本">v{{ activeHit.versionNo }}</el-descriptions-item>
          <el-descriptions-item label="坐标">
            {{ activeHit.page ? `第 ${activeHit.page} 页` : '—' }}
            {{ activeHit.bbox ? `bbox=${JSON.stringify(activeHit.bbox)}` : '' }}
            {{ activeHit.paragraphIndex ? `段落 ${activeHit.paragraphIndex}` : '' }}
          </el-descriptions-item>
          <el-descriptions-item label="通道">
            {{ activeHit.channels.join(' / ') }}
          </el-descriptions-item>
          <el-descriptions-item label="RRF / score">
            {{ formatScore(activeHit.rrfScore ?? activeHit.score) }}
          </el-descriptions-item>
        </el-descriptions>
        <pre class="content-block">{{ activeHit.content }}</pre>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.snippet {
  font-size: 12px;
  line-height: 1.6;
  word-break: break-all;
}
.snippet :deep(mark) {
  background: #fff1b8;
  color: #ad6800;
  padding: 0 2px;
  border-radius: 2px;
}
.content-block {
  margin-top: 12px;
  background: #f7f8fa;
  padding: 12px;
  border-radius: 8px;
  white-space: pre-wrap;
  font-size: 13px;
  line-height: 1.7;
  max-height: 420px;
  overflow: auto;
}
</style>
