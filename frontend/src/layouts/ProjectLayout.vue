<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Operation, EditPen, Collection, Film, Tickets,
  MagicStick, VideoCamera, Monitor,
  DataAnalysis, User, Brush
} from '@element-plus/icons-vue'
import { useProjectStore } from '@/stores/project'

const route = useRoute()
const router = useRouter()
const store = useProjectStore()
const loading = ref(false)
const loadError = ref('')

const projectId = computed(() => Number(route.params.id))

// 侧边栏分组：创作 / 编辑输出 / 项目治理
const menuGroups = [
  {
    label: '创作',
    items: [
      { name: 'pipeline', label: '流水线', icon: Operation },
      { name: 'script', label: '剧本', icon: EditPen },
      { name: 'assets', label: '资产库', icon: Collection },
      { name: 'storyboard', label: '分镜', icon: Film },
      { name: 'video-generation', label: '生成视频', icon: VideoCamera },
      { name: 'tasks', label: '任务中心', icon: Tickets },
    ],
  },
  {
    label: '编辑与输出',
    items: [
      { name: 'canvas', label: '智能画布', icon: MagicStick },
      { name: 'editor', label: '非线性编辑', icon: VideoCamera },
      { name: 'export', label: '导出中心', icon: Monitor },
    ],
  },
  {
    label: '项目治理',
    items: [
      { name: 'usage', label: '用量成本', icon: DataAnalysis },
      { name: 'project-style', label: '项目风格', icon: Brush },
      { name: 'members', label: '成员权限', icon: User },
    ],
  },
]

async function loadProject() {
  if (!projectId.value) return
  loading.value = true
  loadError.value = ''
  store.reset()
  try {
    await store.load(projectId.value)
  } catch (error: any) {
    const status = error?.response?.status
    loadError.value = status === 404
      ? `项目 ${projectId.value} 不存在或已删除。`
      : '项目加载失败，请检查服务连接后重试。'
  } finally {
    loading.value = false
  }
}

onMounted(loadProject)
watch(projectId, loadProject)

function go(name: string) {
  router.push({ name, params: { id: projectId.value } })
}

function switchMode() {
  const next = store.current?.mode === 'canvas' ? 'pipeline' : 'canvas'
  store.current.mode = next
  router.push({ name: next, params: { id: projectId.value } })
}
</script>

<template>
  <div class="shell-body">
    <aside class="sidebar">
      <div class="project-name">
        {{ loadError ? '项目不可用' : store.current?.name || '加载中…' }}
      </div>
      <div v-if="!loadError" class="mode-tag">
        <el-tag size="small" effect="plain" style="cursor: pointer" @click="switchMode">
          当前模式：{{ store.current?.mode === 'canvas' ? '智能画布' : '流水线' }} · 切换
        </el-tag>
      </div>

      <template v-if="!loadError" v-for="group in menuGroups" :key="group.label">
        <div class="side-group-label">
          <span>{{ group.label }}</span>
          <span class="side-group-line"></span>
        </div>
        <div
          v-for="item in group.items"
          :key="item.name"
          class="side-menu-item"
          :class="{ active: route.name === item.name }"
          @click="go(item.name)"
        >
          <el-icon :size="15"><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </div>
      </template>
    </aside>
    <main class="content">
      <div v-if="loading" class="page muted">加载项目…</div>
      <div v-else-if="loadError" class="page">
        <el-result icon="warning" title="无法打开项目" :sub-title="loadError">
          <template #extra>
            <el-button type="primary" @click="router.push('/projects')">返回项目列表</el-button>
            <el-button @click="loadProject">重试</el-button>
          </template>
        </el-result>
      </div>
      <router-view v-else />
    </main>
  </div>
</template>
