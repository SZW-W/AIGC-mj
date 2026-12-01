import axios from 'axios'
import { ElMessage } from 'element-plus'

const client = axios.create({
  baseURL: '/api/v1',
  timeout: 180000,
})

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
  (error) => {
    const status = error?.response?.status
    const data = error?.response?.data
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
