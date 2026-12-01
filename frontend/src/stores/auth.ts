import { defineStore } from 'pinia'
import { authApi } from '@/api'

function parseUser() {
  try {
    return JSON.parse(localStorage.getItem('aigc_user') || 'null')
  } catch {
    return null
  }
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: localStorage.getItem('aigc_token') || '',
    refreshToken: localStorage.getItem('aigc_refresh') || '',
    user: parseUser() as any,
  }),
  getters: {
    isLoggedIn: (state) => Boolean(state.token),
    displayName: (state) => state.user?.display_name || state.user?.email || '用户',
  },
  actions: {
    persist(payload: any) {
      this.token = payload.access_token
      this.refreshToken = payload.refresh_token
      this.user = payload.user
      localStorage.setItem('aigc_token', payload.access_token)
      localStorage.setItem('aigc_refresh', payload.refresh_token)
      localStorage.setItem('aigc_user', JSON.stringify(payload.user))
    },
    async login(email: string, password: string) {
      const { data } = await authApi.login(email, password)
      this.persist(data)
      return data
    },
    async register(email: string, password: string, displayName = '') {
      const { data } = await authApi.register(email, password, displayName)
      this.persist(data)
      return data
    },
    async fetchMe() {
      const { data } = await authApi.me()
      this.user = data
      localStorage.setItem('aigc_user', JSON.stringify(data))
      return data
    },
    logout() {
      this.token = ''
      this.refreshToken = ''
      this.user = null
      localStorage.removeItem('aigc_token')
      localStorage.removeItem('aigc_refresh')
      localStorage.removeItem('aigc_user')
    },
  },
})
