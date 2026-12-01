<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useSettingsStore } from '@/stores/settings'

const router = useRouter()
const auth = useAuthStore()
const settings = useSettingsStore()
const keyword = ref('')

onMounted(async () => {
  try {
    await settings.load()
    if (!auth.user) await auth.fetchMe()
  } catch {
    // ignore bootstrap errors
  }
})

function search() {
  router.push({ path: '/projects', query: { keyword: keyword.value || undefined } })
}

function onCommand(command: string) {
  if (command === 'logout') {
    auth.logout()
    router.push('/login')
  } else if (command === 'models') {
    router.push('/settings/models')
  }
}
</script>

<template>
  <div>
    <div class="topbar">
      <div class="brand" @click="router.push('/projects')" style="cursor: pointer">
        <div class="brand-mark">漫</div>
        <span>AIGC 漫剧创作平台</span>
      </div>
      <el-input
        v-model="keyword"
        placeholder="搜索项目"
        style="width: 260px"
        clearable
        @keyup.enter="search"
        @clear="search"
      />
      <div style="flex: 1"></div>
      <el-tag type="success" effect="plain">模型：{{ settings.activeProviderName() }}</el-tag>
      <el-badge :value="0" :hidden="true"><span class="muted">通知</span></el-badge>
      <el-dropdown @command="onCommand">
        <span style="cursor: pointer; display: inline-flex; align-items: center; gap: 8px">
          <el-avatar :size="28">{{ (auth.displayName || 'U').slice(0, 1) }}</el-avatar>
          <span>{{ auth.displayName }}</span>
        </span>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item command="models">模型设置</el-dropdown-item>
            <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>
    <router-view />
  </div>
</template>
