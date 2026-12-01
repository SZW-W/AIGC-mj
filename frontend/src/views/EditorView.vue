<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { timelineApi } from '@/api'

const route = useRoute()
const projectId = computed(() => Number(route.params.id))

const loading = ref(false)
const timeline = ref<any>(null)
const tracks = ref<any[]>([])
const selectedClip = ref<any>(null)
const playing = ref(false)
const playhead = ref(0)
const versionsVisible = ref(false)
const versions = ref<any[]>([])
let playTimer: any = null

const editVisible = ref(false)
const editForm = reactive({ duration_ms: 5000, text_content: '' })

const videoTrack = computed(() => tracks.value.find((t) => t.type === 'video'))
const subtitleTrack = computed(() => tracks.value.find((t) => t.type === 'subtitle'))

const totalMs = computed(() => {
  let max = 0
  for (const track of tracks.value) {
    for (const clip of track.clips || []) {
      max = Math.max(max, (clip.start_ms || 0) + (clip.duration_ms || 0))
    }
  }
  return max || 1
})

const activeClip = computed(() => {
  const clip = (videoTrack.value?.clips || []).find(
    (c: any) => playhead.value >= c.start_ms && playhead.value < c.start_ms + c.duration_ms,
  )
  return clip || (videoTrack.value?.clips || [])[0] || null
})

const activeSubtitle = computed(() => {
  return (subtitleTrack.value?.clips || []).find(
    (c: any) => playhead.value >= c.start_ms && playhead.value < c.start_ms + c.duration_ms,
  )
})

async function load() {
  loading.value = true
  try {
    const { data } = await timelineApi.get(projectId.value)
    timeline.value = data
    tracks.value = data.tracks || []
    playhead.value = 0
  } finally {
    loading.value = false
  }
}

onMounted(load)
onBeforeUnmount(() => clearInterval(playTimer))

function togglePlay() {
  if (playing.value) {
    playing.value = false
    clearInterval(playTimer)
    return
  }
  playing.value = true
  playTimer = setInterval(() => {
    playhead.value += 100
    if (playhead.value >= totalMs.value) {
      playhead.value = 0
    }
  }, 100)
}

function fmt(ms: number) {
  const s = Math.floor(ms / 1000)
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

function selectClip(track: any, clip: any) {
  selectedClip.value = { track, clip }
}

function openEdit() {
  if (!selectedClip.value) return
  editForm.duration_ms = selectedClip.value.clip.duration_ms
  editForm.text_content = selectedClip.value.clip.text_content || ''
  editVisible.value = true
}

function saveClipEdit() {
  if (!selectedClip.value) return
  const { track, clip } = selectedClip.value
  clip.duration_ms = Math.max(500, Number(editForm.duration_ms))
  clip.text_content = editForm.text_content
  resequence(track)
  editVisible.value = false
}

function resequence(track: any) {
  let cursor = 0
  for (const clip of track.clips || []) {
    clip.start_ms = cursor
    cursor += clip.duration_ms
  }
}

function moveClip(clip: any, direction: number) {
  if (!selectedClip.value) return
  const track = selectedClip.value.track
  const list = track.clips || []
  const index = list.indexOf(clip)
  const next = index + direction
  if (next < 0 || next >= list.length) return
  ;[list[index], list[next]] = [list[next], list[index]]
  resequence(track)
}

function splitClip() {
  if (!selectedClip.value || selectedClip.value.track.type !== 'video') return
  const { track, clip } = selectedClip.value
  if (clip.duration_ms < 1000) {
    ElMessage.warning('片段太短，无法分割')
    return
  }
  const half = Math.floor(clip.duration_ms / 2)
  clip.duration_ms = half
  const copy = { ...clip, id: undefined, duration_ms: half, text_content: '' }
  const list = track.clips || []
  list.splice(list.indexOf(clip) + 1, 0, copy)
  resequence(track)
  ElMessage.success('已分割片段')
}

function deleteClip() {
  if (!selectedClip.value) return
  const { track, clip } = selectedClip.value
  track.clips = (track.clips || []).filter((c: any) => c !== clip)
  resequence(track)
  selectedClip.value = null
}

async function autoFill() {
  if (!timeline.value) return
  const { data } = await timelineApi.autoFill(timeline.value.id)
  timeline.value = data
  tracks.value = data.tracks || []
  ElMessage.success('已按最新片段自动装配时间轴')
}

async function save() {
  if (!timeline.value) return
  const payload = tracks.value.map((t) => ({
    type: t.type,
    track_no: t.track_no,
    name: t.name,
    muted: t.muted,
    locked: t.locked,
    clips: (t.clips || []).map((c: any) => ({
      clip_id: c.clip_id || null,
      asset_url: c.asset_url || null,
      start_ms: c.start_ms,
      duration_ms: c.duration_ms,
      text_content: c.text_content || '',
      params: c.params || {},
    })),
  }))
  const { data } = await timelineApi.save(timeline.value.id, { tracks: payload, version_note: '手动编辑' })
  timeline.value = data
  tracks.value = data.tracks || []
  ElMessage.success(`已保存为 v${data.version}`)
}

async function openVersions() {
  const { data } = await timelineApi.versions(projectId.value)
  versions.value = data
  versionsVisible.value = true
}

async function switchVersion(version: any) {
  const { data } = await timelineApi.detail(version.id)
  timeline.value = data
  tracks.value = data.tracks || []
  versionsVisible.value = false
  ElMessage.success(`已切换到 v${version.version}`)
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">非线性编辑</h2>
        <div class="page-sub">
          时间轴 v{{ timeline?.version || '-' }} · {{ timeline?.resolution }} · {{ timeline?.fps }}fps ·
          总时长 {{ fmt(totalMs) }}
        </div>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-button @click="autoFill">自动装配</el-button>
        <el-button @click="openVersions">版本历史</el-button>
        <el-button type="primary" @click="save">保存为新版本</el-button>
      </div>
    </div>

    <div class="editor-layout">
      <div class="panel preview">
        <div class="monitor">
          <img v-if="activeClip?.asset_url" :src="activeClip.asset_url" alt="preview" />
          <div v-else class="muted">暂无画面</div>
          <div v-if="activeSubtitle" class="subtitle">{{ activeSubtitle.text_content }}</div>
        </div>
        <div class="transport">
          <el-button size="small" @click="togglePlay">{{ playing ? '暂停' : '播放' }}</el-button>
          <el-slider v-model="playhead" :max="totalMs" :show-tooltip="false" style="flex: 1; margin: 0 12px" />
          <span class="mono">{{ fmt(playhead) }} / {{ fmt(totalMs) }}</span>
        </div>
      </div>

      <div class="panel inspector">
        <h4 style="margin-top: 0">片段检查器</h4>
        <template v-if="selectedClip">
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="轨道">{{ selectedClip.track.name }}（{{ selectedClip.track.type }}）</el-descriptions-item>
            <el-descriptions-item label="起始">{{ selectedClip.clip.start_ms }} ms</el-descriptions-item>
            <el-descriptions-item label="时长">{{ selectedClip.clip.duration_ms }} ms</el-descriptions-item>
            <el-descriptions-item label="素材">
              {{ selectedClip.clip.clip_id ? `clip#${selectedClip.clip.clip_id}` : (selectedClip.clip.asset_url || '无') }}
            </el-descriptions-item>
          </el-descriptions>
          <div style="margin-top: 12px; display: flex; flex-wrap: wrap; gap: 8px">
            <el-button size="small" @click="openEdit">编辑属性</el-button>
            <el-button size="small" :disabled="selectedClip.track.type !== 'video'" @click="splitClip">分割</el-button>
            <el-button size="small" @click="moveClip(selectedClip.clip, -1)">左移</el-button>
            <el-button size="small" @click="moveClip(selectedClip.clip, 1)">右移</el-button>
            <el-button size="small" type="danger" @click="deleteClip">删除</el-button>
          </div>
        </template>
        <div v-else class="muted">点击轨道中的片段进行编辑</div>
      </div>
    </div>

    <div class="panel" style="margin-top: 14px">
      <div v-for="track in tracks" :key="track.id || track.type" class="timeline-track">
        <div class="track-label">
          {{ track.name }}<br />
          <el-tag size="small" :type="track.type === 'video' ? 'primary' : track.type === 'subtitle' ? 'warning' : 'info'">
            {{ track.type }}
          </el-tag>
        </div>
        <div class="track-lane">
          <div
            v-for="(clip, i) in track.clips || []"
            :key="clip.id || i"
            class="track-clip"
            :class="{ subtitle: track.type === 'subtitle', active: selectedClip?.clip === clip }"
            :style="{ minWidth: Math.max(64, Math.min(220, clip.duration_ms / 40)) + 'px' }"
            @click="selectClip(track, clip)"
          >
            <div>{{ track.type === 'subtitle' ? (clip.text_content || '字幕').slice(0, 12) : `片段 ${Number(i) + 1}` }}</div>
            <div class="muted" style="font-size: 10px">{{ fmt(clip.duration_ms) }}</div>
          </div>
          <div v-if="!(track.clips || []).length" class="muted" style="font-size: 12px; padding: 12px">
            空轨道
          </div>
        </div>
      </div>
      <div v-if="!tracks.length" class="empty">暂无时间轴，点击「自动装配」从最新片段生成。</div>
    </div>

    <el-dialog v-model="editVisible" title="编辑片段" width="420px">
      <el-form label-position="top">
        <el-form-item label="时长（毫秒）">
          <el-input-number v-model="editForm.duration_ms" :min="500" :max="60000" :step="500" style="width: 100%" />
        </el-form-item>
        <el-form-item v-if="selectedClip?.track?.type === 'subtitle'" label="字幕文本">
          <el-input v-model="editForm.text_content" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" @click="saveClipEdit">确定</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="versionsVisible" title="时间轴版本" size="420px">
      <div v-for="v in versions" :key="v.id" class="version-row">
        <div>
          <strong>v{{ v.version }}</strong>
          <span class="muted" style="margin-left: 8px">{{ v.updated_at }}</span>
        </div>
        <el-button size="small" link type="primary" @click="switchVersion(v)">载入</el-button>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.editor-layout {
  display: grid;
  grid-template-columns: 1fr 300px;
  gap: 14px;
  align-items: start;
}
.preview {
  padding: 14px;
}
.monitor {
  position: relative;
  height: 330px;
  background: #0f172a;
  border-radius: 10px;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}
.monitor img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.subtitle {
  position: absolute;
  bottom: 18px;
  left: 50%;
  transform: translateX(-50%);
  background: rgba(0, 0, 0, 0.6);
  color: #fff;
  padding: 4px 12px;
  border-radius: 6px;
  max-width: 80%;
  font-size: 14px;
}
.transport {
  display: flex;
  align-items: center;
  margin-top: 12px;
}
.inspector {
  padding: 14px;
  min-height: 300px;
}
.track-clip.active {
  outline: 2px solid var(--brand);
}
.version-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 0;
  border-bottom: 1px dashed var(--line);
}
</style>
