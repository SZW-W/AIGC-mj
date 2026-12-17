<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { exportApi, generationApi, timelineApi } from '@/api'

const route = useRoute()
const projectId = computed(() => Number(route.params.id))

const loading = ref(false)
const packages = ref<any[]>([])
const resolution = ref('1080p')
const fps = ref(30)
const bitrateKbps = ref(6000)
const writeAiMark = ref(true)
const hideAiMark = ref(false)
const smoothTransitions = ref(true)
const frameInterpolation = ref(true)
const targetVersion = ref('5.x')
const creating = ref(false)
const stats = ref<any>({})
let timer: any = null

async function load() {
  loading.value = true
  try {
    const [p, s] = await Promise.all([
      exportApi.list(projectId.value),
      generationApi.stats(projectId.value),
    ])
    packages.value = p.data
    stats.value = s.data
  } finally {
    loading.value = false
  }
}

function startPolling() {
  timer = setInterval(async () => {
    if (packages.value.some((p) => ['QUEUED', 'RUNNING'].includes(p.status))) {
      const { data } = await exportApi.list(projectId.value)
      packages.value = data
    }
  }, 2500)
}

onMounted(async () => {
  await load()
  startPolling()
})
onBeforeUnmount(() => clearInterval(timer))

async function exportMp4() {
  creating.value = true
  try {
    await exportApi.mp4({
      project_id: projectId.value,
      resolution: resolution.value,
      fps: fps.value,
      bitrate_kbps: bitrateKbps.value,
      write_ai_mark: writeAiMark.value,
      hide_ai_mark: writeAiMark.value && hideAiMark.value,
      smooth_transitions: smoothTransitions.value,
      frame_interpolation: frameInterpolation.value,
    })
    ElMessage.success('MP4 导出任务已创建')
    await load()
  } finally {
    creating.value = false
  }
}

async function exportJianying() {
  creating.value = true
  try {
    await exportApi.jianying({ project_id: projectId.value, target_version: targetVersion.value })
    ElMessage.success('剪映草稿导出任务已创建')
    await load()
  } finally {
    creating.value = false
  }
}

async function ensureTimeline() {
  await timelineApi.get(projectId.value)
  ElMessage.success('时间轴已装配')
}

function sizeText(size: number) {
  if (!size) return '-'
  return `${(size / 1024 / 1024).toFixed(2)} MB`
}

function statusType(s: string) {
  return ({ QUEUED: 'info', RUNNING: 'primary', SUCCEEDED: 'success', FAILED: 'danger' } as any)[s] || 'info'
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">导出中心</h2>
        <div class="page-sub">MP4（H.264 / AAC / 内置字幕轨）· 剪映专业版 5.x 草稿包</div>
      </div>
      <el-button @click="ensureTimeline">检查时间轴</el-button>
    </div>

    <div class="stat-grid" style="margin-bottom: 16px">
      <div class="stat-card"><div class="label">成功片段</div><div class="value">{{ stats.SUCCEEDED || 0 }}</div></div>
      <div class="stat-card"><div class="label">失败任务</div><div class="value" style="color: #f56c6c">{{ stats.FAILED || 0 }}</div></div>
      <div class="stat-card"><div class="label">导出记录</div><div class="value">{{ packages.length }}</div></div>
    </div>

    <div class="export-grid">
      <div class="panel">
        <h3 style="margin-top: 0">成片 MP4</h3>
        <p class="muted">按时间轴视频轨合成，可设置分辨率、帧率、码率及 AI 标识。</p>
        <el-radio-group v-model="resolution" style="margin-bottom: 12px">
          <el-radio-button value="1080p">1080p</el-radio-button>
          <el-radio-button value="720p">720p</el-radio-button>
        </el-radio-group>
        <div class="option-grid">
          <label class="option-field">
            <span>帧率</span>
            <el-select v-model="fps" aria-label="帧率">
              <el-option v-for="value in [24, 25, 30, 50, 60]" :key="value" :label="`${value} fps`" :value="value" />
            </el-select>
          </label>
          <label class="option-field">
            <span>视频码率</span>
            <el-select v-model="bitrateKbps" aria-label="视频码率">
              <el-option v-for="value in [2000, 4000, 6000, 8000, 12000]" :key="value"
                :label="`${value / 1000} Mbps`" :value="value" />
            </el-select>
          </label>
        </div>
        <div class="ai-options">
          <el-switch v-model="writeAiMark" active-text="写入 AI 标识" />
          <el-checkbox v-model="hideAiMark" :disabled="!writeAiMark">
            隐藏画面标识
          </el-checkbox>
          <div class="muted ai-hint">
            写入时会在 MP4 元数据中记录 AI 生成信息；未隐藏时同时在画面右下角显示标识。
          </div>
        </div>
        <div class="ai-options">
          <el-switch v-model="smoothTransitions" active-text="镜头间柔和转场" />
          <el-switch v-model="frameInterpolation" active-text="运动镜头插帧" />
          <div class="muted ai-hint">使用约 0.25 秒交叉淡化衔接镜头，并可用 FFmpeg 运动估算补帧。淡化会缩短镜头交界处的总时长；插帧会增加导出耗时。</div>
        </div>
        <div>
          <el-button type="primary" :loading="creating" @click="exportMp4">导出 MP4</el-button>
        </div>
      </div>
      <div class="panel">
        <h3 style="margin-top: 0">剪映草稿</h3>
        <p class="muted">导出 video / audio / subtitle 三轨草稿包，可导入剪映专业版继续精修。</p>
        <el-select v-model="targetVersion" style="width: 160px; margin-bottom: 12px">
          <el-option label="5.x" value="5.x" />
        </el-select>
        <div>
          <el-button type="primary" :loading="creating" @click="exportJianying">导出剪映草稿</el-button>
        </div>
      </div>
    </div>

    <div class="panel">
      <h3 style="margin-top: 0">导出记录</h3>
      <el-table :data="packages" border size="small">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="type" label="类型" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.type === 'mp4' ? 'primary' : 'warning'">{{ row.type }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="大小" width="110">
          <template #default="{ row }">{{ sizeText(row.file_size) }}</template>
        </el-table-column>
        <el-table-column prop="message" label="说明" />
        <el-table-column prop="created_at" label="时间" width="170" />
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <a v-if="row.download_url" :href="row.download_url" target="_blank">
              <el-button size="small" type="primary" link>下载</el-button>
            </a>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!packages.length" class="empty">暂无导出记录</div>
    </div>
  </div>
</template>

<style scoped>
.export-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  margin-bottom: 16px;
}
.option-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  max-width: 460px;
  margin-bottom: 12px;
}
.option-field {
  display: grid;
  gap: 6px;
  color: var(--text-2);
  font-size: 13px;
}
.ai-options {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 18px;
  margin: 4px 0 14px;
}
.ai-hint {
  flex-basis: 100%;
  font-size: 12px;
  line-height: 1.5;
}
@media (max-width: 680px) {
  .export-grid,
  .option-grid {
    grid-template-columns: 1fr;
  }
}
</style>
