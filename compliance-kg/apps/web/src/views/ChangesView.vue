<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  api,
  type ChangeSet,
  type ChangeSetDetail,
  type ClauseDiff,
  type DocumentItem,
  type DocumentVersion,
  type ImpactItem,
  type ImpactPreview,
  type VersionCompare,
} from '../api'
import { appState } from '../state'

const documents = ref<DocumentItem[]>([])
const documentId = ref('')
const versions = ref<DocumentVersion[]>([])
const fromVersionId = ref('')
const toVersionId = ref('')

const compare = ref<VersionCompare | null>(null)
const impact = ref<ImpactPreview | null>(null)
const changeSets = ref<ChangeSet[]>([])
const selected = ref<ChangeSetDetail | null>(null)
const pendingReview = ref<ClauseDiff[]>([])

const loading = ref(false)
const comparing = ref(false)
const impacting = ref(false)
const creating = ref(false)
const acting = ref(false)
const detailVisible = ref(false)

const tenantId = computed(() => appState.tenantId)
const canCompare = computed(() => Boolean(documentId.value && fromVersionId.value && toVersionId.value))

const CHANGE_LABEL: Record<string, string> = {
  ADDED: '新增',
  MODIFIED: '修改',
  REPEALED: '废止',
  SPLIT: '拆分',
  MERGED: '合并',
}

function changeTag(type: string) {
  if (type === 'ADDED') return 'success'
  if (type === 'MODIFIED') return 'warning'
  if (type === 'REPEALED') return 'danger'
  if (type === 'SPLIT') return 'info'
  return 'primary'
}

function statusTag(status: string) {
  if (status === 'applied') return 'success'
  if (status === 'rolled_back') return 'info'
  return 'warning'
}

function formatTime(value: string | null | undefined) {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

function escapeHtml(text: string) {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function highlightPair(before: string, after: string) {
  const a = before || ''
  const b = after || ''
  let start = 0
  const max = Math.min(a.length, b.length)
  while (start < max && a[start] === b[start]) start += 1
  let endA = a.length
  let endB = b.length
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA -= 1
    endB -= 1
  }
  const left =
    escapeHtml(a.slice(0, start)) +
    (start < endA ? `<del class="diff-del">${escapeHtml(a.slice(start, endA))}</del>` : '') +
    escapeHtml(a.slice(endA))
  const right =
    escapeHtml(b.slice(0, start)) +
    (start < endB ? `<ins class="diff-ins">${escapeHtml(b.slice(start, endB))}</ins>` : '') +
    escapeHtml(b.slice(endB))
  return { left, right }
}

function diffHtml(row: ClauseDiff) {
  const before = (row.fromContent || []).join('\n\n')
  const after = (row.toContent || []).join('\n\n')
  return highlightPair(before, after)
}

function impactDetail(item: ImpactItem) {
  const detail = item.detail || {}
  if (item.itemType === 'RULE') {
    return `${detail.ruleId}@${detail.version} · 优先级 ${detail.priority ?? '-'} · 疑点类型 ${detail.findingType ?? '-'}`
  }
  if (item.itemType === 'FINDING') {
    return `规则 ${detail.ruleId}@${detail.ruleVersion} · ${detail.riskLevel} · ${detail.note ?? ''}`
  }
  if (item.itemType === 'INDEX') {
    return `重建 ${(detail.upsertClauseNos as string[])?.length ?? 0} 条 / 删除 ${(detail.deleteClauseNos as string[])?.length ?? 0} 条 · ${detail.target}`
  }
  if (item.itemType === 'CLAUSE') {
    return `旧版本 ${(detail.fromClauseNos as string[])?.join('、') || '—'} → 新版本 ${(detail.toClauseNos as string[])?.join('、') || '—'}`
  }
  return JSON.stringify(detail).slice(0, 160)
}

async function loadDocuments() {
  if (!tenantId.value) return
  loading.value = true
  try {
    documents.value = await api.listDocuments(tenantId.value)
    if (documents.value.length > 0) {
      const exists = documents.value.some((item) => item.id === documentId.value)
      if (!exists) {
        documentId.value = documents.value[0].id
        await loadVersions()
      }
    } else {
      documentId.value = ''
      versions.value = []
    }
  } catch (error) {
    ElMessage.error(`加载文档失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

async function loadVersions() {
  if (!tenantId.value || !documentId.value) return
  try {
    const detail = await api.getDocument(tenantId.value, documentId.value)
    versions.value = detail.versions ?? []
    const parsed = versions.value.filter((item) => item.parseStatus === 'SUCCEEDED')
    if (parsed.length >= 2) {
      fromVersionId.value = parsed[parsed.length - 2].id
      toVersionId.value = parsed[parsed.length - 1].id
    } else {
      fromVersionId.value = parsed[0]?.id ?? ''
      toVersionId.value = parsed[parsed.length - 1]?.id ?? ''
    }
    compare.value = null
    impact.value = null
    await loadChangeSets()
  } catch (error) {
    ElMessage.error(`加载版本失败：${(error as Error).message}`)
  }
}

async function loadChangeSets() {
  if (!tenantId.value || !documentId.value) {
    changeSets.value = []
    return
  }
  try {
    changeSets.value = await api.listChangeSets(tenantId.value, { documentId: documentId.value })
  } catch (error) {
    ElMessage.error(`加载变更集失败：${(error as Error).message}`)
  }
}

async function runCompare() {
  if (!canCompare.value) return
  comparing.value = true
  try {
    compare.value = await api.compareVersions(tenantId.value, documentId.value, {
      fromVersionId: fromVersionId.value,
      toVersionId: toVersionId.value,
    })
  } catch (error) {
    ElMessage.error(`版本对比失败：${(error as Error).message}`)
  } finally {
    comparing.value = false
  }
}

async function runImpact() {
  if (!canCompare.value) return
  impacting.value = true
  try {
    impact.value = await api.previewImpact(tenantId.value, documentId.value, {
      fromVersionId: fromVersionId.value,
      toVersionId: toVersionId.value,
    })
  } catch (error) {
    ElMessage.error(`影响分析失败：${(error as Error).message}`)
  } finally {
    impacting.value = false
  }
}

async function createChangeSet() {
  if (!canCompare.value) return
  creating.value = true
  try {
    const detail = await api.createChangeSet(tenantId.value, documentId.value, {
      fromVersionId: fromVersionId.value,
      toVersionId: toVersionId.value,
    })
    ElMessage.success(`已创建变更集（差异 ${detail.diffs.length} 条，待确认 ${detail.diffs.filter((item) => item.needsReview && item.reviewStatus === 'pending').length} 条）`)
    await loadChangeSets()
    selected.value = detail
    pendingReview.value = detail.diffs.filter(
      (item) => item.needsReview && item.reviewStatus === 'pending',
    )
    detailVisible.value = true
  } catch (error) {
    ElMessage.error(`创建变更集失败：${(error as Error).message}`)
  } finally {
    creating.value = false
  }
}

async function openDetail(row: ChangeSet) {
  try {
    selected.value = await api.getChangeSet(tenantId.value, row.id)
    pendingReview.value = await api.listClauseDiffs(tenantId.value, {
      changeSetId: row.id,
      needsReview: true,
      reviewStatus: 'pending',
    })
    detailVisible.value = true
  } catch (error) {
    ElMessage.error(`加载变更集详情失败：${(error as Error).message}`)
  }
}

async function refreshDetail() {
  if (!selected.value) return
  selected.value = await api.getChangeSet(tenantId.value, selected.value.id)
  pendingReview.value = await api.listClauseDiffs(tenantId.value, {
    changeSetId: selected.value.id,
    needsReview: true,
    reviewStatus: 'pending',
  })
  await loadChangeSets()
}

async function applyChangeSet(force = false) {
  if (!selected.value) return
  if (!force) {
    try {
      await ElMessageBox.confirm(
        '应用后会更新条款效力、图谱投影与索引占位；任一步失败会整体回滚。确认应用？',
        '应用变更集',
        { type: 'warning' },
      )
    } catch {
      return
    }
  }
  acting.value = true
  try {
    const result = await api.applyChangeSet(tenantId.value, selected.value.id, force)
    ElMessage.success(result.alreadyApplied ? '变更集已应用（幂等返回）' : '变更集已应用')
    await refreshDetail()
  } catch (error) {
    const message = (error as Error).message
    if (!force && message.includes('待人工确认')) {
      try {
        await ElMessageBox.confirm(`${message}。是否强制应用？`, '存在待确认差异', {
          type: 'warning',
        })
      } catch {
        return
      }
      await applyChangeSet(true)
    } else {
      ElMessage.error(`应用失败：${message}`)
    }
  } finally {
    acting.value = false
  }
}

async function rollbackChangeSet() {
  if (!selected.value) return
  try {
    await ElMessageBox.confirm(
      '回退会按快照恢复图谱与条款效力，索引占位标记 REVERTED；历史 Finding 不会改变。确认回退？',
      '回退变更集',
      { type: 'warning' },
    )
  } catch {
    return
  }
  acting.value = true
  try {
    const result = await api.rollbackChangeSet(tenantId.value, selected.value.id)
    ElMessage.success(
      result.alreadyRolledBack
        ? '变更集已回退（幂等返回）'
        : `已按快照回退（恢复节点 ${result.restored.nodes ?? 0}、索引 ${result.indexesReverted} 条）`,
    )
    await refreshDetail()
  } catch (error) {
    ElMessage.error(`回退失败：${(error as Error).message}`)
  } finally {
    acting.value = false
  }
}

async function reviewDiff(row: ClauseDiff, decision: 'CONFIRMED' | 'REJECTED') {
  let note = ''
  try {
    const result = await ElMessageBox.prompt(
      decision === 'CONFIRMED'
        ? '确认该差异的锚定关系（可选备注）'
        : '驳回该差异锚定（可选备注）',
      decision === 'CONFIRMED' ? '人工确认' : '驳回差异',
      { inputPlaceholder: '备注（可选）', confirmButtonText: '提交', cancelButtonText: '取消' },
    )
    note = result.value ?? ''
  } catch {
    return
  }
  acting.value = true
  try {
    await api.reviewClauseDiff(tenantId.value, row.id, { decision, note })
    ElMessage.success(decision === 'CONFIRMED' ? '已确认锚定' : '已驳回')
    await refreshDetail()
  } catch (error) {
    ElMessage.error(`提交失败：${(error as Error).message}`)
  } finally {
    acting.value = false
  }
}

watch(tenantId, async () => {
  documentId.value = ''
  compare.value = null
  impact.value = null
  selected.value = null
  await loadDocuments()
})

onMounted(loadDocuments)
</script>

<template>
  <div>
    <h2 class="page-title">版本对比与变更集</h2>
    <p class="page-subtitle">
      同一文档 v1/v2 条款比对（新增 / 修改 / 废止 / 拆分 / 合并）→ 影响分析（条款 → 实体/关系 → 规则 → 历史
      Finding → 索引）→ 变更集应用与快照回退。历史 Finding 只读，回退后保持不变。
    </p>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <el-select
          v-model="documentId"
          placeholder="选择文档"
          style="width: 300px"
          :loading="loading"
          @change="loadVersions"
        >
          <el-option
            v-for="item in documents"
            :key="item.id"
            :label="item.title"
            :value="item.id"
          />
        </el-select>
        <el-select v-model="fromVersionId" placeholder="旧版本" style="width: 180px">
          <el-option
            v-for="item in versions"
            :key="item.id"
            :label="`v${item.versionNo} · ${item.parseStatus}`"
            :value="item.id"
          />
        </el-select>
        <span style="color: #909399">→</span>
        <el-select v-model="toVersionId" placeholder="新版本" style="width: 180px">
          <el-option
            v-for="item in versions"
            :key="item.id"
            :label="`v${item.versionNo} · ${item.parseStatus}`"
            :value="item.id"
          />
        </el-select>
        <el-button type="primary" :loading="comparing" :disabled="!canCompare" @click="runCompare">
          版本对比
        </el-button>
        <el-button :loading="impacting" :disabled="!canCompare" @click="runImpact">影响分析</el-button>
        <el-button :loading="creating" :disabled="!canCompare" @click="createChangeSet">
          创建变更集
        </el-button>
        <div class="spacer" />
        <el-tag v-if="compare" effect="plain">
          差异 {{ compare.summary.total }} · 待确认 {{ compare.summary.needsReview }}
        </el-tag>
      </div>
      <el-empty
        v-if="documents.length === 0"
        description="当前租户暂无文档：请先在「文档与条款」上传 v1，并以同一 documentId 追加 v2"
        :image-size="60"
      />
    </el-card>

    <el-card v-if="compare" class="section-card" shadow="never">
      <div class="toolbar">
        <h3 style="margin: 0">条款差异</h3>
        <el-tag type="success" effect="plain">新增 {{ compare.summary.added }}</el-tag>
        <el-tag type="warning" effect="plain">修改 {{ compare.summary.modified }}</el-tag>
        <el-tag type="danger" effect="plain">废止 {{ compare.summary.repealed }}</el-tag>
        <el-tag type="info" effect="plain">拆分 {{ compare.summary.split }}</el-tag>
        <el-tag type="primary" effect="plain">合并 {{ compare.summary.merged }}</el-tag>
        <div class="spacer" />
        <span style="font-size: 12px; color: #7a8699">
          v{{ compare.fromVersion.versionNo }} → v{{ compare.toVersion.versionNo }}
        </span>
      </div>

      <el-table :data="compare.diffs" size="small" row-key="id" style="margin-top: 10px">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="diff-grid">
              <div class="diff-panel">
                <div class="diff-head">旧版本（v{{ compare.fromVersion.versionNo }}）</div>
                <div class="diff-body" v-html="diffHtml(row).left || '（无对应条款）'"></div>
              </div>
              <div class="diff-panel">
                <div class="diff-head">新版本（v{{ compare.toVersion.versionNo }}）</div>
                <div class="diff-body" v-html="diffHtml(row).right || '（无对应条款）'"></div>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="90">
          <template #default="{ row }">
            <el-tag :type="changeTag(row.changeType)" size="small">
              {{ CHANGE_LABEL[row.changeType] ?? row.changeType }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="clauseNo" label="条款号" width="120" />
        <el-table-column label="对齐" min-width="180">
          <template #default="{ row }">
            {{ (row.fromTitle || []).join('、') || '—' }} →
            {{ (row.toTitle || []).join('、') || '—' }}
          </template>
        </el-table-column>
        <el-table-column label="相似度" width="110" align="center">
          <template #default="{ row }">{{ Math.round((row.similarity ?? 0) * 100) }}%</template>
        </el-table-column>
        <el-table-column label="人工确认" width="120" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.needsReview" type="warning" size="small">
              {{ row.reviewStatus === 'pending' ? '待确认' : row.reviewStatus }}
            </el-tag>
            <span v-else style="color: #909399">自动锚定</span>
          </template>
        </el-table-column>
        <el-table-column label="对齐方法" min-width="150">
          <template #default="{ row }">{{ row.detail?.method ?? '—' }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card v-if="impact" class="section-card" shadow="never">
      <div class="toolbar">
        <h3 style="margin: 0">影响清单</h3>
        <el-tag effect="plain">条款 {{ impact.summary.clauses }}</el-tag>
        <el-tag effect="plain">实体 {{ impact.summary.entities }}</el-tag>
        <el-tag effect="plain">关系 {{ impact.summary.triples }}</el-tag>
        <el-tag effect="plain">规则 {{ impact.summary.rules }}</el-tag>
        <el-tag type="danger" effect="plain">
          历史 Finding {{ impact.summary.findings }}（受保护）
        </el-tag>
        <el-tag type="info" effect="plain">索引 {{ impact.summary.indexUpserts }}</el-tag>
      </div>
      <el-table :data="impact.items" size="small" style="margin-top: 10px">
        <el-table-column prop="itemType" label="类型" width="110" />
        <el-table-column prop="objectType" label="对象" width="150" />
        <el-table-column prop="label" label="对象 / 说明" min-width="240" />
        <el-table-column prop="count" label="数量" width="80" align="center" />
        <el-table-column label="受保护" width="90" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.protected" type="danger" size="small">只读</el-tag>
            <span v-else style="color: #909399">可再生</span>
          </template>
        </el-table-column>
        <el-table-column label="详情" min-width="320">
          <template #default="{ row }">{{ impactDetail(row) }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <h3 style="margin: 0">变更集</h3>
        <el-button size="small" @click="loadChangeSets">刷新</el-button>
        <div class="spacer" />
        <span style="font-size: 12px; color: #7a8699">
          状态：draft（已生成快照）→ applied（已更新条款效力/图谱/索引）→ rolled_back（按快照恢复）
        </span>
      </div>
      <el-table :data="changeSets" size="small" empty-text="暂无变更集，请选择两个版本后创建">
        <el-table-column prop="title" label="变更集" min-width="260" />
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status)" size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="差异 / 影响" width="180">
          <template #default="{ row }">
            差异 {{ row.summary?.diff?.total ?? 0 }} · 待确认 {{ row.summary?.diff?.needsReview ?? 0 }}
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="180">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-drawer v-model="detailVisible" title="变更集详情" size="72%" top="3vh">
      <div v-if="selected">
        <div class="toolbar">
          <el-tag :type="statusTag(selected.status)">{{ selected.status }}</el-tag>
          <span style="color: #7a8699">{{ selected.title }}</span>
          <div class="spacer" />
          <el-button
            type="primary"
            size="small"
            :loading="acting"
            :disabled="selected.status !== 'draft'"
            @click="applyChangeSet(false)"
          >
            应用变更集
          </el-button>
          <el-button
            type="warning"
            size="small"
            :loading="acting"
            :disabled="selected.status !== 'applied'"
            @click="rollbackChangeSet"
          >
            按快照回退
          </el-button>
        </div>

        <el-descriptions :column="3" size="small" border style="margin-top: 10px">
          <el-descriptions-item label="应用时间">
            {{ formatTime(selected.appliedAt) }}
          </el-descriptions-item>
          <el-descriptions-item label="回退时间">
            {{ formatTime(selected.rolledBackAt) }}
          </el-descriptions-item>
          <el-descriptions-item label="错误信息">
            {{ selected.errorMessage ?? '—' }}
          </el-descriptions-item>
        </el-descriptions>

        <h4>人工确认队列（{{ pendingReview.length }}）</h4>
        <el-empty
          v-if="pendingReview.length === 0"
          description="没有待确认差异"
          :image-size="50"
        />
        <el-table v-else :data="pendingReview" size="small">
          <el-table-column prop="clauseNo" label="条款号" width="120" />
          <el-table-column label="类型" width="90">
            <template #default="{ row }">
              <el-tag :type="changeTag(row.changeType)" size="small">
                {{ CHANGE_LABEL[row.changeType] }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="锚定" min-width="220">
            <template #default="{ row }">
              {{ (row.fromTitle || []).join('、') || '—' }} →
              {{ (row.toTitle || []).join('、') || '—' }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="170">
            <template #default="{ row }">
              <el-button link type="success" @click="reviewDiff(row, 'CONFIRMED')">确认</el-button>
              <el-button link type="danger" @click="reviewDiff(row, 'REJECTED')">驳回</el-button>
            </template>
          </el-table-column>
        </el-table>

        <h4>图谱快照</h4>
        <el-table :data="selected.snapshots" size="small" empty-text="无快照">
          <el-table-column prop="id" label="快照 ID" min-width="280" />
          <el-table-column prop="status" label="状态" width="100" />
          <el-table-column label="节点 / 关系 / 条款状态" width="210">
            <template #default="{ row }">
              {{ row.nodeCount }} / {{ row.edgeCount }} / {{ row.clauseCount }}
            </template>
          </el-table-column>
          <el-table-column label="digest" min-width="220">
            <template #default="{ row }">{{ row.digest.slice(0, 16) }}…</template>
          </el-table-column>
          <el-table-column label="创建时间" width="170">
            <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
          </el-table-column>
        </el-table>

        <h4>影响清单</h4>
        <el-table :data="selected.items" size="small" max-height="260">
          <el-table-column prop="itemType" label="类型" width="100" />
          <el-table-column prop="label" label="对象 / 说明" min-width="260" />
          <el-table-column prop="count" label="数量" width="70" align="center" />
          <el-table-column label="受保护" width="80" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.protected" type="danger" size="small">只读</el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
        </el-table>

        <h4>索引占位（index_outbox）</h4>
        <el-table :data="selected.indexOutbox" size="small" empty-text="应用后生成索引占位" max-height="200">
          <el-table-column prop="action" label="动作" width="90" />
          <el-table-column prop="status" label="状态" width="110" />
          <el-table-column prop="clauseId" label="条款 ID" min-width="280" />
          <el-table-column prop="target" label="目标" width="120" />
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.diff-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  padding: 8px 12px;
}
.diff-panel {
  border: 1px solid #ebeef5;
  border-radius: 6px;
  overflow: hidden;
}
.diff-head {
  background: #f5f7fa;
  padding: 6px 10px;
  font-size: 12px;
  color: #606266;
}
.diff-body {
  padding: 10px;
  font-size: 12px;
  line-height: 1.7;
  white-space: pre-wrap;
  max-height: 220px;
  overflow: auto;
}
.diff-body :deep(.diff-del) {
  background: #fde2e2;
  color: #c45656;
  text-decoration: line-through;
}
.diff-body :deep(.diff-ins) {
  background: #e1f3d8;
  color: #2f7d31;
  text-decoration: none;
}
</style>
