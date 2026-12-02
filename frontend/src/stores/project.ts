import { defineStore } from 'pinia'
import { projectApi } from '@/api'

export const useProjectStore = defineStore('project', {
  state: () => ({
    current: null as any,
    overview: null as any,
    loading: false,
    // 新建项目带入的灵感预填（内存传递；PipelineView 首次挂载会被 ProjectLayout 的 loading 切换卸载重建，
    // 因此预填只读不消费，用户点击「开始生成剧本」时才清除）
    pendingInspiration: null as { projectId: number; text: string } | null,
  }),
  getters: {
    projectId: (state) => state.current?.id as number | undefined,
    role: (state) => state.current?.role as string | undefined,
    canEdit: (state) => ['owner', 'editor'].includes(state.current?.role || ''),
  },
  actions: {
    async load(id: number) {
      this.loading = true
      try {
        const { data } = await projectApi.get(id)
        this.current = data
        return data
      } finally {
        this.loading = false
      }
    },
    async loadOverview(id: number) {
      const { data } = await projectApi.overview(id)
      this.overview = data
      return data
    },
    reset() {
      this.current = null
      this.overview = null
    },
  },
})
