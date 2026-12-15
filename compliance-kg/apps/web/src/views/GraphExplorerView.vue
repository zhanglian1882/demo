<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api, type DocumentItem, type Project, type Subgraph, type SubgraphNode } from '../api'
import { appState } from '../state'

const route = useRoute()
const projects = ref<Project[]>([])
const documents = ref<DocumentItem[]>([])
const projectId = ref('')
const documentId = ref((route.query.documentId as string) ?? '')
// 默认 4：Document → 章 → 节 → 条 → 项 → 实体，够展示完整条款树与实体
const depth = ref(4)
const graph = ref<Subgraph | null>(null)
const loading = ref(false)
const selected = ref<SubgraphNode | null>(null)

const tenantId = computed(() => appState.tenantId)
const parsedDocuments = computed(() =>
  documents.value.filter((doc) => doc.currentVersion?.parseStatus === 'SUCCEEDED'),
)
const backend = computed(() => graph.value?.backend ?? '—')
const isStub = computed(() => backend.value === 'memory')

const LABEL_ORDER = ['Document', 'Clause', 'Entity']
const LABEL_COLORS: Record<string, string> = {
  Document: '#2f6fed',
  Clause: '#14a07a',
  Entity: '#e08b1f',
}
const REL_COLORS: Record<string, string> = {
  CONTAINS: '#9ab0d8',
  MENTIONS: '#c9d7c2',
  SUPERSEDES: '#e2725b',
}

interface Positioned {
  node: SubgraphNode
  x: number
  y: number
}

const layout = computed(() => {
  const nodes = graph.value?.nodes ?? []
  const columns = new Map<string, SubgraphNode[]>()
  for (const node of nodes) {
    const bucket = columns.get(node.label) ?? []
    bucket.push(node)
    columns.set(node.label, bucket)
  }
  const ordered = [...columns.keys()].sort(
    (a, b) => (LABEL_ORDER.indexOf(a) + 99) % 99 - ((LABEL_ORDER.indexOf(b) + 99) % 99),
  )
  const maxCount = Math.max(1, ...[...columns.values()].map((items) => items.length))
  const spacing = Math.max(20, Math.min(38, Math.round(620 / maxCount)))
  const height = Math.max(320, maxCount * spacing + 80)
  const width = 960
  const positions = new Map<string, Positioned>()

  ordered.forEach((label, columnIndex) => {
    const items = columns.get(label) ?? []
    const x = 130 + columnIndex * Math.min(340, (width - 260) / Math.max(1, ordered.length - 1 || 1))
    const totalHeight = items.length * spacing
    const startY = Math.max(40, (height - totalHeight) / 2 + spacing / 2)
    items.forEach((node, index) => {
      positions.set(`${node.label}:${node.key}`, { node, x, y: startY + index * spacing })
    })
  })
  return { positions, width, height }
})

const edges = computed(() => {
  const list: Array<{ key: string; type: string; x1: number; y1: number; x2: number; y2: number; color: string }> = []
  for (const edge of graph.value?.edges ?? []) {
    const source = layout.value.positions.get(`${edge.sourceLabel}:${edge.sourceKey}`)
    const target = layout.value.positions.get(`${edge.targetLabel}:${edge.targetKey}`)
    if (!source || !target) continue
    list.push({
      key: `${edge.type}:${edge.sourceKey}:${edge.targetKey}`,
      type: edge.type,
      x1: source.x,
      y1: source.y,
      x2: target.x,
      y2: target.y,
      color: REL_COLORS[edge.type] ?? '#c7cede',
    })
  }
  return list
})

const nodeList = computed(() => [...layout.value.positions.values()])

const counts = computed(() => {
  const result: Record<string, number> = {}
  for (const node of graph.value?.nodes ?? []) {
    result[node.label] = (result[node.label] ?? 0) + 1
  }
  return result
})

const relCounts = computed(() => {
  const result: Record<string, number> = {}
  for (const edge of graph.value?.edges ?? []) {
    result[edge.type] = (result[edge.type] ?? 0) + 1
  }
  return result
})

async function loadProjects() {
  if (!tenantId.value) return
  projects.value = await api.listProjects(tenantId.value)
  if (!projectId.value && projects.value.length > 0) projectId.value = projects.value[0].id
}

async function loadDocuments() {
  if (!tenantId.value || !projectId.value) return
  documents.value = await api.listDocuments(tenantId.value, projectId.value)
  if (!documentId.value) {
    const first = parsedDocuments.value[0]
    if (first) documentId.value = first.id
  }
}

async function loadGraph() {
  if (!tenantId.value || !documentId.value) {
    ElMessage.warning('请选择已解析成功的文档')
    return
  }
  loading.value = true
  selected.value = null
  try {
    graph.value = await api.documentSubgraph(tenantId.value, documentId.value, depth.value)
    if (graph.value.nodes.length === 0) {
      ElMessage.warning('该文档在图中没有投影（可能解析未成功或换了图库后端）')
    }
  } catch (error) {
    graph.value = null
    ElMessage.error(`加载子图失败：${(error as Error).message}`)
  } finally {
    loading.value = false
  }
}

function shortLabel(node: SubgraphNode): string {
  const props = node.properties ?? {}
  const text =
    node.label === 'Document'
      ? String(props.title ?? node.key)
      : node.label === 'Clause'
        ? String(props.clause_no ?? node.key)
        : String(props.value ?? node.key)
  return text.length > 20 ? `${text.slice(0, 20)}…` : text
}

function selectNode(node: SubgraphNode) {
  selected.value = selected.value?.key === node.key ? null : node
}

watch(projectId, async () => {
  documentId.value = ''
  graph.value = null
  await loadDocuments()
})

onMounted(async () => {
  try {
    await loadProjects()
    await loadDocuments()
    if (documentId.value) await loadGraph()
  } catch (error) {
    ElMessage.error(`初始化失败：${(error as Error).message}`)
  }
})
</script>

<template>
  <div>
    <h2 class="page-title">图谱视图</h2>
    <p class="page-subtitle">
      从 Neo4j（或内存桩）读取当前文档的子图：Document -CONTAINS→ Clause -MENTIONS→ Entity，
      新版本通过 SUPERSEDES 指向旧版本。图谱是派生视图，可由正本重建。
    </p>

    <el-alert
      v-if="isStub"
      type="warning"
      show-icon
      :closable="false"
      title="当前图库后端是内存桩（memory），不是 Neo4j"
      description="本环境无 Docker / Java，无法启动 Neo4j 5。页面展示的节点来自进程内内存实现，仅用于验证接口与渲染链路。"
      style="margin-bottom: 16px"
    />

    <el-card class="section-card" shadow="never">
      <div class="toolbar">
        <el-select v-model="projectId" placeholder="选择项目" style="width: 220px">
          <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
        </el-select>
        <el-select v-model="documentId" placeholder="选择已解析文档" style="width: 280px">
          <el-option v-for="doc in parsedDocuments" :key="doc.id" :label="doc.title" :value="doc.id" />
        </el-select>
        <el-select v-model="depth" style="width: 120px">
          <el-option label="深度 2" :value="2" />
          <el-option label="深度 3" :value="3" />
          <el-option label="深度 4" :value="4" />
        </el-select>
        <el-text type="info" size="small">深度按图层次计算：Document → 章 → 节 → 条 → 项 → 实体</el-text>
        <el-button type="primary" :loading="loading" @click="loadGraph">加载子图</el-button>
        <div class="spacer" />
        <el-tag size="small" effect="plain">后端 {{ backend }}</el-tag>
        <el-tag v-if="graph" size="small" type="info" effect="plain">
          {{ graph.nodes.length }} 节点 / {{ graph.edges.length }} 关系
        </el-tag>
      </div>

      <el-alert
        v-if="graph?.truncated"
        type="warning"
        :closable="false"
        show-icon
        title="子图已达到节点上限，展示结果被截断"
        style="margin-bottom: 12px"
      />

      <div v-loading="loading" class="graph-canvas">
        <svg
          v-if="graph && nodeList.length"
          :viewBox="`0 0 ${layout.width} ${layout.height}`"
          :height="Math.min(640, layout.height)"
          width="100%"
          role="img"
          aria-label="文档子图"
        >
          <defs>
            <marker
              id="arrow"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#b6c2d6" />
            </marker>
          </defs>
          <g>
            <line
              v-for="edge in edges"
              :key="edge.key"
              :x1="edge.x1"
              :y1="edge.y1"
              :x2="edge.x2"
              :y2="edge.y2"
              :stroke="edge.color"
              stroke-width="1.2"
              marker-end="url(#arrow)"
              opacity="0.85"
            />
          </g>
          <g v-for="item in nodeList" :key="`${item.node.label}:${item.node.key}`">
            <circle
              :cx="item.x"
              :cy="item.y"
              r="7"
              :fill="LABEL_COLORS[item.node.label] ?? '#888'"
              :stroke="selected?.key === item.node.key ? '#1f2d3d' : '#ffffff'"
              :stroke-width="selected?.key === item.node.key ? 2.5 : 1.5"
              style="cursor: pointer"
              @click="selectNode(item.node)"
            >
              <title>{{ `${item.node.label}: ${shortLabel(item.node)}` }}</title>
            </circle>
            <text
              :x="item.x + 12"
              :y="item.y + 4"
              font-size="11"
              fill="#4a5568"
              style="cursor: pointer"
              @click="selectNode(item.node)"
            >
              {{ shortLabel(item.node) }}
            </text>
          </g>
        </svg>
        <el-empty v-else description="选择文档后加载子图" />
      </div>

      <div class="legend">
        <span v-for="(count, label) in counts" :key="label" class="legend-item">
          <i :style="{ background: LABEL_COLORS[label] ?? '#888' }" />{{ label }} × {{ count }}
        </span>
        <span v-for="(count, rel) in relCounts" :key="rel" class="legend-item">
          <i class="line" :style="{ background: REL_COLORS[rel] ?? '#c7cede' }" />{{ rel }} × {{ count }}
        </span>
      </div>
    </el-card>

    <el-card v-if="selected" shadow="never">
      <div class="toolbar">
        <strong>{{ selected.label }}</strong>
        <el-text type="info" size="small" class="mono">{{ selected.key }}</el-text>
        <div class="spacer" />
        <el-button size="small" @click="selected = null">收起</el-button>
      </div>
      <pre class="mono property-json">{{ JSON.stringify(selected.properties, null, 2) }}</pre>
    </el-card>
  </div>
</template>

<style scoped>
.graph-canvas {
  min-height: 220px;
  border: 1px solid #eef1f7;
  border-radius: 8px;
  background: #fbfcfe;
  padding: 8px;
}

.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 10px;
  font-size: 12px;
  color: #7a8699;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.legend-item i {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 50%;
}

.legend-item i.line {
  width: 16px;
  height: 2px;
  border-radius: 1px;
}

.property-json {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  background: #fbfcfe;
  border: 1px solid #eef1f7;
  border-radius: 8px;
  padding: 12px;
  max-height: 260px;
  overflow: auto;
}
</style>
