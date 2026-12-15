<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage, type UploadFile } from 'element-plus'
import { api, type ClauseDetail, type ClauseItem, type DocumentItem, type Project } from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const projectId = ref('')
const documents = ref<DocumentItem[]>([])
const loading = ref(false)
const uploading = ref(false)
const pendingFile = ref<File | null>(null)
const docType = ref('REGULATION')

const activeDocument = ref<DocumentItem | null>(null)
const tree = ref<ClauseItem[]>([])
const treeLoading = ref(false)
const clause = ref<ClauseDetail | null>(null)
const clauseLoading = ref(false)
const tripleTab = ref('FUSED')

let timer: number | undefined

const tenantId = computed(() => appState.tenantId)
const pendingCount = computed(
  () =>
    documents.value.filter((doc) => {
      const status = doc.currentVersion?.parseStatus
      return status === 'QUEUED' || status === 'RUNNING'
    }).length,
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

async function loadDocuments() {
  if (!tenantId.value) return
  loading.value = true
  try {
    documents.value = await api.listDocuments(tenantId.value, projectId.value || undefined)
    if (activeDocument.value) {
      const refreshed = documents.value.find((doc) => doc.id === activeDocument.value?.id)
      if (refreshed) {
        activeDocument.value = refreshed
        if (refreshed.currentVersion?.parseStatus === 'SUCCEEDED' && tree.value.length === 0) {
          await loadTree(refreshed)
        }
      }
    }
  } catch (error) {
    ElMessage.error(`加载文档失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

function onFileChange(file: UploadFile) {
  pendingFile.value = (file.raw as File) ?? null
}

async function submitUpload() {
  if (!pendingFile.value) {
    ElMessage.warning('请先选择 PDF 或 DOCX 文件')
    return
  }
  uploading.value = true
  try {
    const { status, data } = await api.uploadDocument(
      tenantId.value,
      projectId.value,
      pendingFile.value,
      { docType: docType.value },
    )
    if (data.duplicate) {
      ElMessage.warning(`重复文件（SHA-256 已存在），复用文档 ${data.documentId.slice(0, 8)}…`)
    } else {
      ElMessage.success(`已受理（HTTP ${status}），任务 ${data.jobId?.slice(0, 8)}… 排队中`)
    }
    pendingFile.value = null
    await loadDocuments()
  } catch (error) {
    ElMessage.error(`上传失败：${(error as Error).message}`)
  } finally {
    uploading.value = false
  }
}

async function loadTree(document: DocumentItem) {
  treeLoading.value = true
  activeDocument.value = document
  clause.value = null
  try {
    tree.value = await api.getClauseTree(tenantId.value, document.id)
    if (tree.value.length === 0) {
      ElMessage.warning('该文档暂无条款（可能尚未解析成功）')
    }
  } catch (error) {
    tree.value = []
    ElMessage.error(`加载条款树失败：${(error as Error).message}`)
  } finally {
    treeLoading.value = false
  }
}

async function onNodeClick(node: ClauseItem) {
  clauseLoading.value = true
  try {
    clause.value = await api.getClause(tenantId.value, node.id)
  } catch (error) {
    ElMessage.error(`加载条款详情失败：${(error as Error).message}`)
  } finally {
    clauseLoading.value = false
  }
}

async function retry(document: DocumentItem) {
  const version = document.currentVersion
  if (!version) {
    ElMessage.warning('该文档还没有版本')
    return
  }
  try {
    await api.retryVersion(tenantId.value, document.id, version.id)
    ElMessage.success('已重新入队，等待 Worker 处理')
    await loadDocuments()
  } catch (error) {
    ElMessage.error(`重试失败：${(error as Error).message}`)
  }
}

function statusTagType(status?: string) {
  switch (status) {
    case 'SUCCEEDED':
      return 'success'
    case 'FAILED':
      return 'danger'
    case 'RUNNING':
      return 'warning'
    default:
      return 'info'
  }
}

function formatTime(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

watch(projectId, async () => {
  activeDocument.value = null
  tree.value = []
  clause.value = null
  await loadDocuments()
})

onMounted(async () => {
  await loadProjects()
  await loadDocuments()
  timer = window.setInterval(() => {
    if (pendingCount.value > 0) void loadDocuments()
  }, 3000)
})

onUnmounted(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div>
    <h2 class="page-title">文档与条款</h2>
    <p class="page-subtitle">
      上传 PDF/DOCX → 自动解析 → 按「章 / 节 / 条 / 项」切分 → 规则抽取 → 图谱投影。解析由 Worker
      异步执行，列表状态会自动刷新。
    </p>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <span>项目</span>
        <el-select v-model="projectId" placeholder="选择项目" style="width: 240px">
          <el-option v-for="p in projects" :key="p.id" :label="`${p.name}（${p.code || '无编号'}）`" :value="p.id" />
        </el-select>
        <el-select v-model="docType" style="width: 140px">
          <el-option label="法规" value="REGULATION" />
          <el-option label="政策" value="POLICY" />
          <el-option label="合同" value="CONTRACT" />
          <el-option label="技术规范" value="SPEC" />
          <el-option label="其他" value="OTHER" />
        </el-select>
        <div class="spacer" />
        <el-tag v-if="pendingCount > 0" type="warning" effect="light">
          {{ pendingCount }} 个文档解析中
        </el-tag>
        <el-button :loading="loading" @click="loadDocuments">刷新</el-button>
      </div>

      <el-upload
        :auto-upload="false"
        :limit="1"
        accept=".pdf,.docx"
        :on-change="onFileChange"
        :on-exceed="() => ElMessage.warning('一次上传一个文件')"
      >
        <el-button>选择文件</el-button>
        <template #tip>
          <div style="font-size: 12px; color: #7a8699; margin-top: 6px">
            支持 PDF / DOCX；相同 SHA-256 的文件在同一租户内会被识别为重复，不再新建版本。
          </div>
        </template>
      </el-upload>
      <div style="margin-top: 10px">
        <el-button type="primary" :loading="uploading" @click="submitUpload">上传并解析</el-button>
      </div>
    </el-card>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <strong>文档列表</strong>
        <div class="spacer" />
        <el-text type="info" size="small">共 {{ documents.length }} 份</el-text>
      </div>
      <el-table :data="documents" :loading="loading" empty-text="当前项目暂无文档" size="small" stripe>
        <el-table-column prop="title" label="标题" min-width="200" />
        <el-table-column prop="docType" label="类型" width="110" />
        <el-table-column label="版本" width="80">
          <template #default="{ row }">v{{ row.currentVersion?.versionNo ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="解析状态" width="110">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.currentVersion?.parseStatus)" size="small" effect="light">
              {{ row.currentVersion?.parseStatus ?? '—' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="页数 / 条款" width="120">
          <template #default="{ row }">
            {{ row.currentVersion?.pageCount ?? '—' }} / {{ row.currentVersion?.clauseCount ?? '—' }}
          </template>
        </el-table-column>
        <el-table-column label="上传时间" width="180">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="loadTree(row)">查看条款</el-button>
            <el-button
              v-if="row.currentVersion?.parseStatus === 'FAILED'"
              link
              type="warning"
              @click="retry(row)"
            >
              重试解析
            </el-button>
            <router-link :to="`/graph?documentId=${row.id}`" style="margin-left: 8px; font-size: 13px">
              查看图谱
            </router-link>
          </template>
        </el-table-column>
      </el-table>
      <el-alert
        v-if="documents.some((d) => d.currentVersion?.parseStatus === 'FAILED')"
        type="error"
        :closable="false"
        show-icon
        style="margin-top: 12px"
        title="存在解析失败的文档（异常队列）"
        description="失败原因见文档详情；修复文件后可点击「重试解析」重新入队。"
      />
    </el-card>

    <el-row v-if="activeDocument" :gutter="16">
      <el-col :span="10">
        <el-card shadow="never">
          <div class="toolbar">
            <strong>条款树</strong>
            <div class="spacer" />
            <el-text type="info" size="small">{{ activeDocument.title }}</el-text>
          </div>
          <el-tree
            v-if="tree.length"
            v-loading="treeLoading"
            :data="tree"
            node-key="id"
            :props="{ label: 'clauseNo', children: 'children' }"
            default-expand-all
            highlight-current
            @node-click="onNodeClick"
          >
            <template #default="{ data }">
              <span style="font-size: 13px">
                <span style="color: #2f6fed">{{ data.clauseNo }}</span>
                <span v-if="data.title" style="margin-left: 6px">{{ data.title }}</span>
                <span style="color: #9aa5b5; margin-left: 6px">p{{ data.page ?? '—' }}</span>
              </span>
            </template>
          </el-tree>
          <el-empty v-else description="暂无条款" />
        </el-card>
      </el-col>
      <el-col :span="14">
        <el-card shadow="never" v-loading="clauseLoading">
          <template v-if="clause">
            <div class="toolbar">
              <strong>{{ clause.clauseNo }}</strong>
              <el-tag size="small" effect="plain">{{ clause.clauseType }}</el-tag>
              <el-tag size="small" type="info" effect="plain">第 {{ clause.page ?? '—' }} 页</el-tag>
              <div class="spacer" />
              <el-text type="info" size="small" class="mono">
                bbox {{ clause.bbox ? `[${clause.bbox.map((v) => Math.round(v)).join(', ')}]` : '不可用' }}
              </el-text>
            </div>
            <div class="clause-content">{{ clause.content }}</div>

            <el-tabs v-model="tripleTab" style="margin-top: 16px">
              <el-tab-pane label="融合三元组" name="FUSED">
                <el-table :data="clause.fusedTriples" size="small" empty-text="无" stripe>
                  <el-table-column prop="predicate" label="谓词" width="170" />
                  <el-table-column prop="objectType" label="宾语类型" width="120" />
                  <el-table-column prop="objectValue" label="宾语" min-width="200" />
                  <el-table-column label="置信度" width="90">
                    <template #default="{ row }">{{ row.confidence.toFixed(2) }}</template>
                  </el-table-column>
                </el-table>
              </el-tab-pane>
              <el-tab-pane label="候选三元组" name="CANDIDATE">
                <el-table :data="clause.candidateTriples" size="small" empty-text="无" stripe>
                  <el-table-column prop="predicate" label="谓词" width="170" />
                  <el-table-column prop="objectValue" label="宾语" min-width="260" />
                </el-table>
              </el-tab-pane>
              <el-tab-pane label="实体" name="ENTITY">
                <el-table :data="clause.entities" size="small" empty-text="无" stripe>
                  <el-table-column prop="entityType" label="类型" width="130" />
                  <el-table-column prop="value" label="原文" min-width="220" />
                  <el-table-column label="偏移" width="110">
                    <template #default="{ row }">{{ row.startOffset }}-{{ row.endOffset }}</template>
                  </el-table-column>
                  <el-table-column label="页码" width="80">
                    <template #default="{ row }">{{ row.page ?? '—' }}</template>
                  </el-table-column>
                </el-table>
              </el-tab-pane>
            </el-tabs>
          </template>
          <el-empty v-else description="点击左侧条款查看正文、坐标与抽取结果" />
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<style scoped>
.clause-content {
  white-space: pre-wrap;
  line-height: 1.8;
  font-size: 14px;
  background: #fbfcfe;
  border: 1px solid #eef1f7;
  border-radius: 8px;
  padding: 14px 16px;
}
</style>
