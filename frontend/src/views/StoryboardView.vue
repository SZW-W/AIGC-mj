<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { assetApi, generationApi, scriptApi, storyboardApi, syncApi } from '@/api'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => Number(route.params.id))

const loading = ref(false)
const scriptId = ref<number | null>(null)
const episodes = ref<any[]>([])
const episodeId = ref<number | null>(null)
const boards = ref<any[]>([])
const storyboard = ref<any>(null)
const clipsByShot = ref<Record<number, any>>({})
const selected = ref<number[]>([])
const assets = ref<any[]>([])
const generating = ref(false)

const editVisible = ref(false)
const editShot = ref<any>(null)
const editForm = reactive({ duration_sec: 5, shot_size: '中景', camera_move: '固定', action: '', dialogue: '' })

const bindVisible = ref(false)
const bindRole = ref('lead')

async function load() {
  loading.value = true
  try {
    const { data: scripts } = await scriptApi.list(projectId.value)
    if (scripts.length) {
      scriptId.value = scripts[0].id
      const { data: detail } = await scriptApi.get(scripts[0].id)
      episodes.value = detail.episodes || []
      if (!episodeId.value && episodes.value.length) episodeId.value = episodes.value[0].id
    }
    const { data: boardList } = await storyboardApi.list(projectId.value)
    boards.value = boardList
    if (boards.value.length && !storyboard.value) {
      await openBoard(boards.value[0].id)
    } else if (storyboard.value) {
      const { data } = await storyboardApi.get(storyboard.value.id)
      storyboard.value = data
    }
    const { data: clips } = await generationApi.clips(projectId.value)
    const map: Record<number, any> = {}
    for (const c of clips) {
      if (!map[c.shot_id] || c.version > map[c.shot_id].version) map[c.shot_id] = c
    }
    clipsByShot.value = map
    assets.value = (await assetApi.list(projectId.value)).data
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function openBoard(id: number) {
  const { data } = await storyboardApi.get(id)
  storyboard.value = data
}

async function generate() {
  if (!scriptId.value) {
    ElMessage.warning('请先在剧本页生成剧本')
    return
  }
  generating.value = true
  try {
    const { data } = await storyboardApi.generate({ script_id: scriptId.value, episode_id: episodeId.value })
    ElMessage.success(`已生成 ${data.total_shots} 个镜头`)
    storyboard.value = null
    await load()
    if (boards.value.length) await openBoard(boards.value[0].id)
  } finally {
    generating.value = false
  }
}

function toggleSelect(id: number) {
  if (selected.value.includes(id)) selected.value = selected.value.filter((x) => x !== id)
  else selected.value.push(id)
}

function openEdit(shot: any) {
  editShot.value = shot
  editForm.duration_sec = Number(shot.duration_sec)
  editForm.shot_size = shot.shot_size
  editForm.camera_move = shot.camera_move
  editForm.action = shot.action
  editForm.dialogue = shot.dialogue
  editVisible.value = true
}

async function saveShot() {
  await storyboardApi.updateShot(editShot.value.id, editForm)
  ElMessage.success('镜头已更新，提示词已重算')
  editVisible.value = false
  await load()
}

async function pinShot(shot: any, locked: boolean) {
  await storyboardApi.pin(shot.id, locked)
  ElMessage.success(locked ? '已钉住，不再随资产更新' : '已取消钉住')
  await load()
}

async function openBind(shot: any) {
  editShot.value = shot
  bindVisible.value = true
}

async function addBinding(asset: any) {
  await storyboardApi.addBinding(editShot.value.id, { asset_id: asset.id, role: bindRole.value })
  ElMessage.success('已绑定')
  await load()
}

async function removeBinding(shot: any, binding: any) {
  await storyboardApi.removeBinding(shot.id, binding.id)
  await load()
}

async function generateSelected() {
  const ids = selected.value.length ? selected.value : (storyboard.value?.shots || []).map((s: any) => s.id)
  const unbound = (storyboard.value?.shots || []).filter((s: any) => ids.includes(s.id) && !s.bindings?.length)
  if (unbound.length) {
    ElMessage.warning(`有 ${unbound.length} 个镜头未绑定资产，无法入队`)
    return
  }
  const { data } = await generationApi.createJobs({ project_id: projectId.value, shot_ids: ids })
  ElMessage.success(`已提交 ${data.queued} 个生成任务`)
  router.push(`/projects/${projectId.value}/tasks`)
}

async function syncDirty() {
  const preview = await syncApi.preview({ project_id: projectId.value, trigger_type: 'style', trigger_id: 0 })
  ElMessage.info(`当前影响 ${preview.data.affected_shot_count} 个镜头，预计 ${preview.data.estimated_minutes} 分钟`)
}

const currentBoard = computed(() => storyboard.value)
const shots = computed(() => storyboard.value?.shots || [])
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">故事板 · 分镜</h2>
        <div class="page-sub">这里负责镜头拆分、画面提示词和资产绑定；缩略图是分镜参考画面，不是生成视频。视频与配音请进入独立的生成视频页面处理。</div>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-select v-model="episodeId" placeholder="选择集" style="width: 200px">
          <el-option v-for="ep in episodes" :key="ep.id" :label="`第${ep.episode_no}集 ${ep.title}`" :value="ep.id" />
        </el-select>
        <el-button type="primary" :loading="generating" @click="generate">生成分镜</el-button>
        <el-button :disabled="!shots.length" @click="generateSelected">生成选中 / 全部</el-button>
        <el-button type="success" :disabled="!shots.length" @click="router.push(`/projects/${projectId}/video-generation`)">进入视频生成</el-button>
      </div>
    </div>

    <div class="toolbar">
      <el-select
        :model-value="storyboard?.id"
        placeholder="切换故事板"
        style="width: 240px"
        @change="(v: any) => openBoard(v)"
      >
        <el-option v-for="b in boards" :key="b.id" :label="`${b.episode?.title || '第' + b.episode_id + '集'} · v${b.version} · ${b.shot_count} 镜头`" :value="b.id" />
      </el-select>
      <el-tag v-if="currentBoard" type="info">版本 v{{ currentBoard.version }} · {{ shots.length }} 镜头</el-tag>
      <el-tag v-if="selected.length" type="success">已选 {{ selected.length }}</el-tag>
      <div style="flex: 1"></div>
      <el-button size="small" @click="syncDirty">同步影响预览</el-button>
      <el-button size="small" @click="router.push(`/projects/${projectId}/editor`)">去时间轴</el-button>
    </div>

    <div v-if="!shots.length" class="panel empty">
      当前集还没有分镜。默认每集 20-60 个镜头，点击右上角「生成分镜」。
    </div>

    <div v-else class="shot-grid">
      <div v-for="shot in shots" :key="shot.id" class="shot-card" :class="{ picked: selected.includes(shot.id) }">
        <div class="thumb" @click="toggleSelect(shot.id)">
          <img v-if="clipsByShot[shot.id]" :src="clipsByShot[shot.id].media_url" alt="shot" />
          <span v-else>SHOT {{ shot.shot_no }} · {{ shot.shot_size }}</span>
          <div class="shot-no">#{{ shot.shot_no }}</div>
          <div v-if="shot.dirty" class="dirty-flag">待同步</div>
        </div>
        <div class="shot-body">
          <div class="shot-meta">
            <span>{{ shot.shot_size }} / {{ shot.camera_move }}</span>
            <span>{{ Number(shot.duration_sec).toFixed(0) }}s</span>
            <el-tag size="small" :type="shot.status === 'done' ? 'success' : shot.status === 'ready' ? 'primary' : 'info'">
              {{ shot.status }}
            </el-tag>
          </div>
          <div class="shot-action">{{ shot.action }}</div>
          <div class="shot-dialogue" v-if="shot.dialogue">🎙 {{ shot.dialogue }}</div>
          <div class="bindings">
            <el-tag
              v-for="b in shot.bindings"
              :key="b.id"
              size="small"
              :type="b.locked ? 'warning' : 'info'"
              closable
              @close="removeBinding(shot, b)"
            >
              {{ b.asset?.name || b.asset_id }} · {{ b.role }}
            </el-tag>
            <el-button size="small" text type="primary" @click="openBind(shot)">+ 绑定</el-button>
          </div>
          <div class="shot-ops">
            <el-button size="small" link type="primary" @click="openEdit(shot)">编辑</el-button>
            <el-button size="small" link @click="pinShot(shot, !shot.bindings?.[0]?.locked)">
              {{ shot.bindings?.[0]?.locked ? '取消钉住' : '钉住' }}
            </el-button>
            <el-button size="small" link type="success" @click="toggleSelect(shot.id)">选择</el-button>
          </div>
        </div>
      </div>
    </div>

    <el-dialog v-model="editVisible" title="编辑镜头" width="520px">
      <el-form label-position="top">
        <el-row :gutter="10">
          <el-col :span="8"><el-form-item label="时长(秒)"><el-input-number v-model="editForm.duration_sec" :min="1" :max="15" style="width: 100%" /></el-form-item></el-col>
          <el-col :span="8">
            <el-form-item label="景别">
              <el-select v-model="editForm.shot_size" style="width: 100%">
                <el-option v-for="s in ['特写','近景','中景','全景','远景']" :key="s" :label="s" :value="s" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="运镜">
              <el-select v-model="editForm.camera_move" style="width: 100%">
                <el-option v-for="s in ['固定','推镜','拉镜','跟拍','摇镜']" :key="s" :label="s" :value="s" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="动作 / 画面"><el-input v-model="editForm.action" type="textarea" :rows="3" /></el-form-item>
        <el-form-item label="台词"><el-input v-model="editForm.dialogue" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" @click="saveShot">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="bindVisible" title="绑定资产" width="640px">
      <el-radio-group v-model="bindRole" style="margin-bottom: 12px">
        <el-radio-button value="lead">主角 lead</el-radio-button>
        <el-radio-button value="support">配角 support</el-radio-button>
        <el-radio-button value="scene">场景 scene</el-radio-button>
        <el-radio-button value="prop">道具 prop</el-radio-button>
        <el-radio-button value="costume">服装 costume</el-radio-button>
        <el-radio-button value="voice">音色 voice</el-radio-button>
      </el-radio-group>
      <el-table :data="assets" height="320" size="small" border>
        <el-table-column prop="type" label="类型" width="100" />
        <el-table-column prop="name" label="名称" />
        <el-table-column prop="version_no" label="版本" width="80" />
        <el-table-column label="操作" width="90">
          <template #default="{ row }">
            <el-button size="small" type="primary" link @click="addBinding(row)">绑定</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<style scoped>
.shot-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 14px;
}
.shot-card {
  border: 1px solid var(--panel-border, rgba(61, 214, 198, 0.18));
  border-radius: 12px;
  overflow: hidden;
  background: var(--panel-bg, rgba(12, 20, 40, 0.55));
  backdrop-filter: blur(14px) saturate(160%);
  -webkit-backdrop-filter: blur(14px) saturate(160%);
  transition: border-color .2s, transform .18s, box-shadow .2s;
}
.shot-card:hover {
  border-color: var(--panel-border-bright, rgba(61, 214, 198, 0.38));
  transform: translateY(-2px);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
}
.shot-card.picked {
  outline: 2px solid var(--brand);
}
.thumb {
  position: relative;
  height: 150px;
  background: linear-gradient(135deg, #0d1a32, #16264a);
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--text-2, #9fb6d8);
  font-size: 12px;
  cursor: pointer;
  overflow: hidden;
}
.thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.placeholder-flag {
  position: absolute;
  left: 8px;
  bottom: 8px;
  background: rgba(255, 185, 74, 0.85);
  color: #2a1a00;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 10px;
}
.shot-no {
  position: absolute;
  left: 8px;
  top: 8px;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 10px;
}
.dirty-flag {
  position: absolute;
  right: 8px;
  top: 8px;
  background: #e6a23c;
  color: #fff;
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 10px;
}
.shot-body {
  padding: 10px 12px 12px;
}
.shot-meta {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 12px;
  color: var(--text-2, #9fb6d8);
  margin-bottom: 6px;
}
.shot-action {
  font-size: 12px;
  line-height: 1.6;
  max-height: 58px;
  overflow: hidden;
  color: var(--text, #e8f4ff);
}
.shot-dialogue {
  font-size: 12px;
  color: #ffd978;
  margin-top: 6px;
}
.bindings {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 8px;
}
.shot-ops {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  align-items: center;
  border-top: 1px dashed var(--panel-border, rgba(61, 214, 198, 0.18));
  margin-top: 8px;
  padding: 8px 2px 2px;
}
.shot-ops :deep(.el-button) {
  margin-left: 0;
  min-height: 28px;
}
@media (max-width: 520px) {
  .shot-ops { gap: 4px; }
  .shot-ops :deep(.el-button) { padding-inline: 4px; }
}
.media-preview { margin-top: 8px; }
.media-preview video { display: block; width: 100%; max-height: 220px; border-radius: 6px; background: #000; }
.media-preview audio { display: block; width: 100%; }
</style>
