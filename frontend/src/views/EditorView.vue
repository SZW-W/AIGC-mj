<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { exportApi, generationApi, timelineApi } from '@/api'

const route = useRoute()
const projectId = computed(() => Number(route.params.id))

const loading = ref(false)
const timeline = ref<any>(null)
const tracks = ref<any[]>([])
const selectedClip = ref<any>(null)
const renderedPreviewUrl = ref('')
const previewVideo = ref<HTMLVideoElement | null>(null)
const playing = ref(false)
const playhead = ref(0)
const versionsVisible = ref(false)
const versions = ref<any[]>([])
const mediaVisible = ref(false)
const mediaLoading = ref(false)
const mediaItems = ref<any[]>([])
const selectedMedia = ref<any>(null)
const selectedMediaIds = ref<string[]>([])
const bulkDeletingMedia = ref(false)
const previewSource = ref<'timeline' | 'render' | 'media'>('timeline')
const draggedTimelineClip = ref<any>(null)
let playTimer: any = null
let switchingTimelineClip = false
let pendingTimelineSeekMs: number | null = null
let pendingTimelinePlay = false

const editVisible = ref(false)
const editForm = ref({ duration_ms: 5000, text_content: '', asset_url: '' })

const videoTrack = computed(() => tracks.value.find((t) => t.type === 'video'))
const subtitleTrack = computed(() => tracks.value.find((t) => t.type === 'subtitle'))

const totalMs = computed(() => {
  let max = 0
  for (const track of tracks.value.filter((item) => item.type !== 'subtitle')) {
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

const activeClipIsVideo = computed(() => activeClip.value?.params?.media_type === 'video' || /\.(mp4|mov|m4v|webm|mkv)(?:$|\?)/i.test(activeClip.value?.asset_url || ''))
const nextVideoUrl = computed(() => {
  const clips = timelineClips()
  const index = clips.indexOf(activeClip.value)
  const next = index >= 0 ? clips.slice(index + 1).find((clip: any) => clipKind(clip) === '视频') : null
  return next?.asset_url || ''
})
const previewUrl = computed(() => previewSource.value === 'render' ? renderedPreviewUrl.value : previewSource.value === 'media' ? selectedMedia.value?.media_url : activeClip.value?.asset_url)
const previewIsVideo = computed(() => previewSource.value === 'timeline' ? activeClipIsVideo.value : /\.(mp4|mov|m4v|webm|mkv)(?:$|\?)/i.test(previewUrl.value || ''))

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
    renderedPreviewUrl.value = ''
    try {
      const { data: packages } = await exportApi.list(projectId.value)
      const rendered = (packages || []).find(
        (item: any) => item.timeline_id === data.id && item.type === 'mp4' && item.status === 'SUCCEEDED' && item.download_url,
      )
      if (rendered) renderedPreviewUrl.value = rendered.download_url
    } catch {
      // Keep clip preview available when export history cannot be fetched.
    }
  } finally {
    loading.value = false
  }
}

onMounted(load)
onBeforeUnmount(stopPlayTimer)

function stopPlayTimer() {
  if (playTimer) clearInterval(playTimer)
  playTimer = null
}

function timelineClips() {
  return [...(videoTrack.value?.clips || [])].sort((a: any, b: any) => a.start_ms - b.start_ms)
}

function advanceTimeline() {
  const clips = timelineClips()
  const index = clips.indexOf(activeClip.value)
  const next = clips[index + 1]
  if (next) {
    switchingTimelineClip = true
    playhead.value = next.start_ms || 0
    return
  }
  switchingTimelineClip = false
  playing.value = false
  stopPlayTimer()
  playhead.value = 0
}

async function playTimelineVideo() {
  await nextTick()
  if (previewSource.value !== 'timeline' || !playing.value || !previewVideo.value) return
  const video = previewVideo.value
  const clip = activeClip.value
  if (clip) pendingTimelineSeekMs = Math.max(0, playhead.value - clip.start_ms)
  pendingTimelinePlay = true
  if (video.readyState < HTMLMediaElement.HAVE_METADATA) return
  applyTimelineVideoPosition()
}

function applyTimelineVideoPosition() {
  const video = previewVideo.value
  if (!video || previewSource.value !== 'timeline' || video.readyState < HTMLMediaElement.HAVE_METADATA) return
  const source = activeClip.value?.asset_url
  if (source) {
    const expectedSource = new URL(source, window.location.href).href
    if (video.currentSrc && video.currentSrc !== expectedSource) return
  }
  if (pendingTimelineSeekMs !== null) {
    const maxSeek = Number.isFinite(video.duration) ? Math.max(0, video.duration - 0.05) * 1000 : pendingTimelineSeekMs
    const target = Math.min(pendingTimelineSeekMs, maxSeek) / 1000
    if (Math.abs(video.currentTime - target) > 0.08) video.currentTime = target
    pendingTimelineSeekMs = null
  }
  if (pendingTimelinePlay && playing.value) {
    pendingTimelinePlay = false
    void video.play().catch(() => {
      playing.value = false
      switchingTimelineClip = false
      ElMessage.error('视频片段无法播放，请检查素材地址或格式')
    })
  }
}

function handlePreviewPlay() {
  playing.value = true
  switchingTimelineClip = false
  pendingTimelinePlay = false
}

function handlePreviewMetadata() {
  if (previewSource.value !== 'timeline') return
  applyTimelineVideoPosition()
}

function clipGapBefore(track: any, index: number) {
  const clip = track.clips?.[index]
  if (!clip) return 0
  const previousEnd = index > 0
    ? Math.max(...track.clips.slice(0, index).map((item: any) => item.start_ms + item.duration_ms))
    : 0
  return Math.max(0, clip.start_ms - previousEnd)
}

function handlePreviewError() {
  if (previewSource.value !== 'timeline' || !playing.value) return
  switchingTimelineClip = false
  pendingTimelinePlay = false
  playing.value = false
  ElMessage.error('当前视频素材加载失败，已暂停时间轴播放')
}

watch(activeClip, async (clip, previous) => {
  if (previewSource.value !== 'timeline' || clip === previous) return
  await nextTick()
  const video = previewVideo.value
  if (video && clip && activeClipIsVideo.value) {
    pendingTimelineSeekMs = Math.max(0, playhead.value - clip.start_ms)
    pendingTimelinePlay = playing.value
    applyTimelineVideoPosition()
  } else if (playing.value && clip) {
    // Still images have no media clock, so advance them using their timeline duration.
    if (!playTimer) startImagePlayback()
  }
  if (!playing.value) switchingTimelineClip = false
})

watch(previewSource, async (source) => {
  if (source !== 'timeline') {
    stopPlayTimer()
    if (previewVideo.value) previewVideo.value.pause()
    playing.value = false
  } else if (playing.value && activeClipIsVideo.value) {
    await playTimelineVideo()
  }
})

function startImagePlayback() {
  stopPlayTimer()
  playTimer = setInterval(() => {
    if (previewSource.value !== 'timeline' || !playing.value) {
      stopPlayTimer()
      return
    }
    const clip = activeClip.value
    if (!clip) {
      playing.value = false
      stopPlayTimer()
      return
    }
    const end = clip.start_ms + clip.duration_ms
    if (playhead.value + 100 >= end) advanceTimeline()
    else playhead.value += 100
  }, 100)
}

function togglePlay() {
  if (previewSource.value !== 'timeline' && previewVideo.value) {
    if (previewVideo.value.paused) {
      void previewVideo.value.play().catch(() => ElMessage.error('成片无法播放，请检查音频/视频素材'))
    } else {
      previewVideo.value.pause()
    }
    return
  }
  if (playing.value) {
    playing.value = false
    stopPlayTimer()
    previewVideo.value?.pause()
    return
  }
  playing.value = true
  if (previewSource.value !== 'timeline') {
    if (previewVideo.value) void previewVideo.value.play().catch(() => { playing.value = false })
    return
  }
  if (activeClipIsVideo.value) void playTimelineVideo()
  else startImagePlayback()
}

function seekPreview() {
  if (previewSource.value !== 'timeline') {
    if (previewVideo.value) previewVideo.value.currentTime = playhead.value / 1000
    return
  }
  stopPlayTimer()
  const clip = activeClip.value
  const video = previewVideo.value
  if (video && clip && activeClipIsVideo.value) {
    pendingTimelineSeekMs = Math.max(0, playhead.value - clip.start_ms)
    pendingTimelinePlay = playing.value
    applyTimelineVideoPosition()
  } else if (playing.value) {
    startImagePlayback()
  }
}

function syncPlayheadFromPreview() {
  if (!previewVideo.value) return
  if (previewSource.value !== 'timeline') {
    playhead.value = Math.round(previewVideo.value.currentTime * 1000)
    return
  }
  const clip = activeClip.value
  if (!clip) return
  const localMs = Math.round(previewVideo.value.currentTime * 1000)
  const clipEnd = clip.start_ms + clip.duration_ms
  if (clip.start_ms + localMs >= clipEnd - 30) {
    advanceTimeline()
    return
  }
  playhead.value = clip.start_ms + localMs
}

function resetPreview() {
  if (previewSource.value === 'timeline') {
    // A browser may emit pause as a video reaches its natural end; keep the
    // timeline transport active while the next clip is being mounted.
    playing.value = true
    switchingTimelineClip = true
    pendingTimelinePlay = true
    advanceTimeline()
    return
  }
  playing.value = false
  stopPlayTimer()
}

function handlePreviewPause() {
  if (switchingTimelineClip) return
  playing.value = false
  stopPlayTimer()
}

function fmt(ms: number) {
  const s = Math.floor(ms / 1000)
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

function clipKind(clip: any) {
  const mediaType = clip.params?.media_type
  return mediaType === 'video' || /\.(mp4|mov|m4v|webm|mkv)(?:$|\?)/i.test(clip.asset_url || '') ? '视频' : '图片'
}

function selectClip(track: any, clip: any) {
  selectedClip.value = { track, clip }
  if (track.type === 'video') {
    playhead.value = clip.start_ms || 0
    previewSource.value = 'timeline'
  }
}

function openEdit() {
  if (!selectedClip.value) return
  editForm.value.duration_ms = selectedClip.value.clip.duration_ms
  editForm.value.text_content = selectedClip.value.clip.text_content || ''
  editForm.value.asset_url = selectedClip.value.clip.asset_url || ''
  editVisible.value = true
}

function saveClipEdit() {
  if (!selectedClip.value) return
  const { track, clip } = selectedClip.value
  clip.duration_ms = Math.max(500, Number(editForm.value.duration_ms))
  clip.text_content = editForm.value.text_content
  clip.asset_url = editForm.value.asset_url.trim() || null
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

async function deleteClip() {
  if (!selectedClip.value) return
  const { track, clip } = selectedClip.value
  try {
    await ElMessageBox.confirm('从当前编辑版本移除此片段？保存后会生成新的时间轴版本。', '移除片段', { type: 'warning' })
  } catch { return }
  track.clips = (track.clips || []).filter((c: any) => c !== clip)
  resequence(track)
  selectedClip.value = null
  ElMessage.success('片段已移除，保存时间轴后生效')
}

async function autoFill() {
  if (!timeline.value) return
  try {
    await ElMessageBox.confirm('按分镜顺序重建视频轨，只装入“生成视频”页面已生成的视频素材，不会把分镜参考图当成视频。对应配音和字幕会一并整理。是否继续？', '按生成结果装配时间轴', { type: 'warning', confirmButtonText: '继续装配', cancelButtonText: '取消' })
  } catch { return }
  const { data } = await timelineApi.autoFill(timeline.value.id)
  timeline.value = data
  tracks.value = data.tracks || []
  ElMessage.success('已按最新片段自动装配时间轴')
}

async function openMedia() {
  mediaLoading.value = true
  try {
    const { data } = await timelineApi.media(projectId.value)
    const clips = (data.clips || []).map((item: any) => ({ ...item, label: `分镜 ${item.shot_id} · ${item.media_type}` }))
    const generated = (data.timeline_media || []).map((item: any) => ({ ...item, label: `${item.track_type === 'voice' ? '配音' : '视频'}${item.shot_id ? ` · 分镜 ${item.shot_id}` : ''}` }))
    const merged = (data.exported_media || []).map((item: any) => ({ ...item, label: '合成成片 · MP4' }))
    const stored = (data.stored_media || []).map((item: any) => ({ ...item, label: `本地文件 · ${item.text_content}` }))
    const unique = new Map<string, any>()
    ;[...clips, ...generated, ...merged, ...stored].forEach((item) => unique.set(`${item.media_url}:${item.track_type}`, item))
    mediaItems.value = [...unique.values()]
    selectedMediaIds.value = []
    mediaVisible.value = true
  } catch {
    ElMessage.error('素材库加载失败，请确认后端服务已启动后重试')
  } finally {
    mediaLoading.value = false
  }
}

async function deleteSelectedMedia() {
  const selected = mediaItems.value.filter((item) => selectedMediaIds.value.includes(item.id)
    && (item.clip_id || String(item.id).startsWith('timeline-') || item.stored_path))
  if (!selected.length) return
  try {
    await ElMessageBox.confirm(`将从素材库删除选中的 ${selected.length} 项，并移除其在本项目各时间轴版本中的引用。已导出的 MP4 文件不会受影响。`, '批量删除素材', { type: 'warning' })
  } catch { return }
  bulkDeletingMedia.value = true
  try {
    const clipIds = [...new Set(selected.filter((item) => item.clip_id).map((item) => Number(item.clip_id)))]
    const timelineMediaIds = [...new Set(selected.filter((item) => String(item.id).startsWith('timeline-')).map((item) => Number(item.source_id)))]
    const storedPaths = [...new Set(selected.filter((item) => item.stored_path).map((item) => String(item.stored_path)))]
    await timelineApi.bulkRemoveMedia(projectId.value, { clip_ids: clipIds, timeline_media_ids: timelineMediaIds, stored_paths: storedPaths })
    const removedUrls = new Set(selected.map((item) => item.media_url))
    mediaItems.value = mediaItems.value.filter((item) => !removedUrls.has(item.media_url))
    for (const track of tracks.value) {
      track.clips = (track.clips || []).filter((clip: any) => !removedUrls.has(clip.asset_url))
      resequence(track)
    }
    if (selectedClip.value && removedUrls.has(selectedClip.value.clip?.asset_url)) selectedClip.value = null
    selectedMediaIds.value = []
    ElMessage.success(`已删除 ${selected.length} 项素材`)
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.message || error?.response?.data?.detail?.message || '批量删除失败')
  } finally {
    bulkDeletingMedia.value = false
  }
}

function toggleAllMediaSelection(checked: boolean) {
  selectedMediaIds.value = checked
      ? mediaItems.value.filter((item) => item.clip_id || String(item.id).startsWith('timeline-') || item.stored_path).map((item) => item.id)
    : []
}

function previewMedia(item: any) {
  selectedMedia.value = item
  previewSource.value = 'media'
}

function startDragMedia(item: any, event: DragEvent) {
  event.dataTransfer?.setData('application/json', JSON.stringify(item))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}

function startDragTimeline(track: any, clip: any, event: DragEvent) {
  draggedTimelineClip.value = { track, clip }
  if (event.dataTransfer) {
    event.dataTransfer.setData('text/plain', 'timeline-clip')
    event.dataTransfer.effectAllowed = 'move'
  }
}

function dropTimelineClip(track: any, target: any, event: DragEvent) {
  const dragged = draggedTimelineClip.value
  draggedTimelineClip.value = null
  if (!dragged) {
    dropMedia(track, event)
    return
  }
  if (dragged.track !== track || dragged.clip === target) return
  const list = track.clips || []
  const from = list.indexOf(dragged.clip)
  const to = list.indexOf(target)
  if (from < 0 || to < 0) return
  list.splice(from, 1)
  list.splice(to, 0, dragged.clip)
  resequence(track)
  selectClip(track, dragged.clip)
}

function dropMedia(track: any, event: DragEvent) {
  if (!event.dataTransfer) return
  if (draggedTimelineClip.value) {
    const dragged = draggedTimelineClip.value
    draggedTimelineClip.value = null
    if (dragged.track === track) {
      const list = track.clips || []
      list.splice(list.indexOf(dragged.clip), 1)
      list.push(dragged.clip)
      resequence(track)
      selectClip(track, dragged.clip)
    }
    return
  }
  try {
    const item = JSON.parse(event.dataTransfer.getData('application/json'))
    const isAudio = item.track_type === 'voice' || item.media_type === 'audio'
    const isVideo = item.media_type === 'video' || /\.(mp4|mov|m4v|webm|mkv)(?:$|\?)/i.test(item.media_url || '')
    const isImage = item.media_type === 'image'
    const compatible = track.type === 'video' ? (isImage || isVideo) :
      ['voice', 'bgm'].includes(track.type) ? (isAudio || isVideo) : false
    if (!compatible) {
      ElMessage.warning(track.type === 'voice' || track.type === 'bgm'
        ? '该轨道仅接受音频或带音轨的视频素材'
        : '该轨道仅接受图片或视频素材')
      return
    }
    const list = track.clips || (track.clips = [])
    const duration = Math.max(500, Math.round(Number(item.duration_sec || 5) * 1000))
    const cursor = list.reduce((max: number, clip: any) => Math.max(max, clip.start_ms + clip.duration_ms), 0)
    const added = { id: undefined, clip_id: item.clip_id || null, asset_url: item.media_url, start_ms: cursor,
      duration_ms: duration, text_content: item.text_content || '', params: { media_type: item.media_type, shot_id: item.shot_id, generated_by: 'editor-media' } }
    list.push(added)
    list.sort((a: any, b: any) => a.start_ms - b.start_ms)
    selectClip(track, added)
    ElMessage.success('素材已加入时间轴，保存后生成新版本')
  } catch {
    ElMessage.warning('无法读取拖入的素材')
  }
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

function isVideoMedia(item: any) {
  return item.media_type === 'video' || /\.(mp4|mov|m4v|webm|mkv)(?:$|\?)/i.test(item.media_url || '')
}

async function deleteLibraryMedia(item: any) {
  const label = item.label || '该素材'
  try {
    await ElMessageBox.confirm(`删除「${label}」素材？该媒体在本项目各时间轴版本中的片段引用会一并移除，保存文件不会被直接擦除。`, '删除素材', { type: 'warning' })
    if (item.stored_path) {
      await timelineApi.bulkRemoveMedia(projectId.value, { clip_ids: [], timeline_media_ids: [], stored_paths: [item.stored_path] })
    }
    else if (item.clip_id) await generationApi.removeClip(item.clip_id)
    else if (String(item.id).startsWith('timeline-')) {
      await timelineApi.removeMedia(item.source_id, projectId.value)
      if (item.timeline_id === timeline.value?.id) {
        for (const track of tracks.value) {
          track.clips = (track.clips || []).filter((clip: any) => clip.asset_url !== item.media_url)
          resequence(track)
        }
        if (selectedClip.value?.clip?.asset_url === item.media_url) selectedClip.value = null
      }
    }
    else {
      ElMessage.warning('该素材当前不支持从素材库删除')
      return
    }
    mediaItems.value = mediaItems.value.filter((candidate) => candidate !== item)
    ElMessage.success('素材已从素材库移除')
  } catch (error: any) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error?.response?.data?.message || error?.response?.data?.detail?.message || '删除素材失败')
    }
  }
}

async function deleteVersion(version: any) {
  try {
    await ElMessageBox.confirm(`永久删除时间轴 v${version.version}？此版本的轨道和片段记录将移除。`, '删除时间轴版本', { type: 'warning' })
    await timelineApi.removeVersion(version.id)
    versions.value = versions.value.filter((item) => item.id !== version.id)
    if (timeline.value?.id === version.id) {
      const { data } = await timelineApi.get(projectId.value)
      timeline.value = data
      tracks.value = data.tracks || []
      selectedClip.value = null
    }
    ElMessage.success(`时间轴 v${version.version} 已删除`)
  } catch (error: any) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error?.response?.data?.message || error?.response?.data?.detail?.message || '删除版本失败')
    }
  }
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
        <el-button @click="previewSource = 'timeline'">时间轴预览</el-button>
        <el-button @click="previewSource = 'render'" :disabled="!renderedPreviewUrl">成片预览</el-button>
        <el-button :loading="mediaLoading" @click="openMedia">素材库 / 查看视频</el-button>
        <el-button @click="autoFill">按生成结果装配</el-button>
        <el-button @click="openVersions">版本历史</el-button>
        <el-button type="primary" @click="save">保存为新版本</el-button>
      </div>
    </div>

    <div class="editor-layout">
      <div class="panel preview">
        <div class="monitor">
          <video
            v-if="previewIsVideo && previewUrl"
            ref="previewVideo"
            :src="previewUrl"
            controls
            playsinline
            preload="auto"
            @play="handlePreviewPlay"
            @pause="handlePreviewPause"
            @timeupdate="syncPlayheadFromPreview"
            @loadedmetadata="handlePreviewMetadata"
            @canplay="handlePreviewMetadata"
            @error="handlePreviewError"
            @ended="resetPreview"
          />
          <img v-else-if="previewUrl && (previewSource !== 'media' || selectedMedia?.media_type === 'image')" :src="previewUrl" alt="preview" />
          <audio v-else-if="previewUrl && previewSource === 'media'" :src="previewUrl" controls />
          <div v-else class="muted">暂无画面</div>
          <video v-if="previewSource === 'timeline' && nextVideoUrl" :src="nextVideoUrl" preload="auto" muted playsinline class="video-preload" aria-hidden="true" />
          <div v-if="previewSource === 'timeline' && activeSubtitle" class="subtitle">{{ activeSubtitle.text_content }}</div>
        </div>
        <div class="transport">
          <el-button size="small" @click="togglePlay">{{ playing ? '暂停' : '播放' }}</el-button>
          <el-slider v-model="playhead" :max="totalMs" :show-tooltip="false" @change="seekPreview" style="flex: 1; margin: 0 12px" />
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
              {{ selectedClip.clip.clip_id ? `素材 #${selectedClip.clip.clip_id}` : (selectedClip.clip.asset_url || '无') }}
            </el-descriptions-item>
          </el-descriptions>
          <div style="margin-top: 12px; display: flex; flex-wrap: wrap; gap: 8px">
            <el-button size="small" @click="openEdit">编辑属性</el-button>
            <el-button size="small" :disabled="selectedClip.track.type !== 'video'" @click="splitClip">分割</el-button>
            <el-button size="small" @click="moveClip(selectedClip.clip, -1)">左移</el-button>
            <el-button size="small" @click="moveClip(selectedClip.clip, 1)">右移</el-button>
            <el-button size="small" @click="openMedia">从素材库替换</el-button>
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
        <div class="track-lane" @dragover.prevent @drop.prevent="dropMedia(track, $event)">
          <div
            v-for="(clip, i) in track.clips || []"
            :key="clip.id || i"
            class="track-clip"
            :draggable="!track.locked"
            :class="{ subtitle: track.type === 'subtitle', active: selectedClip?.clip === clip }"
            :style="{ width: Math.max(36, clip.duration_ms / 40) + 'px', marginLeft: clipGapBefore(track, Number(i)) / 40 + 'px' }"
            @dragstart="startDragTimeline(track, clip, $event)"
            @dragend="draggedTimelineClip = null"
            @dragover.prevent
            @drop.stop.prevent="dropTimelineClip(track, clip, $event)"
            @click="selectClip(track, clip)"
          >
            <video v-if="track.type === 'video' && clipKind(clip) === '视频'" class="clip-thumb" :src="clip.asset_url" muted autoplay loop playsinline preload="metadata" />
            <img v-else-if="track.type === 'video' && clip.asset_url" class="clip-thumb" :src="clip.asset_url" alt="" />
            <div>{{ track.type === 'subtitle' ? (clip.text_content || '字幕').slice(0, 12) : track.type === 'video' ? `${clipKind(clip)} ${Number(i) + 1}` : `配音 ${Number(i) + 1}` }}</div>
            <div class="muted" style="font-size: 10px">{{ fmt(clip.duration_ms) }}</div>
          </div>
          <div v-if="!(track.clips || []).length" class="muted" style="font-size: 12px; padding: 12px">
            空轨道
          </div>
        </div>
      </div>
      <div v-if="!tracks.length" class="empty">暂无时间轴。先在“生成视频”页面生成镜头视频，再按生成结果装配时间轴。</div>
    </div>

    <el-dialog v-model="editVisible" title="编辑片段" width="420px">
      <el-form label-position="top">
        <el-form-item label="时长（毫秒）">
          <el-input-number v-model="editForm.duration_ms" :min="500" :max="60000" :step="500" style="width: 100%" />
        </el-form-item>
        <el-form-item v-if="selectedClip?.track?.type !== 'subtitle'" label="素材地址">
          <el-input v-model="editForm.asset_url" placeholder="/files/... 或 https://..." />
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
        <div style="display: flex; gap: 8px">
          <el-button size="small" link type="primary" @click="switchVersion(v)">载入</el-button>
          <el-button size="small" link type="danger" :disabled="versions.length <= 1" @click="deleteVersion(v)">删除</el-button>
        </div>
      </div>
    </el-drawer>

    <el-drawer v-model="mediaVisible" title="素材库 · 拖入时间轴即可添加或替换" size="min(520px, 92vw)" :modal="false" :lock-scroll="false" :append-to-body="true">
      <el-alert type="info" :closable="false" style="margin-bottom: 12px" title="图片/视频可拖到视频轨；音频可拖到配音轨或 BGM 轨；带音轨的视频也可放入配音轨。选择一个素材后，可替换当前选中的片段。删除素材会移除本项目各时间轴版本中的引用。" />
      <div v-if="mediaItems.some((item) => item.clip_id || String(item.id).startsWith('timeline-') || item.stored_path)" class="media-bulk-toolbar">
        <el-checkbox :model-value="selectedMediaIds.length === mediaItems.filter((item) => item.clip_id || String(item.id).startsWith('timeline-') || item.stored_path).length" @change="toggleAllMediaSelection(Boolean($event))">全选</el-checkbox>
        <el-button type="danger" size="small" :disabled="!selectedMediaIds.length" :loading="bulkDeletingMedia" @click="deleteSelectedMedia">删除所选（{{ selectedMediaIds.length }}）</el-button>
      </div>
      <div v-if="!mediaItems.length" class="empty">项目暂无已生成的图片、视频或配音素材。</div>
      <div class="media-grid">
        <div v-for="item in mediaItems" :key="item.id" class="media-card" draggable="true" @dragstart="startDragMedia(item, $event)" @dragend="draggedTimelineClip = null">
          <el-checkbox v-if="item.clip_id || String(item.id).startsWith('timeline-') || item.stored_path" v-model="selectedMediaIds" :value="item.id" class="media-select" @click.stop />
          <video v-if="isVideoMedia(item)" :src="item.media_url" muted autoplay loop playsinline preload="metadata" @click="previewMedia(item)" />
          <img v-else-if="item.media_type === 'image'" :src="item.media_url" alt="素材预览" @click="previewMedia(item)" />
          <div v-else class="audio-card" @click="previewMedia(item)">♫ 配音素材</div>
          <div class="media-card-foot">
            <span>{{ item.label }}</span>
            <div class="media-actions">
              <el-button size="small" link type="primary" @click="previewMedia(item)">查看</el-button>
              <el-button v-if="selectedClip && selectedClip.track.type !== 'subtitle' && (selectedClip.track.type === 'video' ? item.media_type === 'image' || isVideoMedia(item) : item.track_type === 'voice' || item.media_type === 'audio' || isVideoMedia(item))" size="small" link type="success" @click="selectedClip.clip.asset_url = item.media_url; selectedClip.clip.clip_id = item.clip_id || null; selectedClip.clip.params = { ...(selectedClip.clip.params || {}), media_type: item.media_type }; previewSource = 'timeline'; ElMessage.success('已替换选中片段，保存时间轴后生效')">替换选中</el-button>
              <el-button v-if="item.clip_id || String(item.id).startsWith('timeline-') || item.stored_path" size="small" link type="danger" @click="deleteLibraryMedia(item)">删除</el-button>
            </div>
          </div>
        </div>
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
.monitor img,
.monitor video {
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
.video-preload { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
.clip-thumb { display: block; width: 100%; height: 36px; margin-bottom: 4px; border-radius: 4px; object-fit: cover; background: #0f172a; }
.version-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 0;
  border-bottom: 1px dashed var(--line);
}
.media-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.media-card { position: relative; min-width: 0; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; cursor: grab; }
.media-card img, .media-card video { width: 100%; height: 128px; object-fit: cover; display: block; background: #0f172a; cursor: pointer; }
.audio-card { height: 128px; display: grid; place-items: center; color: var(--brand); background: var(--surface-soft); cursor: pointer; }
.media-card-foot { padding: 6px 8px; display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 12px; }
.media-card-foot span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.media-actions { display: flex; flex: 0 0 auto; align-items: center; gap: 4px; }
.media-bulk-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; padding: 10px; border: 1px solid var(--line); border-radius: 8px; }
.media-select { position: absolute; z-index: 1; margin: 6px; padding: 3px 5px; border-radius: 4px; background: rgba(7, 16, 35, .82); }
@media (max-width: 900px) { .editor-layout { grid-template-columns: 1fr; } }
</style>
