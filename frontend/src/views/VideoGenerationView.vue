<script setup lang="ts">
import { computed, onActivated, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { exportApi, mediaGenerationApi, providerApi, storyboardApi, timelineApi } from '@/api'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => Number(route.params.id))
const loading = ref(false)
const boards = ref<any[]>([])
const boardId = ref<number | undefined>()
const shots = ref<any[]>([])
const mediaByShot = ref<Record<number, { video?: string; audio?: string }>>({})
const durationByShot = ref<Record<number, number>>({})
const busy = ref<Record<string, boolean>>({})
const loadError = ref('')
const hasLoaded = ref(false)
const videoSelection = ref<any>(null)
const mergedVideoUrl = ref('')
const merging = ref(false)
let requestVersion = 0
const videoProviderSupported = computed(() => {
  const platform = String(videoSelection.value?.platform || '').toLowerCase()
  if (!platform) return true
  if (['bailian', 'aliyun', 'dashscope'].includes(platform)) return true
  if (platform === 'seedance') return true
  return platform === 'agnes' && /^agnes-video-2\.5(?:-flash)?$/i.test(videoSelection.value?.model_name || '')
})

async function loadBoard(id?: number) {
  if (!id) {
    boardId.value = undefined
    shots.value = []
    return
  }
  const targetProjectId = projectId.value
  boardId.value = id
  try {
    const { data } = await storyboardApi.get(id)
    if (targetProjectId === projectId.value && id === boardId.value) {
      shots.value = data.shots || []
      for (const shot of shots.value) {
        if (durationByShot.value[shot.id] == null) {
          durationByShot.value[shot.id] = Math.max(1, Math.min(12, Math.round(Number(shot.duration_sec || 5))))
        }
      }
      loadError.value = ''
    }
  } catch (error: any) {
    if (targetProjectId === projectId.value && id === boardId.value) {
      loadError.value = error?.response?.data?.message || error?.response?.data?.detail?.message || '分镜详情加载失败，请重试'
      shots.value = []
      ElMessage.error(loadError.value)
    }
  }
}

async function load() {
  const currentProjectId = projectId.value
  const version = ++requestVersion
  loading.value = true
  loadError.value = ''
  hasLoaded.value = false
  try {
    const [boardResult, selectionResult, defaultProviderResult] = await Promise.all([
      storyboardApi.list(currentProjectId),
      providerApi.modelSelections().catch(() => ({ data: { selections: {} } })),
      providerApi.defaultProvider().catch(() => ({ data: {} })),
    ])
    const data = boardResult.data
    if (version !== requestVersion || currentProjectId !== projectId.value) return
    videoSelection.value = selectionResult.data?.selections?.video || defaultProviderResult.data || null
    const items = Array.isArray(data) ? data : []
    boards.value = items
    const selected = items.find((item: any) => item.id === boardId.value) || items[0]
    if (selected) await loadBoard(selected.id)
    else {
      boardId.value = undefined
      shots.value = []
    }
    try {
      const { data: media } = await timelineApi.media(currentProjectId)
      if (version !== requestVersion || currentProjectId !== projectId.value) return
      const map: Record<number, { video?: string; audio?: string }> = {}
      const all = [...(media.clips || []), ...(media.timeline_media || [])]
      for (const item of all) {
        const shotId = Number(item.shot_id)
        if (!shotId) continue
        map[shotId] ||= {}
        const type = item.media_type === 'audio' || item.track_type === 'voice' ? 'audio' : item.media_type === 'video' ? 'video' : undefined
        if (type && !map[shotId][type]) map[shotId][type] = item.media_url
      }
      mediaByShot.value = map
    } catch (error: any) {
      // Keep storyboard usable even if the optional timeline media endpoint is temporarily unavailable.
      mediaByShot.value = {}
    }
    try {
      const { data: packages } = await exportApi.list(currentProjectId)
      const latest = (packages || []).find((item: any) => item.type === 'mp4' && item.status === 'SUCCEEDED')
      mergedVideoUrl.value = latest?.download_url || latest?.file_url || ''
    } catch {
      mergedVideoUrl.value = ''
    }
  } catch (error: any) {
    if (version === requestVersion) {
      loadError.value = error?.response?.data?.message || error?.response?.data?.detail?.message || '分镜加载失败，请重试'
      boards.value = []
      boardId.value = undefined
      shots.value = []
      ElMessage.error(loadError.value)
    }
  } finally {
    if (version === requestVersion) {
      hasLoaded.value = true
      loading.value = false
    }
  }
}

watch(projectId, () => {
  boards.value = []
  boardId.value = undefined
  shots.value = []
  mediaByShot.value = {}
  videoSelection.value = null
  void load()
}, { immediate: true })

onActivated(() => {
  // The page may be kept alive; refresh its project data whenever it becomes visible again.
  if (hasLoaded.value) void load()
})

async function generate(shot: any, kind: 'video' | 'speech') {
  const key = `${shot.id}:${kind}`
  busy.value[key] = true
  try {
    const api = kind === 'video' ? mediaGenerationApi.video : mediaGenerationApi.speech
    const { data } = await api({
      project_id: projectId.value,
      shot_id: shot.id,
      ...(kind === 'video' ? { duration_sec: durationByShot.value[shot.id] } : {}),
    })
    mediaByShot.value[shot.id] = { ...mediaByShot.value[shot.id], [kind === 'video' ? 'video' : 'audio']: data.media_url }
    if (kind === 'video' && data.duration_sec) durationByShot.value[shot.id] = data.duration_sec
    if (kind === 'video' && Number(data.provider_duration_sec) > Number(data.duration_sec)) {
      ElMessage.success(`视频已裁剪为 ${data.duration_sec} 秒，可在下方预览；当前供应商实际生成并计费用时为 ${data.provider_duration_sec} 秒`)
    } else {
      ElMessage.success(kind === 'video' ? '视频生成完成，可在下方预览' : '音频生成完成，可在下方试听')
    }
  } catch (error: any) {
    const message = error?.response?.data?.message || error?.response?.data?.detail?.message || error?.message
    ElMessage.error(message || (kind === 'video' ? '视频生成失败' : '音频生成失败'))
  } finally {
    busy.value[key] = false
  }
}

async function mergeGeneratedVideos() {
  if (merging.value) return
  try {
    await ElMessageBox.confirm(
      '系统会按分镜顺序整理已生成的视频和配音，再导出为一个 MP4 成片。不会调用视频模型，也不会为未生成的分镜补生成；当前时间轴的视频轨会按生成结果重新装配。',
      '合成一个视频',
      { type: 'info', confirmButtonText: '开始合成', cancelButtonText: '取消' },
    )
  } catch { return }

  merging.value = true
  try {
    const { data: timeline } = await timelineApi.get(projectId.value)
    const videoTrack = (timeline.tracks || []).find((track: any) => track.type === 'video')
    if (!videoTrack) throw new Error('当前项目没有视频轨，请先生成分镜视频')
    const { data: arranged } = await timelineApi.autoFill(timeline.id)
    const arrangedVideoTrack = (arranged.tracks || []).find((track: any) => track.type === 'video')
    const videoClips = arrangedVideoTrack?.clips || []
    if (!videoClips.length) throw new Error('还没有已生成的视频可合成，请先逐镜生成需要的镜头视频')

    const { data: task } = await exportApi.mp4({
      project_id: projectId.value,
      timeline_id: timeline.id,
      resolution: '1080p',
      fps: 30,
      bitrate_kbps: 6000,
      write_ai_mark: false,
      hide_ai_mark: false,
    })
    ElMessage.info('已提交合成任务，正在合并视频与配音…')
    for (let attempt = 0; attempt < 300; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 2000))
      const { data: status } = await exportApi.get(task.id)
      if (status.status === 'SUCCEEDED') {
        mergedVideoUrl.value = status.download_url || status.file_url || ''
        if (!mergedVideoUrl.value) throw new Error('合成已完成，但没有返回成片地址')
        ElMessage.success('多个分镜已合成为一个 MP4，并已加入编辑器素材库')
        return
      }
      if (status.status === 'FAILED') throw new Error(status.message || '成片合成失败')
    }
    throw new Error('合成仍在后台进行，可稍后到导出页面查看结果')
  } catch (error: any) {
    const message = error?.response?.data?.message || error?.response?.data?.detail?.message || error?.message
    ElMessage.error(message || '合成成片失败')
  } finally {
    merging.value = false
  }
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">生成视频</h2>
        <div class="page-sub">逐镜生成的是可替换的镜头素材；点击“合成一个视频”后，系统会按分镜顺序把已有镜头视频和配音导出为一个 MP4 成片。未生成的镜头不会自动调用模型。</div>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-select :model-value="boardId" placeholder="选择分镜版本" clearable style="width: 280px" @change="loadBoard">
          <el-option v-for="board in boards" :key="board.id" :value="board.id" :label="`${board.episode?.title || `第${board.episode_id}集`} · v${board.version} · ${board.shot_count} 镜头`" />
        </el-select>
        <el-button @click="load">刷新</el-button>
        <el-button type="success" :loading="merging" :disabled="!shots.length" @click="mergeGeneratedVideos">合成一个视频</el-button>
      </div>
    </div>

    <el-alert
      v-if="!videoProviderSupported"
      type="warning"
      :closable="false"
      show-icon
      title="当前视频模型或供应商尚未接入视频生成协议"
      description="目前视频生成已接通 Agnes AI Video 2.5 与阿里百炼。请在模型设置中为“视频”选择其中一个已接通的模型；语音能力可以独立选择其他已接通供应商。"
      style="margin-bottom: 14px"
    >
      <template #default>
        <el-button link type="primary" @click="router.push('/settings/models')">前往模型设置</el-button>
      </template>
    </el-alert>

    <div v-if="!loading && loadError" class="panel empty">
      {{ loadError }}
      <el-button link type="primary" @click="load">重试加载</el-button>
    </div>
    <div v-else-if="!loading && hasLoaded && !shots.length" class="panel empty">
      {{ boards.length ? '当前分镜版本没有镜头，请切换版本或到“分镜”页面生成镜头。' : '当前项目还没有分镜，请先到“分镜”页面生成分镜。' }}
    </div>
    <div v-else class="video-shot-list">
      <section v-if="mergedVideoUrl" class="panel merged-preview">
        <strong>已合成的成片</strong>
        <video :src="mergedVideoUrl" controls playsinline preload="metadata" />
        <div class="muted">该 MP4 已加入非线性编辑的素材库，可以预览或拖入时间轴复用。</div>
      </section>
      <section v-for="shot in shots" :key="shot.id" class="panel video-shot">
        <div class="video-shot-head">
          <div>
            <strong>镜头 {{ shot.shot_no }}</strong>
            <el-tag size="small" style="margin-left: 8px">{{ shot.shot_size }} · {{ shot.camera_move }}</el-tag>
            <el-tag size="small" type="info" style="margin-left: 6px">分镜 {{ Number(shot.duration_sec).toFixed(1) }} 秒</el-tag>
          </div>
          <div class="video-shot-actions">
            <el-input-number v-model="durationByShot[shot.id]" size="small" :min="1" :max="12" :step="1" controls-position="right" style="width: 138px" aria-label="生成视频时长">
              <template #suffix><span>秒</span></template>
            </el-input-number>
            <el-button type="primary" size="small" :loading="busy[`${shot.id}:video`]" :disabled="!shot.action || !videoProviderSupported" @click="generate(shot, 'video')">生成视频</el-button>
            <el-button type="warning" plain size="small" :loading="busy[`${shot.id}:speech`]" :disabled="!shot.dialogue" @click="generate(shot, 'speech')">生成音频</el-button>
          </div>
        </div>
        <div class="shot-description"><b>画面：</b>{{ shot.action || '尚无画面描述' }}</div>
        <div class="shot-description"><b>台词：</b>{{ shot.dialogue || '无台词' }}</div>
        <div class="media-previews">
          <div class="media-preview-box">
            <div class="muted">视频预览</div>
            <video v-if="mediaByShot[shot.id]?.video" :src="mediaByShot[shot.id]?.video" controls playsinline preload="metadata" />
            <div v-else class="media-empty">尚未生成视频</div>
          </div>
          <div class="media-preview-box">
            <div class="muted">音频预览</div>
            <audio v-if="mediaByShot[shot.id]?.audio" :src="mediaByShot[shot.id]?.audio" controls preload="metadata" />
            <div v-else class="media-empty">尚未生成音频</div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.video-shot-list { display: grid; gap: 14px; }
.video-shot { padding: 16px; }
.video-shot-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.video-shot-actions { display: flex; gap: 8px; }
.shot-description { margin-top: 10px; line-height: 1.6; color: var(--el-text-color-regular); }
.media-previews { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(240px, 1fr); gap: 14px; margin-top: 14px; }
.media-preview-box { min-width: 0; padding: 12px; border: 1px solid var(--el-border-color); border-radius: 8px; }
.media-preview-box video { display: block; width: 100%; max-height: 380px; margin-top: 8px; background: #111; border-radius: 6px; }
.media-preview-box audio { display: block; width: 100%; margin-top: 18px; }
.media-empty { display: grid; min-height: 80px; place-items: center; color: var(--el-text-color-placeholder); }
.merged-preview { padding: 16px; display: grid; gap: 10px; }
.merged-preview video { display: block; width: 100%; max-height: 480px; background: #111; border-radius: 6px; }
@media (max-width: 760px) { .video-shot-head { align-items: flex-start; flex-direction: column; } .media-previews { grid-template-columns: 1fr; } }
</style>
