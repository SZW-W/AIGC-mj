import { defineStore } from 'pinia'
import { providerApi } from '@/api'

export const useSettingsStore = defineStore('settings', {
  state: () => ({
    providers: [] as any[],
    defaultProvider: null as any,
    platforms: {} as Record<string, any>,
    loaded: false,
  }),
  actions: {
    async load(force = false) {
      if (this.loaded && !force) return
      const [providers, def, platforms] = await Promise.all([
        providerApi.list(),
        providerApi.defaultProvider(),
        providerApi.platforms(),
      ])
      this.providers = providers.data
      this.defaultProvider = def.data
      this.platforms = platforms.data
      this.loaded = true
    },
    activeProviderName() {
      const provider = this.providers.find((p) => p.id === this.defaultProvider?.provider_id)
      return provider?.name || '未配置'
    },
  },
})
