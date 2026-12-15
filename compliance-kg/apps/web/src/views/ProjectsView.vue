<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type Job, type Project } from '../api'
import { appState } from '../state'

const projects = ref<Project[]>([])
const jobs = ref<Job[]>([])
const loading = ref(false)
const creating = ref(false)
const dialogVisible = ref(false)
const pendingProjectId = ref('')

const form = reactive({ name: '', code: '', description: '' })

const tenantId = computed(() => appState.tenantId)
const activeJobCount = computed(
  () => jobs.value.filter((job) => job.status === 'QUEUED' || job.status === 'RUNNING').length,
)

let timer: number | undefined

async function loadProjects() {
  if (!tenantId.value) return
  loading.value = true
  try {
    projects.value = await api.listProjects(tenantId.value)
  } catch (error) {
    ElMessage.error(`加载项目失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function loadJobs() {
  if (!tenantId.value) return
  try {
    jobs.value = (await api.listJobs(tenantId.value)).slice(0, 10)
  } catch (error) {
    ElMessage.error(`加载任务失败：${(error as Error).message}`)
  }
}

async function refreshAll() {
  await Promise.all([loadProjects(), loadJobs()])
}

function openCreateDialog() {
  form.name = ''
  form.code = ''
  form.description = ''
  dialogVisible.value = true
}

async function submitProject() {
  if (!form.name.trim()) {
    ElMessage.warning('项目名称必填')
    return
  }
  creating.value = true
  try {
    await api.createProject(tenantId.value, {
      name: form.name.trim(),
      code: form.code.trim() || undefined,
      description: form.description.trim() || undefined,
    })
    ElMessage.success('项目已创建')
    dialogVisible.value = false
    await loadProjects()
  } catch (error) {
    ElMessage.error(`创建项目失败：${(error as Error).message}`)
  } finally {
    creating.value = false
  }
}

async function createSmokeJob(project: Project) {
  pendingProjectId.value = project.id
  try {
    await api.createJob(tenantId.value, project.id, {
      jobType: 'system.noop',
      payload: { note: `项目 ${project.name} 冒烟任务` },
    })
    ElMessage.success('任务已受理（HTTP 202），等待 worker 执行')
    await loadJobs()
  } catch (error) {
    ElMessage.error(`创建任务失败：${(error as Error).message}`)
  } finally {
    pendingProjectId.value = ''
  }
}

function statusTagType(status: Job['status']) {
  switch (status) {
    case 'SUCCEEDED':
      return 'success'
    case 'FAILED':
      return 'danger'
    case 'RUNNING':
      return 'warning'
    case 'CANCELLED':
      return 'info'
    default:
      return 'primary'
  }
}

function formatTime(value: string | null) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

watch(tenantId, refreshAll)
onMounted(async () => {
  await refreshAll()
  // 有未完成任务时轮询，直观展示 QUEUED → RUNNING → SUCCEEDED
  timer = window.setInterval(() => {
    if (activeJobCount.value > 0) void loadJobs()
  }, 3000)
})
onUnmounted(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div>
    <h2 class="page-title">项目列表</h2>
    <p class="page-subtitle">
      当前租户：{{ appState.tenants.find((t) => t.id === tenantId)?.name ?? '—' }}；接口 GET
      /v1/projects 只返回本租户数据。
    </p>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <el-button type="primary" @click="openCreateDialog">新建项目</el-button>
        <el-button :loading="loading" @click="refreshAll">刷新</el-button>
        <div class="spacer" />
        <el-text type="info" size="small">共 {{ projects.length }} 个项目</el-text>
      </div>

      <el-table :data="projects" :loading="loading" empty-text="当前租户暂无项目" stripe>
        <el-table-column prop="name" label="项目名称" min-width="180" />
        <el-table-column prop="code" label="项目编号" width="160">
          <template #default="{ row }">{{ row.code || '—' }}</template>
        </el-table-column>
        <el-table-column prop="domainPackId" label="领域包" width="100" />
        <el-table-column prop="status" label="状态" width="100" />
        <el-table-column label="创建时间" width="190">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              :loading="pendingProjectId === row.id"
              @click="createSmokeJob(row)"
            >
              发起冒烟任务
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <strong>最近任务</strong>
        <el-tag v-if="activeJobCount > 0" type="warning" effect="light" size="small">
          {{ activeJobCount }} 个任务未完成
        </el-tag>
        <div class="spacer" />
        <el-button size="small" @click="loadJobs">刷新任务</el-button>
      </div>
      <el-table :data="jobs" empty-text="暂无任务" size="small" stripe>
        <el-table-column prop="jobType" label="任务类型" width="150" />
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" effect="light" size="small">
              {{ row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="attempts" label="尝试次数" width="100" />
        <el-table-column label="创建时间" width="190">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="结果 / 错误" min-width="240">
          <template #default="{ row }">
            <span v-if="row.errorMessage" style="color: #d14343">{{ row.errorMessage }}</span>
            <span v-else-if="row.result" class="mono">{{ JSON.stringify(row.result) }}</span>
            <span v-else>—</span>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" title="新建项目" width="460px">
      <el-form label-width="88px">
        <el-form-item label="项目名称" required>
          <el-input v-model="form.name" maxlength="200" placeholder="例如：某风电场工程审计" />
        </el-form-item>
        <el-form-item label="项目编号">
          <el-input v-model="form.code" maxlength="64" placeholder="租户内唯一，可留空" />
        </el-form-item>
        <el-form-item label="项目描述">
          <el-input v-model="form.description" type="textarea" :rows="3" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitProject">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>
