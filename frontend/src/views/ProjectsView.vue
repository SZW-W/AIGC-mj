<script setup lang="ts">
import { onMounted, ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { projectApi, providerApi } from '@/api'
import {
  Plus, FolderOpened, Film, Collection, MagicStick,
  Operation, ArrowRight, VideoPlay, Reading, Cpu, EditPen
} from '@element-plus/icons-vue'

const router = useRouter()
const route = useRoute()

const loading = ref(false)
const projects = ref<any[]>([])
const archivedCount = ref(0)
const providers = ref<any[]>([])
const deletingProjectIds = ref<number[]>([])
const status = ref<'active' | 'archived'>('active')
const keyword = ref((route.query.keyword as string) || '')

const totalEpisodes = computed(() =>
  projects.value.reduce((s, p) => s + (p.episode_count || 0), 0)
)
const totalShots = computed(() =>
  projects.value.reduce((s, p) => s + (p.shot_count || 0), 0)
)
const totalAssets = computed(() =>
  projects.value.reduce((s, p) => s + (p.asset_count || 0), 0)
)

async function load() {
  loading.value = true
  try {
    const { data } = await projectApi.list({
      status: status.value,
      keyword: keyword.value || undefined,
      page: 1, page_size: 50
    })
    projects.value = data.items
    if (status.value === 'active') {
      // 同时取归档数量作为侧边统计
      try {
        const ar = await projectApi.list({ status: 'archived', page: 1, page_size: 1 })
        archivedCount.value = ar.data.total
      } catch {}
    }
  } finally {
    loading.value = false
  }
}

async function loadProviders() {
  try {
    const { data } = await providerApi.list()
    providers.value = data
  } catch {}
}

watch([status, keyword], load)
onMounted(() => { load(); loadProviders() })

function open(p: any) {
  router.push(`/projects/${p.id}/${p.mode === 'canvas' ? 'canvas' : 'pipeline'}`)
}

async function archive(p: any) {
  await projectApi.archive(p.id)
  ElMessage.success('已归档')
  load()
}
async function remove(p: any) {
  if (deletingProjectIds.value.includes(p.id)) return
  try {
    await ElMessageBox.confirm(
      `确定删除项目“${p.name}”吗？删除后将移入回收站，30 天内可恢复；从回收站彻底删除后，项目及其剧本、分镜和资产将无法恢复。`,
      '删除项目',
      {
        type: 'warning',
        confirmButtonText: '移入回收站',
        cancelButtonText: '取消',
        distinguishCancelAndClose: true,
      },
    )
  } catch {
    return
  }

  deletingProjectIds.value = [...deletingProjectIds.value, p.id]
  try {
    await projectApi.remove(p.id)
    projects.value = projects.value.filter((item) => item.id !== p.id)
    if (status.value === 'archived') {
      archivedCount.value = Math.max(0, archivedCount.value - 1)
    }
    ElMessage.success(`项目“${p.name}”已移入回收站`)
  } catch (error: any) {
    const message = error?.response?.data?.detail?.message || error?.response?.data?.message
    ElMessage.error(message || `项目“${p.name}”删除失败，项目仍保留在列表中`)
  } finally {
    deletingProjectIds.value = deletingProjectIds.value.filter((id) => id !== p.id)
  }
}

// 根据 mode 生成封面渐变
function coverGradient(mode: string) {
  if (mode === 'canvas') return 'linear-gradient(135deg, #3dd6c6 0%, #4f8cff 100%)'
  return 'linear-gradient(135deg, #b76ef0 0%, #3dd6c6 100%)'
}

function formatTime(s: string) {
  if (!s) return ''
  return s.slice(0, 16).replace('T', ' ')
}
</script>

<template>
  <div class="page home-page">

    <!-- ========== Hero Banner ========== -->
    <section class="hero">
      <div class="hero-inner">
        <div class="hero-left">
          <div class="hero-badge">
            <span class="dot"></span>
            AIGC · 漫剧创作平台
          </div>
          <h1 class="hero-title">把你的故事，<br>演成一部完整的漫剧</h1>
          <p class="hero-desc">
            从剧本、分镜到成片 — AI 帮你生成镜头、配音、字幕与音轨，
            智能画布与流水线双模式自由切换。
          </p>
          <div class="hero-cta">
            <el-button type="primary" size="large" class="cta-primary"
              @click="router.push('/projects/new')">
              <el-icon><Plus /></el-icon>
              创建第一个项目
            </el-button>
            <el-button size="large" class="cta-secondary"
              @click="router.push('/projects/trash')">
              <el-icon><Reading /></el-icon>
              查看回收站
            </el-button>
          </div>
        </div>

        <div class="hero-right">
          <div class="hero-decor">
            <div class="decor-ring ring-1"></div>
            <div class="decor-ring ring-2"></div>
            <div class="decor-ring ring-3"></div>
            <div class="decor-nodes">
              <div class="dn dn-1">
                <el-icon><MagicStick /></el-icon>
                <span>剧本</span>
              </div>
              <div class="dn dn-2">
                <el-icon><Cpu /></el-icon>
                <span>AI 分镜</span>
              </div>
              <div class="dn dn-3">
                <el-icon><VideoPlay /></el-icon>
                <span>成片</span>
              </div>
              <svg class="dn-connector" viewBox="0 0 200 60" fill="none" preserveAspectRatio="none">
                <path d="M10 30 Q 70 0, 100 30 T 190 30" stroke="url(#lg)" stroke-width="2" stroke-dasharray="4 4" />
                <defs>
                  <linearGradient id="lg" x1="0" x2="1">
                    <stop offset="0" stop-color="#3dd6c6" />
                    <stop offset="1" stop-color="#b76ef0" />
                  </linearGradient>
                </defs>
              </svg>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- ========== 统计卡 ========== -->
    <section class="stat-grid hero-stat">
      <div class="stat-card glow-teal">
        <div class="label"><el-icon><FolderOpened /></el-icon> 项目总数</div>
        <div class="value">{{ projects.length + archivedCount }}</div>
        <div class="sub">进行中 {{ projects.length }} · 已归档 {{ archivedCount }}</div>
      </div>
      <div class="stat-card glow-pink">
        <div class="label"><el-icon><Film /></el-icon> 累计集数</div>
        <div class="value">{{ totalEpisodes }}</div>
        <div class="sub">平均 {{ projects.length ? Math.round(totalEpisodes / projects.length) : 0 }} 集 / 项目</div>
      </div>
      <div class="stat-card glow-blue">
        <div class="label"><el-icon><VideoPlay /></el-icon> 累计镜头</div>
        <div class="value">{{ totalShots }}</div>
        <div class="sub">资产 {{ totalAssets }}</div>
      </div>
      <div class="stat-card glow-teal2">
        <div class="label"><el-icon><Cpu /></el-icon> 接入模型</div>
        <div class="value">{{ providers.length || 3 }}</div>
        <div class="sub">{{ providers.map((p: any) => p.name).join(' · ') || '阿里百炼 · MiniMax · Agnes AI' }}</div>
      </div>
    </section>

    <!-- ========== 引导区 / 快捷入口 ========== -->
    <section class="guide-row">
      <h3 class="guide-title">快速开始</h3>
      <div class="guide-grid">
        <div class="guide-card" @click="router.push('/projects/new?mode=canvas')">
          <div class="guide-icon gi-teal">
            <el-icon :size="22"><EditPen /></el-icon>
          </div>
          <div class="guide-info">
            <div class="guide-name">智能画布</div>
            <div class="guide-desc">在可视化画布上拖拽节点，AI 自动编排流程，所见即所得。</div>
          </div>
          <el-icon class="guide-arrow"><ArrowRight /></el-icon>
        </div>
        <div class="guide-card" @click="router.push('/projects/new?mode=pipeline')">
          <div class="guide-icon gi-pink">
            <el-icon :size="22"><Operation /></el-icon>
          </div>
          <div class="guide-info">
            <div class="guide-name">流水线模式</div>
            <div class="guide-desc">集数 → 分镜 → 生成 → 配音 → 合成，完整生产管线一键跑通。</div>
          </div>
          <el-icon class="guide-arrow"><ArrowRight /></el-icon>
        </div>
        <div class="guide-card" v-if="projects[0]"
          @click="open(projects[0])">
          <div class="guide-icon gi-blue">
            <el-icon :size="22"><VideoPlay /></el-icon>
          </div>
          <div class="guide-info">
            <div class="guide-name">继续上次创作</div>
            <div class="guide-desc">{{ projects[0].name }} · {{ projects[0].episode_count }} 集 · {{ formatTime(projects[0].updated_at) }}</div>
          </div>
          <el-icon class="guide-arrow"><ArrowRight /></el-icon>
        </div>
      </div>
    </section>

    <!-- ========== 项目列表 ========== -->
    <section class="projects-section">
      <div class="section-head">
        <div>
          <h2 class="section-title">我的项目</h2>
          <div class="page-sub">共 {{ projects.length }} 个{{ status === 'archived' ? '归档项目' : '进行中的项目' }}</div>
        </div>
        <div class="toolbar" style="margin:0">
          <el-radio-group v-model="status">
            <el-radio-button value="active">进行中</el-radio-button>
            <el-radio-button value="archived">已归档</el-radio-button>
          </el-radio-group>
          <el-input v-model="keyword" placeholder="搜索项目名称" style="width:220px" clearable />
          <el-button type="primary" @click="router.push('/projects/new')">
            <el-icon><Plus /></el-icon>新建项目
          </el-button>
        </div>
      </div>

      <div v-loading="loading">
        <div v-if="!projects.length" class="panel empty">
          <el-icon :size="48" color="var(--muted)"><Collection /></el-icon>
          <p>还没有项目，创建一个开始你的第一部漫剧。</p>
          <el-button type="primary" @click="router.push('/projects/new')">立即创建</el-button>
        </div>

        <div v-else class="project-grid">
          <div v-for="p in projects" :key="p.id" class="project-card" @click="open(p)">
            <div class="cover" :style="{ background: coverGradient(p.mode) }">
              <div class="cover-shine"></div>
              <div class="cover-label">
                <span class="cover-mode">{{ p.mode === 'canvas' ? '智能画布' : '流水线' }}</span>
                <span class="cover-ratio">{{ p.aspect_ratio || '16:9' }}</span>
              </div>
              <div class="cover-title">{{ (p.name || '漫').slice(0, 2) }}</div>
              <div v-if="p.style_profile?.style" class="cover-style">{{ p.style_profile.style }}</div>
            </div>

            <div class="meta">
              <div class="name">{{ p.name }}</div>
              <div class="tags">
                <el-tag size="small" effect="plain" :type="p.mode === 'canvas' ? 'info' : 'success'">
                  {{ p.mode === 'canvas' ? '画布' : '流水线' }}
                </el-tag>
                <el-tag size="small" type="info" effect="plain">{{ p.episode_count }} 集</el-tag>
                <el-tag v-if="p.shot_count" size="small" type="success" effect="plain">{{ p.shot_count }} 镜头</el-tag>
                <el-tag v-if="p.job_count" size="small" effect="plain"
                  :type="p.status === 'active' ? 'warning' : 'info'">
                  {{ p.job_count }} 任务
                </el-tag>
              </div>

              <div class="stats muted">
                资产 {{ p.asset_count || 0 }} · 更新 {{ formatTime(p.updated_at) }}
              </div>
            </div>

            <div class="actions" @click.stop>
              <el-button size="small" type="danger" plain
                :loading="deletingProjectIds.includes(p.id)" @click="remove(p)">
                删除
              </el-button>
              <el-button size="small" type="primary" @click="open(p)">
                <el-icon><ArrowRight /></el-icon>继续创作
              </el-button>
              <el-button size="small" link @click="archive(p)">归档</el-button>
            </div>
          </div>

          <!-- 新建卡片 -->
          <div class="project-card add-card" @click="router.push('/projects/new')">
            <div class="add-inner">
              <el-icon :size="40"><Plus /></el-icon>
              <div class="add-text">创建新项目</div>
              <div class="add-hint">画布 / 流水线 双模式</div>
            </div>
          </div>
        </div>
      </div>
    </section>

  </div>
</template>

<style scoped>
.home-page { padding: 28px 32px 40px; max-width: 1440px; margin: 0 auto; }

/* ========== Hero ========== */
.hero {
  margin-bottom: 24px;
}
.hero-inner {
  background:
    linear-gradient(135deg, rgba(61, 214, 198, 0.10) 0%, rgba(183, 110, 240, 0.06) 60%, rgba(79, 140, 255, 0.08) 100%),
    rgba(8, 14, 28, 0.55);
  backdrop-filter: blur(22px) saturate(180%);
  -webkit-backdrop-filter: blur(22px) saturate(180%);
  border: 1px solid rgba(61, 214, 198, 0.22);
  border-radius: 20px;
  padding: 42px 48px;
  display: flex;
  align-items: center;
  gap: 48px;
  position: relative;
  overflow: hidden;
  box-shadow: 0 10px 40px rgba(0,0,0,0.5), inset 0 1px 0 rgba(61,214,198,0.15);
}
.hero-inner::before {
  content: '';
  position: absolute;
  inset: -2px;
  background: linear-gradient(135deg, rgba(61,214,198,0.40), transparent 30%, transparent 70%, rgba(183,110,240,0.40));
  border-radius: 20px;
  z-index: -1;
  filter: blur(14px);
  opacity: 0.6;
}

.hero-left { flex: 1; min-width: 0; }
.hero-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 14px;
  background: rgba(61,214,198,0.12);
  border: 1px solid rgba(61,214,198,0.30);
  border-radius: 999px;
  font-size: 12px;
  color: var(--brand);
  letter-spacing: 0.5px;
  margin-bottom: 20px;
  backdrop-filter: blur(10px);
}
.hero-badge .dot {
  width: 6px; height: 6px;
  background: var(--brand);
  border-radius: 50%;
  box-shadow: 0 0 8px var(--brand-glow);
  animation: pulse 2s ease-in-out infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(1.3); }
}
.hero-title {
  font-size: 38px;
  font-weight: 800;
  line-height: 1.25;
  margin: 0 0 16px;
  background: linear-gradient(120deg, #e8f4ff 0%, #7ff5e7 50%, #d9b6ff 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
  letter-spacing: -0.5px;
}
.hero-desc {
  font-size: 15px;
  color: var(--text-2);
  margin: 0 0 28px;
  line-height: 1.7;
  max-width: 520px;
}
.hero-cta { display: flex; gap: 12px; }
.cta-primary {
  padding: 14px 28px;
  font-size: 15px;
  height: auto;
}
.cta-secondary {
  padding: 14px 28px;
  font-size: 15px;
  height: auto;
  background: rgba(183,110,240,0.12);
  border-color: rgba(183,110,240,0.35);
  color: var(--brand-pink);
}
.cta-secondary:hover {
  background: rgba(183,110,240,0.22) !important;
  border-color: var(--brand-pink) !important;
  color: #e9d5ff !important;
}

/* Hero right decoration */
.hero-right {
  width: 320px; flex-shrink: 0;
  display: flex; justify-content: center; align-items: center;
}
.hero-decor {
  position: relative;
  width: 280px; height: 240px;
}
.decor-ring {
  position: absolute;
  border-radius: 50%;
  border: 1px solid rgba(61,214,198,0.25);
}
.ring-1 { inset: 0; animation: spin 30s linear infinite; }
.ring-2 { inset: 24px; border-color: rgba(183,110,240,0.22); animation: spin 22s linear infinite reverse; }
.ring-3 { inset: 54px; border-color: rgba(79,140,255,0.28); animation: spin 16s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.decor-nodes {
  position: absolute; inset: 0;
  display: flex; align-items: center; justify-content: center;
}
.dn {
  position: absolute;
  display: flex; flex-direction: column; align-items: center; gap: 6px;
  width: 64px; padding: 10px 8px;
  background: rgba(8, 14, 28, 0.88);
  backdrop-filter: blur(12px);
  border: 1px solid var(--panel-border);
  border-radius: 10px;
  font-size: 11px;
  color: var(--text-2);
  transition: transform .2s;
}
.dn-1 { top: 10px; left: 18px; color: var(--brand); border-color: rgba(61,214,198,0.35); box-shadow: 0 0 18px rgba(61,214,198,0.2); }
.dn-2 { top: 10px; right: 18px; color: var(--brand-pink); border-color: rgba(183,110,240,0.35); box-shadow: 0 0 18px rgba(183,110,240,0.2); }
.dn-3 { bottom: 12px; left: 50%; transform: translateX(-50%); color: #7fb4ff; border-color: rgba(79,140,255,0.35); box-shadow: 0 0 18px rgba(79,140,255,0.2); }
.dn-connector {
  position: absolute;
  top: 0; left: 0;
  width: 100%; height: 100%;
  pointer-events: none;
  opacity: 0.7;
}

/* ========== 统计 ========== */
.hero-stat {
  margin-bottom: 24px;
}
.stat-card.glow-teal::before { background: linear-gradient(90deg, transparent, var(--brand), transparent); }
.stat-card.glow-pink::before { background: linear-gradient(90deg, transparent, var(--brand-pink), transparent); }
.stat-card.glow-blue::before { background: linear-gradient(90deg, transparent, var(--brand-blue), transparent); }
.stat-card.glow-teal2::before { background: linear-gradient(90deg, transparent, var(--brand), transparent); }
.stat-card .label { display: flex; align-items: center; gap: 6px; font-size: 12px; }

/* ========== 引导区 ========== */
.guide-row { margin-bottom: 28px; }
.guide-title {
  font-size: 16px;
  font-weight: 600;
  margin: 0 0 14px;
  color: var(--text);
}
.guide-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 14px;
}
.guide-card {
  background: var(--panel-bg);
  backdrop-filter: blur(18px) saturate(170%);
  -webkit-backdrop-filter: blur(18px) saturate(170%);
  border: 1px solid var(--panel-border);
  border-radius: var(--radius);
  padding: 18px 20px;
  display: flex;
  align-items: center;
  gap: 14px;
  cursor: pointer;
  transition: border-color .2s, transform .18s, box-shadow .2s;
  position: relative;
  overflow: hidden;
}
.guide-card:hover {
  border-color: var(--panel-border-bright);
  transform: translateY(-2px);
  box-shadow: 0 8px 28px rgba(0,0,0,0.45), 0 0 22px rgba(61,214,198,0.08);
}
.guide-card:hover .guide-arrow { opacity: 1; transform: translateX(0); }

.guide-icon {
  width: 42px; height: 42px; flex-shrink: 0;
  border-radius: 10px;
  display: flex; align-items: center; justify-content: center;
}
.gi-teal { background: rgba(61,214,198,0.18); color: var(--brand); border: 1px solid rgba(61,214,198,0.35); box-shadow: 0 0 16px rgba(61,214,198,0.15); }
.gi-pink { background: rgba(183,110,240,0.18); color: var(--brand-pink); border: 1px solid rgba(183,110,240,0.35); box-shadow: 0 0 16px rgba(183,110,240,0.15); }
.gi-blue { background: rgba(79,140,255,0.18); color: #7fb4ff; border: 1px solid rgba(79,140,255,0.35); box-shadow: 0 0 16px rgba(79,140,255,0.15); }

.guide-info { flex: 1; min-width: 0; }
.guide-name { font-size: 15px; font-weight: 600; color: var(--text); margin-bottom: 4px; }
.guide-desc { font-size: 12px; color: var(--muted); line-height: 1.55; }
.guide-arrow { opacity: 0.4; transition: opacity .2s, transform .2s; transform: translateX(-4px); color: var(--text-2); }

/* ========== 项目区 ========== */
.projects-section { margin-top: 8px; }
.section-head {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 16px;
  gap: 16px; flex-wrap: wrap;
}
.section-title { font-size: 18px; font-weight: 600; margin: 0; color: var(--text); }

.project-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
  gap: 18px;
}
.project-card {
  background: var(--panel-bg);
  backdrop-filter: blur(18px) saturate(170%);
  -webkit-backdrop-filter: blur(18px) saturate(170%);
  border: 1px solid var(--panel-border);
  border-radius: 14px;
  overflow: hidden;
  cursor: pointer;
  transition: border-color .2s, transform .18s, box-shadow .2s;
  display: flex;
  flex-direction: column;
}
.project-card:hover {
  border-color: var(--panel-border-bright);
  transform: translateY(-3px);
  box-shadow: 0 12px 32px rgba(0,0,0,0.5), 0 0 28px rgba(61,214,198,0.10);
}

.cover {
  position: relative;
  height: 130px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #071018;
  overflow: hidden;
}
.cover-shine {
  position: absolute; inset: -50%;
  background: linear-gradient(115deg, transparent 40%, rgba(255,255,255,0.15) 50%, transparent 60%);
  animation: shine 5s ease-in-out infinite;
}
@keyframes shine {
  0%, 100% { transform: translateX(-30%) rotate(25deg); }
  50% { transform: translateX(30%) rotate(25deg); }
}
.cover-label {
  position: absolute; top: 10px; left: 12px; right: 12px;
  display: flex; justify-content: space-between;
  font-size: 11px; font-weight: 600; color: #071018;
  text-shadow: 0 1px 2px rgba(0,0,0,0.2);
}
.cover-mode {
  background: rgba(255,255,255,0.35);
  padding: 2px 8px; border-radius: 999px;
  backdrop-filter: blur(6px);
}
.cover-title {
  font-size: 32px; font-weight: 800;
  letter-spacing: 2px;
  text-shadow: 0 2px 8px rgba(0,0,0,0.18);
}
.cover-style {
  position: absolute; bottom: 10px; left: 12px;
  font-size: 11px; color: rgba(255,255,255,0.92);
  background: rgba(0,0,0,0.25);
  padding: 2px 8px; border-radius: 999px;
  backdrop-filter: blur(6px);
}

.meta { padding: 14px 16px 0; }
.meta .name {
  font-size: 15px; font-weight: 600;
  color: var(--text); margin-bottom: 6px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.tags { display: flex; gap: 6px; flex-wrap: wrap; margin: 4px 0 8px; }
.stats { font-size: 12px; }

.actions {
  border-top: 1px dashed rgba(61,214,198,0.18);
  margin: 8px 16px 14px;
  padding-top: 12px;
  display: flex; gap: 6px; align-items: center; flex-wrap: wrap;
}

/* 新建卡片 */
.add-card {
  border: 1.5px dashed rgba(61,214,198,0.35);
  background: rgba(61,214,198,0.06);
}
.add-card:hover {
  border-color: var(--brand);
  background: rgba(61,214,198,0.12);
  box-shadow: 0 0 30px rgba(61,214,198,0.18);
}
.add-inner {
  height: 100%;
  min-height: 280px;
  display: flex; flex-direction: column;
  align-items: center; justify-content: center;
  gap: 12px;
  color: var(--brand);
}
.add-text { font-size: 15px; font-weight: 600; color: var(--text); }
.add-hint { font-size: 12px; color: var(--muted); }

.empty { padding: 60px 0; }
.empty p { margin: 16px 0 20px; color: var(--muted); }

/* responsive */
@media (max-width: 1024px) {
  .hero-inner { flex-direction: column; padding: 32px; gap: 28px; }
  .hero-right { width: 100%; }
  .hero-decor { width: 260px; height: 220px; }
  .hero-title { font-size: 30px; }
  .guide-grid { grid-template-columns: 1fr; }
}
</style>
