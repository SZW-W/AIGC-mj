<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { generationApi } from '@/api'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => Number(route.params.id))

const loading = ref(false)
const jobs = ref<any[]>([])
const stats = ref<any>({})
const filterStatus = ref('')
const deleting = ref(false)
const loadError = ref('')
let timer: any = null
let ws: WebSocket | null = null

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [j, s] = await Promise.all([
      generationApi.jobs({ project_id: projectId.value, status: filterStatus.value || undefined, page_size: 200 }),
      generationApi.stats(projectId.value),
    ])
    jobs.value = j.data.items
    stats.value = s.data
  } catch (error: any) {
    loadError.value = errorMessage(error, '任务列表加载失败')
    ElMessage.error(loadError.value)
  } finally {
    loading.value = false
  }
}

function errorMessage(error: any, fallback: string) {
  return error?.response?.data?.message || error?.response?.data?.detail?.message || error?.message || fallback
}

function connectWs() {
  const token = localStorage.getItem('aigc_token') || ''
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  ws = new WebSocket(`${proto}://${location.host}/ws/projects/${projectId.value}?token=${token}`)
  ws.onmessage = (evt) => {
    try {
      const msg = JSON.parse(evt.data)
      if (String(msg.event).startsWith('job.')) {
        const item = jobs.value.find((j) => j.id === msg.data.job_id)
        if (item && msg.data.status) item.status = msg.data.status
        if (item && typeof msg.data.progress === 'number') item.progress = msg.data.progress
        scheduleReload()
      }
    } catch {
      // ignore
    }
  }
  ws.onclose = () => {
    // 静默降级到轮询
  }
}

let reloadTimer: any = null
function scheduleReload() {
  clearTimeout(reloadTimer)
  reloadTimer = setTimeout(load, 800)
}

async function retry(job: any) {
  try {
    await generationApi.retry(job.id)
    ElMessage.success('已重新入队')
    await load()
  } catch (error: any) { ElMessage.error(errorMessage(error, '重试失败')) }
}

async function cancel(job: any) {
  try {
    await generationApi.cancel(job.id)
    ElMessage.success('已取消')
    await load()
  } catch (error: any) { ElMessage.error(errorMessage(error, '取消失败')) }
}

async function review(job: any, status: string) {
  if (!job.clips?.length) return
  try {
    await generationApi.review(job.clips[0].id, { review_status: status, reject_reason: status === 'rejected' ? '人工驳回' : '' })
    ElMessage.success('已更新审核状态')
    await load()
  } catch (error: any) { ElMessage.error(errorMessage(error, '审核更新失败')) }
}

async function removeJob(job: any) {
  try {
    await ElMessageBox.confirm(`删除任务 #${job.id}？任务记录将从任务中心隐藏，已生成素材仍会保留。`, '删除任务', { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' })
    await generationApi.remove(job.id)
    ElMessage.success('任务已删除')
    await load()
  } catch (error: any) {
    if (error !== 'cancel' && error !== 'close') ElMessage.error(errorMessage(error, '删除失败'))
  }
}

async function removeAll() {
  if (!jobs.value.length) return
  try {
    await ElMessageBox.confirm('将删除当前项目中所有已结束的任务记录；排队中或运行中的任务会保留，已生成素材不会删除。此操作不可在任务中心撤销。', '一键删除任务', { type: 'warning', confirmButtonText: '删除已结束任务', cancelButtonText: '取消' })
    deleting.value = true
    const { data } = await generationApi.removeAll(projectId.value)
    ElMessage.success(`已删除 ${data.archived} 个任务，保留运行中任务 ${data.skipped_active} 个`)
    await load()
  } catch (error: any) {
    if (error !== 'cancel' && error !== 'close') ElMessage.error(errorMessage(error, '批量删除失败'))
  } finally {
    deleting.value = false
  }
}

function statusType(status: string) {
  return ({ QUEUED: 'info', RUNNING: 'primary', SUCCEEDED: 'success', FAILED: 'danger', RETRYING: 'warning', CANCELLED: 'info' } as any)[status] || 'info'
}

onMounted(async () => {
  await load()
  connectWs()
  timer = setInterval(() => {
    if (stats.value.RUNNING || stats.value.QUEUED || stats.value.RETRYING) load()
  }, 6000)
})

onBeforeUnmount(() => {
  clearInterval(timer)
  ws?.close()
})
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">任务中心</h2>
        <div class="page-sub">WebSocket 实时推送 · 失败自动重试 3 次 · 整体撤销可回滚整批</div>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-select v-model="filterStatus" placeholder="全部状态" clearable style="width: 160px" @change="load">
          <el-option v-for="s in ['QUEUED','RUNNING','SUCCEEDED','FAILED','RETRYING','CANCELLED']" :key="s" :label="s" :value="s" />
        </el-select>
        <el-button @click="router.push(`/projects/${projectId}/storyboard`)">去分镜批量生成</el-button>
        <el-button type="danger" plain :disabled="!jobs.length" :loading="deleting" @click="removeAll">一键删除</el-button>
        <el-button @click="load">刷新</el-button>
      </div>
    </div>

    <div class="stat-grid" style="margin-bottom: 16px">
      <div class="stat-card"><div class="label">任务总数</div><div class="value">{{ stats.total || 0 }}</div></div>
      <div class="stat-card"><div class="label">排队中</div><div class="value">{{ stats.QUEUED || 0 }}</div></div>
      <div class="stat-card"><div class="label">运行中</div><div class="value">{{ stats.RUNNING || 0 }}</div></div>
      <div class="stat-card"><div class="label">成功</div><div class="value" style="color: #67c23a">{{ stats.SUCCEEDED || 0 }}</div></div>
      <div class="stat-card"><div class="label">失败</div><div class="value" style="color: #f56c6c">{{ stats.FAILED || 0 }}</div></div>
    </div>

    <div class="panel">
      <el-table :data="jobs" border size="small">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div style="padding: 10px 16px">
              <div class="muted" style="margin-bottom: 6px">日志</div>
              <div class="chat-log">{{ (row.logs || []).map((l: any) => `[${l.time}] ${l.message}`).join('\n') || '暂无日志' }}</div>
              <div v-if="row.error_message" style="color: #f56c6c; margin-top: 8px">错误：{{ row.error_message }}</div>
              <div v-if="row.clips?.length" style="margin-top: 10px; display: flex; gap: 10px; align-items: center">
                <img :src="row.clips[0].media_url" style="height: 120px; border-radius: 8px" />
                <div>
                  <div>片段审核：{{ row.clips[0].review_status }}</div>
                  <el-button size="small" type="success" @click="review(row, 'accepted')">通过</el-button>
                  <el-button size="small" type="danger" @click="review(row, 'rejected')">驳回</el-button>
                </div>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column label="镜头" width="150">
          <template #default="{ row }">
            <span v-if="row.shot">#{{ row.shot.shot_no }} {{ row.shot.shot_size }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="进度" width="160">
          <template #default="{ row }">
            <el-progress :percentage="row.progress || 0" :status="row.status === 'FAILED' ? 'exception' : undefined" />
          </template>
        </el-table-column>
        <el-table-column prop="model_name" label="模型" width="160" />
        <el-table-column label="重试" width="70">
          <template #default="{ row }">{{ row.retry_count }}</template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="170" />
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button v-if="['FAILED','CANCELLED'].includes(row.status)" size="small" link type="primary" @click="retry(row)">重试</el-button>
            <el-button v-if="['QUEUED','RETRYING'].includes(row.status)" size="small" link @click="cancel(row)">取消</el-button>
            <el-button size="small" link @click="router.push(`/projects/${projectId}/editor`)">编辑</el-button>
            <el-button size="small" link type="danger" :disabled="['QUEUED','RUNNING','RETRYING'].includes(row.status)" @click="removeJob(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!jobs.length" class="empty">暂无任务。在分镜页选择镜头后点击「生成选中 / 全部」。</div>
    </div>
  </div>
</template>
