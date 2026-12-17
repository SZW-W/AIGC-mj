<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { generationApi, projectApi, scriptApi, storyboardApi, syncApi } from '@/api'
import { streamScriptGenerate } from '@/api/sse'
import { useProjectStore } from '@/stores/project'

const route = useRoute()
const router = useRouter()
const store = useProjectStore()
const projectId = computed(() => Number(route.params.id))

const overview = ref<any>(null)
const loading = ref(false)
const generating = ref(false)
const streamText = ref('')
const inspiration = ref('')
const scriptId = ref<number | null>(null)
const episodes = ref<any[]>([])
const drafts = ref<any[]>([])
const activeStep = ref(0)
const selectedEpisodeId = ref<number | null>(null)
const shotTotal = ref(0)
const jobStats = ref<any>({})
// 新建项目带入的预填内容：只填充、不自动调用模型（避免未经确认的扣费）
const prefilled = ref(false)
async function load() {
  loading.value = true
  try {
    const { data } = await projectApi.overview(projectId.value)
    overview.value = data
    if (data.script) {
      scriptId.value = data.script.id
      const s = await scriptApi.get(data.script.id)
      episodes.value = s.data.episodes || []
      if (!selectedEpisodeId.value && episodes.value.length) {
        selectedEpisodeId.value = episodes.value[0].id
      }
    }
    drafts.value = (await scriptApi.drafts(projectId.value)).data
    shotTotal.value = data.counts?.shots || 0
    jobStats.value = data.jobs || {}
    computeStep()
  } finally {
    loading.value = false
  }
}

function computeStep() {
  const c = overview.value?.counts || {}
  if (!c.episodes) activeStep.value = 0
  else if (!c.assets) activeStep.value = 1
  else if (!c.shots) activeStep.value = 2
  else if (!c.clips) activeStep.value = 3
  else if (!overview.value?.timeline_id) activeStep.value = 4
  else activeStep.value = 5
}

// 步骤卡片状态：已完成的暗淡、进行中的高亮、未到的弱化
function stepState(i: number): 'done' | 'active' | 'wait' {
  if (i < activeStep.value) return 'done'
  if (i === activeStep.value) return 'active'
  return 'wait'
}
function stepLabel(i: number) {
  const s = stepState(i)
  return s === 'done' ? '已完成' : s === 'active' ? '进行中' : '待执行'
}

// 新建项目跳转过来时：仅预填创作内容，由用户手动点击才开始生成（产生模型费用）
// 注意：PipelineView 初次挂载会被 ProjectLayout 的 loading 切换卸载重建，所以这里只读不消费
function prefillFromNewProject() {
  const pendingInspiration = store.pendingInspiration
  if (pendingInspiration && pendingInspiration.projectId === projectId.value && !inspiration.value) {
    inspiration.value = pendingInspiration.text
    prefilled.value = true
  }
}

async function generate(insp: string, novel = '') {
  if (!insp.trim() && !novel.trim()) {
    ElMessage.warning('请输入灵感或上传小说')
    return
  }
  // 用户已手动确认生成，清除新建项目带入的预填内容
  store.pendingInspiration = null
  generating.value = true
  streamText.value = ''
  try {
    await streamScriptGenerate(
      {
        project_id: projectId.value,
        inspiration: insp,
        novel_text: novel,
        params: {
          episode_count: store.current?.episode_count || 3,
          aspect_ratio: store.current?.aspect_ratio || '9:16',
          style: store.current?.style_profile?.style || '国风漫剧',
          style_profile: store.current?.style_profile || {},
        },
      },
      {
        onChunk: (data) => {
          streamText.value += data.text
        },
        onNotice: (data) => ElMessage.warning(data.message),
        onDone: async (data) => {
          scriptId.value = data.script_id
          if (data.demo) ElMessage.warning('已使用演示生成内容；配置可用模型后可生成正式剧本')
          else ElMessage.success('剧本生成完成')
          await load()
          streamText.value += '\n\n[生成完成]'
        },
        onError: (data) => ElMessage.error(data.message),
      },
    )
  } catch (e: any) {
    ElMessage.error(e.message || '生成失败')
  } finally {
    generating.value = false
    router.replace({ query: {} })
  }
}

async function parseEntities() {
  if (!scriptId.value) return
  const { data } = await scriptApi.parse(scriptId.value)
  drafts.value = data.items
  ElMessage.success(`解析出 ${data.total} 个实体，其中低置信 ${data.low_confidence} 个`)
  await load()
}

async function confirmDrafts() {
  await scriptApi.confirmBatch(projectId.value)
  ElMessage.success('已批量确认实体并生成资产')
  const preview = await syncApi.preview({ project_id: projectId.value, trigger_type: 'style', trigger_id: 0 })
  ElMessage.info(`当前项目影响镜头：${preview.data.affected_shot_count}`)
  await load()
}

async function genStoryboard() {
  if (!scriptId.value) return
  const { data } = await storyboardApi.generate({
    script_id: scriptId.value,
    episode_id: selectedEpisodeId.value,
  })
  ElMessage.success(`已生成 ${data.total_shots} 个镜头`)
  await load()
}

async function batchGenerate() {
  if (!selectedEpisodeId.value) {
    ElMessage.warning('请先选择集数')
    return
  }
  const { data } = await storyboardApi.shots({
    project_id: projectId.value,
    episode_id: selectedEpisodeId.value,
    page_size: 500,
  })
  const ready = (data.items || []).filter((s: any) => s.status !== 'done' && s.bindings?.length)
  if (!ready.length) {
    ElMessage.warning('本集没有可生成的镜头（需已绑定资产且未生成）')
    return
  }
  await ElMessageBox.confirm(`将提交 ${ready.length} 个镜头进入生成队列，是否继续？`, '批量生成')
  const res = await generationApi.createJobs({
    project_id: projectId.value,
    shot_ids: ready.map((s: any) => s.id),
  })
  ElMessage.success(`已入队 ${res.data.queued} 个任务`)
  router.push(`/projects/${projectId.value}/tasks`)
}

async function expandToCanvas() {
  await projectApi.update(projectId.value, { mode: 'canvas' })
  router.push(`/projects/${projectId.value}/canvas`)
}

onMounted(async () => {
  prefillFromNewProject()
  await load()
})
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">{{ store.current?.name }} · 流水线工作区</h2>
        <div class="page-sub">按步骤执行主流程，资产与分镜两处需人工确认</div>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-tag type="success" effect="plain">已保存</el-tag>
        <el-button @click="expandToCanvas">展开为画布</el-button>
        <el-button type="primary" @click="router.push(`/projects/${projectId}/export`)">导出</el-button>
      </div>
    </div>

    <el-steps :active="activeStep" finish-status="success" align-center style="margin-bottom: 20px">
      <el-step title="剧本" />
      <el-step title="资产" />
      <el-step title="分镜" />
      <el-step title="生成" />
      <el-step title="编辑" />
      <el-step title="导出" />
    </el-steps>

    <div class="panel">
      <template v-if="!scriptId">
        <h3 style="margin-top: 0">步骤 1 · 生成剧本（手动触发）</h3>
        <el-alert
          v-if="prefilled"
          style="margin-bottom: 12px"
          type="info"
          :closable="false"
          title="已为你填入新建项目时的创作内容。确认无误后，点击下方按钮才会调用模型开始生成。"
        />
        <el-alert
          style="margin-bottom: 12px"
          type="warning"
          :closable="false"
          title="费用提示：生成剧本会调用已配置的模型（按次计费）；未配置模型时使用免费演示生成器。生成前请确认灵感内容。"
        />
        <el-input
          v-model="inspiration"
          type="textarea"
          :rows="4"
          placeholder="输入一句话灵感，例如：少年剑客闯入宗门禁地，发现自己竟是三百年前剑冢的主人。"
        />
        <div style="margin-top: 12px">
          <el-button type="primary" :loading="generating" @click="generate(inspiration)">
            开始生成剧本
          </el-button>
          <el-button @click="router.push(`/projects/${projectId}/script`)">前往剧本页上传小说</el-button>
        </div>
        <div v-if="generating || streamText" class="stream-box" style="margin-top: 16px">
          {{ streamText || '正在连接模型…' }}<span v-if="generating" class="cursor">▋</span>
        </div>
      </template>

      <template v-else>
        <div class="step-grid">
          <div class="step-card" :class="stepState(0)">
            <div class="step-band"></div>
            <div class="step-head">
              <h3>1 · 剧本</h3>
              <span class="step-badge">{{ stepLabel(0) }}</span>
            </div>
            <p class="muted">{{ overview?.counts?.episodes }} 集 / {{ overview?.counts?.scenes }} 场</p>
            <div class="step-actions">
              <el-button size="small" @click="router.push(`/projects/${projectId}/script`)">查看与编辑剧本</el-button>
            </div>
          </div>
          <div class="step-card" :class="stepState(1)">
            <div class="step-band"></div>
            <div class="step-head">
              <h3>2 · 资产</h3>
              <span class="step-badge">{{ stepLabel(1) }}</span>
            </div>
            <p class="muted">{{ overview?.counts?.assets }} 个资产 · 待确认 {{ drafts.length }}</p>
            <div class="step-actions">
              <el-button size="small" type="primary" @click="parseEntities">解析实体</el-button>
              <el-button size="small" :disabled="!drafts.length" @click="confirmDrafts">批量确认</el-button>
              <el-button size="small" @click="router.push(`/projects/${projectId}/assets`)">资产库</el-button>
            </div>
          </div>
          <div class="step-card" :class="stepState(2)">
            <div class="step-band"></div>
            <div class="step-head">
              <h3>3 · 分镜</h3>
              <span class="step-badge">{{ stepLabel(2) }}</span>
            </div>
            <p class="muted">镜头总数 {{ shotTotal }}</p>
            <div class="step-actions">
              <el-select v-model="selectedEpisodeId" size="small" style="width: 150px" placeholder="选择集">
                <el-option v-for="ep in episodes" :key="ep.id" :label="`第${ep.episode_no}集 ${ep.title}`" :value="ep.id" />
              </el-select>
              <el-button size="small" type="primary" :disabled="!episodes.length" @click="genStoryboard">生成分镜</el-button>
              <el-button size="small" @click="router.push(`/projects/${projectId}/storyboard`)">故事板</el-button>
            </div>
          </div>
          <div class="step-card" :class="stepState(3)">
            <div class="step-band"></div>
            <div class="step-head">
              <h3>4 · 生成</h3>
              <span class="step-badge">{{ stepLabel(3) }}</span>
            </div>
            <p class="muted">任务 {{ jobStats.total || 0 }} · 成功 {{ jobStats.SUCCEEDED || 0 }} · 失败 {{ jobStats.FAILED || 0 }}</p>
            <div class="step-actions">
              <el-button size="small" type="primary" :disabled="!shotTotal" @click="batchGenerate">批量生成本集</el-button>
              <el-button size="small" @click="router.push(`/projects/${projectId}/tasks`)">任务中心</el-button>
            </div>
          </div>
          <div class="step-card" :class="stepState(4)">
            <div class="step-band"></div>
            <div class="step-head">
              <h3>5 · 编辑</h3>
              <span class="step-badge">{{ stepLabel(4) }}</span>
            </div>
            <p class="muted">片段 {{ overview?.counts?.clips }} · 多轨时间轴</p>
            <div class="step-actions">
              <el-button size="small" @click="router.push(`/projects/${projectId}/editor`)">进入非线性编辑</el-button>
            </div>
          </div>
          <div class="step-card" :class="stepState(5)">
            <div class="step-band"></div>
            <div class="step-head">
              <h3>6 · 导出</h3>
              <span class="step-badge">{{ stepLabel(5) }}</span>
            </div>
            <p class="muted">MP4 / 剪映草稿</p>
            <div class="step-actions">
              <el-button size="small" type="primary" @click="router.push(`/projects/${projectId}/export`)">去导出</el-button>
            </div>
          </div>
        </div>
        <div v-if="streamText" class="stream-box" style="margin-top: 16px">{{ streamText }}</div>
      </template>
    </div>

    <div class="panel">
      <div class="toolbar" style="margin: 0">
        <span class="muted">模型：{{ store.current?.style_profile?.style || '国风漫剧' }} · 画幅 {{ store.current?.aspect_ratio }} · 预计 {{ store.current?.episode_count }} 集</span>
        <div style="flex: 1"></div>
        <span class="muted">Dirty 镜头：{{ overview?.counts?.dirty_shots || 0 }}</span>
        <el-tag size="small" :type="(overview?.counts?.dirty_shots || 0) > 0 ? 'warning' : 'success'">
          {{ (overview?.counts?.dirty_shots || 0) > 0 ? '待同步' : '已同步' }}
        </el-tag>
      </div>
    </div>
  </div>
</template>

<style scoped>
.step-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 14px;
}
.step-card {
  position: relative;
  overflow: hidden;
  border: 1px solid var(--panel-border, rgba(61, 214, 198, 0.18));
  border-radius: 12px;
  padding: 14px 14px 14px;
  background: var(--panel-bg, rgba(12, 20, 40, 0.55));
  backdrop-filter: blur(14px) saturate(160%);
  -webkit-backdrop-filter: blur(14px) saturate(160%);
  transition: border-color .2s, transform .18s, box-shadow .2s, opacity .2s;
}
.step-card:hover {
  transform: translateY(-2px);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
}
/* 顶部渐变色带 */
.step-band {
  position: absolute;
  top: 0; left: 0; right: 0;
  height: 2px;
  background: linear-gradient(90deg, transparent, var(--brand, #3dd6c6), transparent);
  opacity: 0.45;
}
.step-card.done { opacity: 0.78; }
.step-card.done .step-band { background: linear-gradient(90deg, transparent, var(--success, #3dd68c), transparent); opacity: 0.7; }
.step-card.active {
  border-color: var(--panel-border-bright, rgba(61, 214, 198, 0.38));
  box-shadow: 0 0 22px rgba(61, 214, 198, 0.14), inset 0 1px 0 rgba(255, 255, 255, 0.05);
}
.step-card.active .step-band { opacity: 1; }
.step-card.wait { opacity: 0.62; }
.step-card.wait .step-band { opacity: 0.18; }

.step-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.step-card h3 {
  margin: 0;
  font-size: 15px;
  color: var(--text, #e8f4ff);
}
.step-badge {
  font-size: 10px;
  padding: 2px 8px;
  border-radius: 999px;
  white-space: nowrap;
  color: var(--text-2, #9fb6d8);
  background: rgba(20, 30, 55, 0.7);
  border: 1px solid var(--panel-border, rgba(61, 214, 198, 0.18));
}
.step-card.active .step-badge {
  color: var(--brand, #3dd6c6);
  background: rgba(61, 214, 198, 0.15);
  border-color: rgba(61, 214, 198, 0.45);
  font-weight: 700;
}
.step-card.done .step-badge {
  color: var(--success, #3dd68c);
  background: rgba(61, 214, 140, 0.12);
  border-color: rgba(61, 214, 140, 0.4);
}
.step-card p {
  margin: 8px 0 12px;
  font-size: 13px;
}
.step-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.cursor {
  animation: blink 1s steps(2) infinite;
}
@keyframes blink {
  50% {
    opacity: 0;
  }
}
</style>
