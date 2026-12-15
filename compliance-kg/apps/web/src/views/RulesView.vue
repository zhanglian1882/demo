<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  api,
  type RuleDefinition,
  type RuleSummary,
  type RuleValidationResult,
  type RuleVersion,
} from '../api'
import { appState } from '../state'

const rules = ref<RuleSummary[]>([])
const loading = ref(false)
const editorVisible = ref(false)
const editorText = ref('')
const validating = ref(false)
const saving = ref(false)
const validation = ref<RuleValidationResult | null>(null)
const editingRuleId = ref<string | null>(null)

const detailVisible = ref(false)
const detail = ref<RuleDefinition | null>(null)
const detailLoading = ref(false)
const selectedVersion = ref<RuleVersion | null>(null)

const tenantId = computed(() => appState.tenantId)

const SAMPLE_RULE = {
  ruleId: 'AUDIT-BID-BOND-008',
  version: '1.0.0',
  name: '投标保证金超限（示例）',
  domainPack: 'audit',
  applicableCondition: {
    objectType: 'Bid',
    projectTypes: ['工程'],
    stages: ['投标'],
    predicates: [{ field: 'bid.bondAmount', op: 'exists' }],
  },
  judgementLogic: {
    operator: 'numeric_compare',
    parameters: {
      left: 'bid.bondAmount',
      right: 'bid.controlPrice',
      multiplier: 0.02,
      comparison: 'lte',
      tolerance: 0,
      onMissing: 'finding',
    },
  },
  conclusion: {
    findingType: '投标保证金超限',
    riskLevel: 'medium',
    descriptionTemplate: '投标保证金 {bid.bondAmount} 元超过 2% 上限',
  },
  legalBasis: { clauseRefs: ['招标投标法实施条例#第二十六条'] },
  priority: 70,
  effectiveFrom: '2026-01-01T00:00:00+08:00',
  effectiveTo: null,
  status: 'draft',
}

async function loadRules() {
  if (!tenantId.value) return
  loading.value = true
  try {
    rules.value = await api.listRules(tenantId.value)
  } catch (error) {
    ElMessage.error(`加载规则失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

function openEditor(ruleId?: string) {
  editingRuleId.value = ruleId ?? null
  editorText.value = ''
  validation.value = null
  editorVisible.value = true
}

function fillSample() {
  const sample = JSON.parse(JSON.stringify(SAMPLE_RULE)) as Record<string, unknown>
  if (editingRuleId.value) sample.ruleId = editingRuleId.value
  editorText.value = JSON.stringify(sample, null, 2)
}

function selectVersion(row: RuleVersion | null) {
  selectedVersion.value = row
}

function parseEditor(): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(editorText.value)
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
      throw new Error('规则必须是 JSON 对象')
    }
    return parsed as Record<string, unknown>
  } catch (error) {
    ElMessage.error(`JSON 解析失败：${(error as Error).message}`)
    return null
  }
}

async function validateEditor() {
  const rule = parseEditor()
  if (!rule) return
  const ruleId = String(rule.ruleId ?? editingRuleId.value ?? '')
  if (!ruleId) {
    ElMessage.warning('规则缺少 ruleId')
    return
  }
  validating.value = true
  try {
    validation.value = await api.validateRule(tenantId.value, ruleId, { rule })
    if (validation.value.valid) {
      ElMessage.success('校验通过')
    } else {
      ElMessage.error('校验未通过，请查看错误列表')
    }
  } catch (error) {
    ElMessage.error(`校验失败：${(error as Error).message}`)
  } finally {
    validating.value = false
  }
}

async function saveRule() {
  const rule = parseEditor()
  if (!rule) return
  saving.value = true
  try {
    const result = await api.createRuleVersion(tenantId.value, rule)
    ElMessage.success(`已创建 ${result.ruleId}@${result.latestVersion}`)
    editorVisible.value = false
    await loadRules()
    await openDetail(result.ruleId)
  } catch (error) {
    ElMessage.error(`创建失败：${(error as Error).message}`)
  } finally {
    saving.value = false
  }
}

async function openDetail(ruleId: string) {
  detailLoading.value = true
  detailVisible.value = true
  selectedVersion.value = null
  try {
    detail.value = await api.getRule(tenantId.value, ruleId)
    selectedVersion.value = detail.value.versions[detail.value.versions.length - 1] ?? null
  } catch (error) {
    ElMessage.error(`加载规则详情失败：${(error as Error).message}`)
  } finally {
    detailLoading.value = false
  }
}

async function changeStatus(version: RuleVersion, status: 'active' | 'disabled') {
  try {
    await ElMessageBox.confirm(
      `确认将 ${version.ruleId}@${version.version} 状态改为 ${status}？规则内容不可修改，只会切换启用状态。`,
      '切换规则状态',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    const updated = await api.updateRuleStatus(tenantId.value, version.ruleId, version.version, status)
    detail.value = updated
    selectedVersion.value = updated.versions.find((item) => item.id === version.id) ?? null
    ElMessage.success('状态已更新')
    await loadRules()
  } catch (error) {
    ElMessage.error(`更新状态失败：${(error as Error).message}`)
  }
}

function statusTag(status: string) {
  if (status === 'active') return 'success'
  if (status === 'disabled') return 'danger'
  return 'info'
}

function formatTime(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

watch(tenantId, loadRules)
onMounted(loadRules)
</script>

<template>
  <div>
    <h2 class="page-title">规则管理</h2>
    <p class="page-subtitle">
      规则 DSL（JSON）→ Schema / 算子 / 字段白名单 / 静态检查 → 样例试跑 → 冲突预检 → 创建版本。
      规则内容不可修改，变更必须新建版本；已生成疑点冻结原规则版本。
    </p>

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <el-button type="primary" @click="openEditor()">新建规则版本</el-button>
        <el-button :loading="loading" @click="loadRules">刷新</el-button>
        <div class="spacer" />
        <el-tag effect="plain">共 {{ rules.length }} 条规则</el-tag>
      </div>

      <el-table :data="rules" v-loading="loading" size="small" empty-text="暂无规则，请先新建版本">
        <el-table-column prop="ruleId" label="规则 ID" min-width="190" />
        <el-table-column prop="name" label="名称" min-width="160" />
        <el-table-column prop="findingType" label="疑点类型" min-width="150" />
        <el-table-column prop="priority" label="优先级" width="80" align="center" />
        <el-table-column prop="latestVersion" label="最新版本" width="100" align="center" />
        <el-table-column label="版本数" width="80" align="center">
          <template #default="{ row }">{{ row.versionCount }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status)" size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="domainPack" label="领域包" width="90" />
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row.ruleId)">详情</el-button>
            <el-button link type="primary" @click="openEditor(row.ruleId)">新建版本</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="editorVisible" title="新建规则版本（JSON DSL）" width="860px" top="4vh">
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="后端同时支持 YAML 与 JSON；本页编辑器只做 JSON 解析，YAML 可通过 API / CLI 提交。"
      />
      <div class="toolbar" style="margin: 10px 0">
        <el-button size="small" @click="fillSample">填充示例</el-button>
        <el-button size="small" :loading="validating" @click="validateEditor">校验 + 样例试跑</el-button>
        <el-tag v-if="validation" :type="validation.valid ? 'success' : 'danger'" size="small">
          {{ validation.valid ? '校验通过' : '校验未通过' }}
        </el-tag>
        <div class="spacer" />
        <span style="font-size: 12px; color: #7a8699">
          ruleId 已存在时请修改 version，服务端拒绝覆盖历史版本
        </span>
      </div>
      <el-input
        v-model="editorText"
        type="textarea"
        :rows="18"
        spellcheck="false"
        placeholder="粘贴规则 JSON，或点击「填充示例」"
      />

      <div v-if="validation" class="validation-panel">
        <el-row :gutter="12">
          <el-col :span="12">
            <h4>Errors（{{ validation.errors.length }}）</h4>
            <el-empty v-if="validation.errors.length === 0" description="无" :image-size="40" />
            <el-alert
              v-for="item in validation.errors"
              :key="item.code + item.path"
              type="error"
              :closable="false"
              :title="`${item.code} · ${item.path || 'root'}`"
              :description="item.message"
              style="margin-bottom: 6px"
            />
          </el-col>
          <el-col :span="12">
            <h4>Warnings / 冲突（{{ validation.warnings.length }} / {{ validation.conflicts.length }}）</h4>
            <el-empty
              v-if="validation.warnings.length === 0 && validation.conflicts.length === 0"
              description="无"
              :image-size="40"
            />
            <el-alert
              v-for="item in validation.warnings"
              :key="item.code + item.path"
              type="warning"
              :closable="false"
              :title="`${item.code} · ${item.path || 'root'}`"
              :description="item.message"
              style="margin-bottom: 6px"
            />
            <el-alert
              v-for="item in validation.conflicts"
              :key="item.existingRuleId"
              type="warning"
              :closable="false"
              :title="`与 ${item.existingRuleId}@${item.existingVersion} 条件重叠`"
              :description="`${item.message}（对方优先级 ${item.existingPriority}，当前 ${item.candidatePriority}）`"
              style="margin-bottom: 6px"
            />
          </el-col>
        </el-row>

        <h4>
          样例试跑：
          <span v-if="validation.dryRun.skipped" style="color: #909399">
            {{ validation.dryRun.reason }}
          </span>
          <span v-else>
            对象 {{ validation.dryRun.objectCount ?? 0 }} · 适用 {{ validation.dryRun.applicableCount ?? 0 }} ·
            命中 {{ validation.dryRun.hitCount ?? 0 }}
            <small style="color: #7a8699">（{{ validation.dryRun.source }}）</small>
          </span>
        </h4>
        <el-table
          v-if="validation.dryRun.results && validation.dryRun.results.length"
          :data="validation.dryRun.results"
          size="small"
          max-height="220"
        >
          <el-table-column prop="objectType" label="对象类型" width="100" />
          <el-table-column prop="objectKey" label="对象" width="150" />
          <el-table-column label="命中" width="80" align="center">
            <template #default="{ row }">
              <el-tag :type="row.hit ? 'danger' : 'success'" size="small">
                {{ row.hit ? '命中' : '通过' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="reason" label="原因" width="170" />
          <el-table-column label="判断步骤">
            <template #default="{ row }">
              <div v-for="step in row.steps || []" :key="step.index" class="step-line">
                <el-tag size="small" effect="plain">{{ step.action }}</el-tag>
                <span>{{ step.result }}</span>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <template #footer>
        <el-button @click="editorVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveRule">创建版本</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailVisible" title="规则详情与版本" size="60%">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <h3 style="margin-top: 0">{{ detail.name }}（{{ detail.ruleId }}）</h3>
          <p style="color: #7a8699; margin-top: 0">
            状态 {{ detail.status }} · 最新版本 {{ detail.latestVersion }} · 领域包 {{ detail.domainPack }}
          </p>
          <el-table :data="detail.versions" size="small" highlight-current-row @current-change="selectVersion">
            <el-table-column prop="version" label="版本" width="90" />
            <el-table-column prop="priority" label="优先级" width="80" align="center" />
            <el-table-column label="疑点类型" min-width="150">
              <template #default="{ row }">{{ row.conclusion?.findingType }}</template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <el-tag :type="statusTag(row.status)" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="生效窗口" min-width="210">
              <template #default="{ row }">
                {{ formatTime(row.effectiveFrom) }} ~
                {{ row.effectiveTo ? formatTime(row.effectiveTo) : '长期' }}
              </template>
            </el-table-column>
            <el-table-column label="操作" width="160">
              <template #default="{ row }">
                <el-button link type="success" :disabled="row.status === 'active'" @click="changeStatus(row, 'active')">
                  启用
                </el-button>
                <el-button link type="danger" :disabled="row.status === 'disabled'" @click="changeStatus(row, 'disabled')">
                  禁用
                </el-button>
              </template>
            </el-table-column>
          </el-table>

          <template v-if="selectedVersion">
            <h4>版本内容（不可变）</h4>
            <p style="font-size: 12px; color: #7a8699">
              checksum {{ selectedVersion.checksum }}；已生成疑点仍引用该版本，不会被后续版本覆盖。
            </p>
            <pre class="json-block">{{ JSON.stringify(selectedVersion, null, 2) }}</pre>
          </template>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.validation-panel {
  margin-top: 12px;
  border-top: 1px solid #ebeef5;
  padding-top: 10px;
}
.validation-panel h4 {
  margin: 8px 0;
}
.step-line {
  display: flex;
  gap: 6px;
  align-items: center;
  font-size: 12px;
  margin-bottom: 2px;
}
.json-block {
  background: #0f172a;
  color: #e2e8f0;
  padding: 12px;
  border-radius: 8px;
  font-size: 12px;
  max-height: 420px;
  overflow: auto;
}
</style>
