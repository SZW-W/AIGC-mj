import axios from 'axios'
import { ElMessage } from 'element-plus'

const client = axios.create({
  baseURL: '/api/v1',
  timeout: 180000,
})

let refreshInFlight: Promise<string> | null = null

client.interceptors.request.use((config) => {
  const token = localStorage.getItem('aigc_token')
  if (token) {
    config.headers = config.headers || {}
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

client.interceptors.response.use(
  (response) => response,
  async (error) => {
    const status = error?.response?.status
    const data = error?.response?.data
    const request = error?.config as (typeof error.config & { __retriedAfterRefresh?: boolean }) | undefined
    const refreshToken = localStorage.getItem('aigc_refresh')
    if (status === 401 && request && !request.__retriedAfterRefresh
      && !String(request.url || '').includes('/auth/refresh') && refreshToken) {
      request.__retriedAfterRefresh = true
      try {
        if (!refreshInFlight) {
          refreshInFlight = axios.post('/api/v1/auth/refresh', { refresh_token: refreshToken })
            .then((response) => {
              const payload = response.data
              localStorage.setItem('aigc_token', payload.access_token)
              localStorage.setItem('aigc_refresh', payload.refresh_token)
              if (payload.user) localStorage.setItem('aigc_user', JSON.stringify(payload.user))
              return payload.access_token as string
            })
            .finally(() => { refreshInFlight = null })
        }
        const accessToken = await refreshInFlight
        request.headers = request.headers || {}
        request.headers.Authorization = `Bearer ${accessToken}`
        return client(request)
      } catch {
        refreshInFlight = null
        localStorage.removeItem('aigc_token')
        localStorage.removeItem('aigc_refresh')
        localStorage.removeItem('aigc_user')
        if (!window.location.pathname.startsWith('/login')) window.location.href = '/login'
        return Promise.reject(error)
      }
    }
    const message = data?.message || data?.detail?.message || error.message || '请求失败'
    if (status === 401) {
      localStorage.removeItem('aigc_token')
      localStorage.removeItem('aigc_refresh')
      localStorage.removeItem('aigc_user')
      if (!window.location.pathname.startsWith('/login')) {
        window.location.href = '/login'
      }
    } else {
      ElMessage.error(message)
    }
    return Promise.reject(error)
  },
)

export default client
