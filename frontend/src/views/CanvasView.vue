<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { VueFlow, Background, Controls, MiniMap, addEdge } from '@xyflow/vue'
import '@xyflow/vue/style.css'
import { canvasApi } from '@/api'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => Number(route.params.id))

const loading = ref(false)
const graph = ref<any>(null)
const nodes = ref<any[]>([])
const edges = ref<any[]>([])
const selectedNodeId = ref<string>('')
const runLog = ref<string[]>([])
const templates = ref<any[]>([])
const templateDialog = ref(false)
const selectedTemplateId = ref<number | null>(null)
const newNodeType = ref('input')

const NODE_ORDER = ['input', 'script', 'parse', 'asset', 'storyboard', 'generation', 'editor', 'export']
const NODE_LABELS: Record<string, string> = {
  input: '输入',
  script: '剧本',
  parse: '解析',
  asset: '资产',
  storyboard: '分镜',
  generation: '生成',
  editor: '编辑',
  export: '导出',
}

const selectedNode = computed(() => nodes.value.find((n) => n.id === selectedNodeId.value))

function toFlowNodes(raw: any[]) {
  return raw.map((n) => ({
    id: n.id,
    position: n.position || { x: 0, y: 0 },
    data: { label: `${n.label || NODE_LABELS[n.type] || n.type} · ${n.status || 'idle'}` },
    class: `node-pill ${n.status || 'idle'}`,
    raw: n,
  }))
}

function toFlowEdges(raw: any[]) {
  return raw.map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    animated: false,
    style: { stroke: '#9db8dd', strokeWidth: 2 },
  }))
}

async function load() {
  loading.value = true
  try {
    const { data } = await canvasApi.get(projectId.value)
    graph.value = data
    nodes.value = toFlowNodes(data.nodes || [])
    edges.value = toFlowEdges(data.edges || [])
    if (!selectedNodeId.value && nodes.value.length) selectedNodeId.value = nodes.value[0]!.id
  } finally {
    loading.value = false
  }
}

async function loadTemplates() {
  const { data } = await canvasApi.templates()
  templates.value = data || []
}

onMounted(() => { void load(); void loadTemplates() })

function onConnect(connection: any) {
  const source = connection.source
  const target = connection.target
  const sourceNode = nodes.value.find((node) => node.id === source)
  const targetNode = nodes.value.find((node) => node.id === target)
  const idx = (type: string) => NODE_ORDER.indexOf(type)
  if (!sourceNode || !targetNode) {
    ElMessage.warning('仅支持内置 8 类节点的合法连线')
    return
  }
  if (idx(targetNode.raw?.type) < idx(sourceNode.raw?.type)) {
    ElMessage.error('连线必须按 输入→剧本→解析→资产→分镜→生成→编辑→导出 方向')
    return
  }
  edges.value = addEdge({ ...connection, id: `e-${source}-${target}-${Date.now()}` }, edges.value)
}

function addNode() {
  const id = `n-${newNodeType.value}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`
  const count = nodes.value.filter((node) => node.raw?.type === newNodeType.value).length
  const raw = {
    id,
    type: newNodeType.value,
    label: NODE_LABELS[newNodeType.value],
    position: { x: 100 + (count % 4) * 220, y: 100 + Math.floor(count / 4) * 140 },
    status: 'idle',
    config: {},
  }
  nodes.value.push({ id, position: raw.position, data: { label: `${raw.label} · idle` }, class: 'node-pill idle', raw })
  selectedNodeId.value = id
}

function deleteSelectedNode() {
  if (!selectedNodeId.value) return
  const removedId = selectedNodeId.value
  nodes.value = nodes.value.filter((node) => node.id !== removedId)
  edges.value = edges.value.filter((edge) => edge.source !== removedId && edge.target !== removedId)
  selectedNodeId.value = nodes.value[0]?.id || ''
}

async function applySelectedTemplate() {
  if (!selectedTemplateId.value) return
  const { data } = await canvasApi.applyTemplate(selectedTemplateId.value, projectId.value)
  graph.value = data
  nodes.value = toFlowNodes(data.nodes || [])
  edges.value = toFlowEdges(data.edges || [])
  selectedNodeId.value = nodes.value[0]?.id || ''
  templateDialog.value = false
  ElMessage.success('模板已应用到项目画布')
}

function onNodeClick(event: any) {
  selectedNodeId.value = event?.node?.id || ''
}

function payloadNodes() {
  return nodes.value.map((n) => ({
    id: n.id,
    type: n.raw?.type || n.id.replace('n-', ''),
    label: n.raw?.label || NODE_LABELS[n.raw?.type] || n.id,
    position: n.position,
    status: n.raw?.status || 'idle',
    config: n.raw?.config || {},
  }))
}

function payloadEdges() {
  return edges.value.map((e) => ({ id: e.id, source: e.source, target: e.target }))
}

async function save(silent = false) {
  if (!graph.value) return
  const { data } = await canvasApi.update(graph.value.id, { nodes: payloadNodes(), edges: payloadEdges() })
  graph.value = { ...graph.value, ...data }
  if (!silent) ElMessage.success('画布已保存')
}

async function runAll() {
  await save(true)
  const { data } = await canvasApi.run(graph.value.id, {})
  applyRun(data)
  runLog.value.unshift(`[${new Date().toLocaleTimeString()}] 运行全部节点 · run ${data.run_id}`)
  ElMessage.success('全部节点已执行')
}

async function runSelected(withDownstream = true) {
  if (!selectedNodeId.value) {
    ElMessage.warning('请先选择节点')
    return
  }
  await save(true)
  const { data } = await canvasApi.run(graph.value.id, {
    node_ids: [selectedNodeId.value],
    with_downstream: withDownstream,
  })
  applyRun(data)
  runLog.value.unshift(
    `[${new Date().toLocaleTimeString()}] 运行 ${selectedNodeId.value}${withDownstream ? ' 及下游' : ''} · ${data.ran.join(', ')}`,
  )
  ElMessage.success('已执行')
}

function applyRun(data: any) {
  nodes.value = toFlowNodes(data.nodes || [])
}

async function saveTemplate() {
  await save(true)
  await canvasApi.saveTemplate(graph.value.id)
  ElMessage.success('已保存为模板')
}

function resetStatus() {
  nodes.value = nodes.value.map((n) => ({
    ...n,
    raw: { ...(n.raw || {}), status: 'idle' },
    data: { label: `${n.raw?.label || NODE_LABELS[n.raw?.type] || ''} · idle` },
    class: 'node-pill idle',
  }))
  ElMessage.info('已重置节点状态（未保存）')
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">智能画布</h2>
        <div class="page-sub">拖拽编排 8 类节点，支持局部重跑与保存为模板，与流水线共享项目状态</div>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-button @click="router.push(`/projects/${projectId}/pipeline`)">返回流水线</el-button>
        <el-select v-model="newNodeType" style="width: 120px" aria-label="新节点类型">
          <el-option v-for="type in NODE_ORDER" :key="type" :label="NODE_LABELS[type]" :value="type" />
        </el-select>
        <el-button @click="addNode">添加节点</el-button>
        <el-button :disabled="!selectedNodeId" @click="deleteSelectedNode">删除选中</el-button>
        <el-button @click="templateDialog = true">复用模板</el-button>
        <el-button @click="saveTemplate">存为模板</el-button>
        <el-button @click="save()">保存画布</el-button>
        <el-button type="primary" @click="runAll">运行全部</el-button>
      </div>
    </div>
    <el-dialog v-model="templateDialog" title="复用画布模板" width="440px">
      <el-select v-model="selectedTemplateId" placeholder="选择模板" style="width: 100%">
        <el-option v-for="item in templates" :key="item.id" :label="item.name" :value="item.id" />
      </el-select>
      <template #footer>
        <el-button @click="templateDialog = false">取消</el-button>
        <el-button type="primary" :disabled="!selectedTemplateId" @click="applySelectedTemplate">应用模板</el-button>
      </template>
    </el-dialog>

    <div class="canvas-layout">
      <div class="panel node-palette">
        <h4 style="margin-top: 0">节点库</h4>
        <div
          v-for="t in NODE_ORDER"
          :key="t"
          class="palette-item"
          :class="{ active: selectedNodeId === `n-${t}` }"
          @click="selectedNodeId = `n-${t}`"
        >
          <span>{{ NODE_LABELS[t] }}</span>
          <el-tag size="small" :type="nodes.find(n => n.id === `n-${t}`)?.class?.includes('success') ? 'success' : 'info'">
            {{ (nodes.find(n => n.id === `n-${t}`)?.data?.label || '').split('·')[1]?.trim() || 'idle' }}
          </el-tag>
        </div>
        <el-divider />
        <div class="muted" style="font-size: 12px; line-height: 1.6">
          拖拽节点调整布局，从节点右侧圆点拖到下游节点建立连线。非法连线会被拒绝。
        </div>
        <el-button size="small" style="margin-top: 8px" @click="resetStatus">重置状态</el-button>
      </div>

      <div class="canvas-wrap">
        <VueFlow
          v-model:nodes="nodes"
          v-model:edges="edges"
          fit-view
          :min-zoom="0.4"
          :max-zoom="1.6"
          @connect="onConnect"
          @node-click="onNodeClick"
        >
          <Background :gap="18" />
          <Controls />
          <MiniMap />
        </VueFlow>
      </div>

      <div class="panel node-detail">
        <h4 style="margin-top: 0">节点详情</h4>
        <template v-if="selectedNode">
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="节点">{{ selectedNode.raw?.label || NODE_LABELS[selectedNode.raw?.type] }}</el-descriptions-item>
            <el-descriptions-item label="类型">{{ selectedNode.raw?.type }}</el-descriptions-item>
            <el-descriptions-item label="状态">{{ selectedNode.raw?.status || 'idle' }}</el-descriptions-item>
            <el-descriptions-item label="坐标">
              {{ Math.round(selectedNode.position?.x || 0) }}, {{ Math.round(selectedNode.position?.y || 0) }}
            </el-descriptions-item>
          </el-descriptions>
          <el-button type="primary" style="margin-top: 12px; width: 100%" @click="runSelected(true)">
            运行此节点及下游
          </el-button>
          <el-button style="margin-top: 8px; width: 100%" @click="runSelected(false)">仅运行此节点</el-button>
        </template>
        <div v-else class="muted">点击节点查看详情</div>

        <el-divider />
        <h4>运行日志</h4>
        <div class="chat-log" style="max-height: 200px">
          {{ runLog.length ? runLog.join('\n') : '暂无运行记录' }}
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.canvas-layout {
  display: grid;
  grid-template-columns: 180px 1fr 240px;
  gap: 14px;
  align-items: start;
}
.node-palette {
  padding: 14px;
}
.palette-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  margin-bottom: 4px;
  border: 1px solid transparent;
  color: var(--text-2, #9fb6d8);
  font-size: 13px;
  transition: background .15s, border-color .15s, color .15s;
}
.palette-item:hover {
  background: rgba(61, 214, 198, 0.10);
  color: var(--text, #e8f4ff);
}
.palette-item.active {
  background: linear-gradient(135deg, rgba(61, 214, 198, 0.22), rgba(183, 110, 240, 0.14));
  border-color: var(--panel-border-bright, rgba(61, 214, 198, 0.38));
  color: var(--brand, #3dd6c6);
  font-weight: 600;
  box-shadow: 0 0 14px rgba(61, 214, 198, 0.15), inset 0 1px 0 rgba(255, 255, 255, 0.06);
}
.node-palette h4 {
  color: var(--text, #e8f4ff);
}
.node-detail {
  padding: 14px;
}
.canvas-wrap :deep(.vue-flow) {
  background: transparent;
}
@media (max-width: 1280px) {
  .canvas-layout {
    grid-template-columns: 150px 1fr 210px;
  }
}
</style>
