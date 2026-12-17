<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { scriptApi } from '@/api'
import { streamScriptGenerate } from '@/api/sse'
import { useProjectStore } from '@/stores/project'

const route = useRoute()
const router = useRouter()
const store = useProjectStore()
const projectId = computed(() => Number(route.params.id))

const loading = ref(false)
const script = ref<any>(null)
const versions = ref<any[]>([])
const scriptRevisions = ref<any[]>([])
const activeEpisodeId = ref<number | null>(null)
const activeSceneId = ref<number | null>(null)
const saving = ref(false)
const parsing = ref(false)

const genVisible = ref(false)
const inspiration = ref('')
const novelText = ref('')
const novelName = ref('')
const generating = ref(false)
const streamText = ref('')

const editing = reactive({ location: '', time_of_day: '', description: '', dialoguesText: '', charactersText: '', propsText: '', costumesText: '' })

const activeEpisode = computed(() => script.value?.episodes?.find((e: any) => e.id === activeEpisodeId.value))
const activeScene = computed(() => activeEpisode.value?.scenes?.find((s: any) => s.id === activeSceneId.value))

function selectScene(scene: any) {
  activeSceneId.value = scene.id
  editing.location = scene.location || ''
  editing.time_of_day = scene.time_of_day || ''
  editing.description = scene.description || ''
  editing.charactersText = (scene.characters || []).join('、')
  editing.propsText = (scene.props || []).join('、')
  editing.costumesText = (scene.costumes || []).join('、')
  editing.dialoguesText = (scene.dialogues || []).map((d: any) => `${d.role}：${d.line}`).join('\n')
}

async function load() {
  loading.value = true
  try {
    const { data: list } = await scriptApi.list(projectId.value)
    versions.value = list
    if (!list.length) {
      script.value = null
      genVisible.value = true
      return
    }
    const { data } = await scriptApi.get(list[0].id)
    script.value = data
    const { data: revisions } = await scriptApi.versions(data.id)
    scriptRevisions.value = revisions
    if (!activeEpisodeId.value && data.episodes.length) {
      activeEpisodeId.value = data.episodes[0].id
      if (data.episodes[0].scenes.length) selectScene(data.episodes[0].scenes[0])
    }
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function onUpload(file: File) {
  const { data } = await scriptApi.upload(file)
  novelText.value = data.text
  novelName.value = data.filename
  ElMessage.success(`已解析 ${data.chars} 字`)
}

async function generate() {
  if (!inspiration.value.trim() && !novelText.value.trim()) {
    ElMessage.warning('请输入灵感或上传小说')
    return
  }
  generating.value = true
  streamText.value = ''
  try {
    await streamScriptGenerate(
      {
        project_id: projectId.value,
        inspiration: inspiration.value,
        novel_text: novelText.value,
        params: {
          episode_count: store.current?.episode_count || 3,
          aspect_ratio: store.current?.aspect_ratio || '9:16',
          style: store.current?.style_profile?.style || '国风漫剧',
          style_profile: store.current?.style_profile || {},
        },
      },
      {
        onChunk: (d) => (streamText.value += d.text),
        onNotice: (d) => ElMessage.warning(d.message),
        onDone: async (data) => {
          if (data.demo) ElMessage.warning('已使用演示生成内容；配置可用模型后可生成正式剧本')
          else ElMessage.success('剧本生成完成')
          activeEpisodeId.value = null
          activeSceneId.value = null
          await load()
          genVisible.value = false
        },
        onError: (d) => ElMessage.error(d.message),
      },
    )
  } catch (e: any) {
    ElMessage.error(e.message || '生成失败')
  } finally {
    generating.value = false
  }
}

function buildContentJson() {
  return {
    title: script.value.title,
    episodes: (script.value.episodes || []).map((ep: any) => ({
      episode_no: ep.episode_no,
      title: ep.title,
      synopsis: ep.synopsis,
      scenes: (ep.scenes || []).map((sc: any) => ({
        scene_no: sc.scene_no,
        location: sc.location,
        time_of_day: sc.time_of_day,
        description: sc.description,
        characters: sc.characters || [],
        props: sc.props || [],
        costumes: sc.costumes || [],
        dialogues: sc.dialogues || [],
      })),
    })),
  }
}

async function saveScene() {
  if (!activeScene.value) return
  saving.value = true
  try {
    const scene = activeScene.value
    scene.location = editing.location
    scene.time_of_day = editing.time_of_day
    scene.description = editing.description
    scene.characters = editing.charactersText.split(/[、,，\s]+/).filter(Boolean)
    scene.props = editing.propsText.split(/[、,，\s]+/).filter(Boolean)
    scene.costumes = editing.costumesText.split(/[、,，\s]+/).filter(Boolean)
    scene.dialogues = editing.dialoguesText
      .split('\n')
      .filter(Boolean)
      .map((line) => {
        const idx = line.indexOf('：')
        return idx > -1 ? { role: line.slice(0, idx), line: line.slice(idx + 1) } : { role: '', line }
      })
    await scriptApi.update(script.value.id, { content_json: buildContentJson() })
    ElMessage.success('已保存并生成新剧本版本')
    await load()
  } finally {
    saving.value = false
  }
}

async function parse() {
  if (!script.value || parsing.value) return
  parsing.value = true
  try {
    const { data } = await scriptApi.parse(script.value.id)
    ElMessage.success(`解析出 ${data.total} 个实体，低置信 ${data.low_confidence} 个`)
    router.push(`/projects/${projectId.value}/assets`)
  } catch (error: any) {
    const message = error?.response?.data?.message || error?.response?.data?.detail?.message
    ElMessage.error(message || '实体解析失败，请检查剧本内容后重试')
  } finally {
    parsing.value = false
  }
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">剧本工坊</h2>
        <div class="page-sub">
          版本 v{{ script?.version || '-' }} · 来源 {{ script?.source_type === 'novel' ? '小说改编' : '灵感生成' }}
        </div>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-button type="success" @click="genVisible = !genVisible">{{ genVisible ? '收起 AI 生成' : 'AI 生成剧本' }}</el-button>
        <el-button type="primary" :disabled="!script || parsing" :loading="parsing" @click="parse">解析实体 → 资产</el-button>
      </div>
    </div>

    <div class="panel" v-if="genVisible">
      <el-tabs>
        <el-tab-pane label="一句话灵感">
          <el-input v-model="inspiration" type="textarea" :rows="3" placeholder="输入灵感…" />
        </el-tab-pane>
        <el-tab-pane label="上传小说">
          <el-upload :auto-upload="false" :show-file-list="false" accept=".txt,.md,.docx" :on-change="(f: any) => onUpload(f.raw)">
            <el-button>选择 TXT / MD / DOCX</el-button>
          </el-upload>
          <div v-if="novelName" class="muted" style="margin-top: 8px">{{ novelName }} · {{ novelText.length }} 字</div>
        </el-tab-pane>
      </el-tabs>
      <div style="margin-top: 10px">
        <el-button type="primary" :loading="generating" :disabled="!inspiration.trim() && !novelText.trim()" @click="generate">开始 AI 生成</el-button>
        <span class="muted" style="margin-left: 10px">生成结果会保存为新版本；可输入灵感或上传小说。</span>
      </div>
      <div v-if="generating || streamText" class="stream-box" style="margin-top: 12px">{{ streamText }}<span v-if="generating">▋</span></div>
    </div>

    <div v-if="script" class="script-layout">
      <div class="panel col episodes">
        <h4>分集（{{ script.episodes.length }}）</h4>
        <div
          v-for="ep in script.episodes"
          :key="ep.id"
          class="list-item"
          :class="{ active: ep.id === activeEpisodeId }"
          @click="activeEpisodeId = ep.id; ep.scenes?.length && selectScene(ep.scenes[0])"
        >
          <div style="font-weight: 600">第{{ ep.episode_no }}集</div>
          <div class="muted" style="font-size: 12px">{{ ep.title }}</div>
        </div>
        <div v-if="!script.episodes.length" class="muted">暂无分集</div>
      </div>

      <div class="panel col scenes">
        <h4>分场（{{ activeEpisode?.scenes?.length || 0 }}）</h4>
        <div
          v-for="sc in activeEpisode?.scenes || []"
          :key="sc.id"
          class="list-item"
          :class="{ active: sc.id === activeSceneId }"
          @click="selectScene(sc)"
        >
          <div>第{{ sc.scene_no }}场 · {{ sc.location }}</div>
          <div class="muted" style="font-size: 12px">{{ sc.time_of_day }}</div>
        </div>
        <div v-if="!activeEpisode?.scenes?.length" class="muted">该集暂无分场</div>
      </div>

      <div class="panel col detail">
        <template v-if="activeScene">
          <div class="toolbar">
            <h4 style="margin: 0">第{{ activeScene.scene_no }}场</h4>
            <el-tag size="small" type="info">来源：{{ activeScene.source_ref || 'script' }}</el-tag>
            <div style="flex: 1"></div>
            <el-button size="small" type="primary" :loading="saving" @click="saveScene">保存新版本</el-button>
          </div>
          <el-form label-position="top">
            <el-row :gutter="12">
              <el-col :span="12"><el-form-item label="地点"><el-input v-model="editing.location" /></el-form-item></el-col>
              <el-col :span="12"><el-form-item label="时间"><el-input v-model="editing.time_of_day" /></el-form-item></el-col>
            </el-row>
            <el-form-item label="场景 / 动作描述">
              <el-input v-model="editing.description" type="textarea" :rows="4" />
            </el-form-item>
            <el-row :gutter="12">
              <el-col :span="8"><el-form-item label="人物（、分隔）"><el-input v-model="editing.charactersText" /></el-form-item></el-col>
              <el-col :span="8"><el-form-item label="道具"><el-input v-model="editing.propsText" /></el-form-item></el-col>
              <el-col :span="8"><el-form-item label="服装"><el-input v-model="editing.costumesText" /></el-form-item></el-col>
            </el-row>
            <el-form-item label="台词（每行：角色：台词）">
              <el-input v-model="editing.dialoguesText" type="textarea" :rows="5" />
            </el-form-item>
          </el-form>
        </template>
        <div v-else class="empty">选择左侧分场开始编辑</div>
      </div>
    </div>
    <div v-else-if="!loading" class="panel empty">
      <p>该项目还没有剧本。</p>
      <el-button type="primary" @click="genVisible = true">生成第一版剧本</el-button>
    </div>

    <div v-if="versions.length > 1" class="panel">
      <h4>历史版本</h4>
      <el-table :data="versions" size="small" border>
        <el-table-column prop="version" label="版本" width="80" />
        <el-table-column prop="title" label="标题" />
        <el-table-column prop="updated_at" label="更新时间" width="180" />
        <el-table-column label="操作" width="120">
          <template #default="{ row }">
            <el-button size="small" link type="primary" @click="scriptApi.get(row.id).then(r => { script = r.data; activeSceneId = null })">查看</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
    <div v-if="scriptRevisions.length" class="panel">
      <h4>编辑前快照</h4>
      <el-collapse>
        <el-collapse-item v-for="revision in scriptRevisions" :key="revision.id" :name="revision.id">
          <template #title>v{{ revision.version }} · {{ revision.title || '未命名剧本' }} · {{ revision.created_at }}</template>
          <pre style="max-height: 360px; overflow: auto; white-space: pre-wrap">{{ JSON.stringify(revision.content_json, null, 2) }}</pre>
        </el-collapse-item>
      </el-collapse>
    </div>
  </div>
</template>

<style scoped>
.script-layout {
  display: grid;
  grid-template-columns: 200px 240px 1fr;
  gap: 14px;
  align-items: start;
}
.col {
  max-height: calc(100vh - 220px);
  overflow: auto;
}
.col h4 {
  margin: 0 0 12px;
}
.list-item {
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  border: 1px solid transparent;
  color: var(--text-2, #9fb6d8);
  transition: background .15s, border-color .15s, color .15s;
}
.list-item:hover {
  background: rgba(61, 214, 198, 0.10);
  color: var(--text, #e8f4ff);
}
.list-item.active {
  background: linear-gradient(135deg, rgba(61, 214, 198, 0.22), rgba(183, 110, 240, 0.14));
  border-color: var(--panel-border-bright, rgba(61, 214, 198, 0.38));
  color: var(--brand, #3dd6c6);
  font-weight: 600;
  box-shadow: 0 0 14px rgba(61, 214, 198, 0.15), inset 0 1px 0 rgba(255, 255, 255, 0.06);
}
.list-item.active .sub,
.list-item .sub {
  color: var(--muted, #5d6f8d);
}
.list-item.active .sub { color: rgba(61, 214, 198, 0.75); }
.detail {
  min-height: 420px;
}
@media (max-width: 1280px) {
  .script-layout {
    grid-template-columns: 160px 190px 1fr;
  }
}
</style>
