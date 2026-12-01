<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

const mode = ref<'login' | 'register'>('login')
const email = ref('demo@aigc.com')
const password = ref('demo1234')
const displayName = ref('')
const loading = ref(false)

async function submit() {
  if (!email.value || !password.value) {
    ElMessage.warning('请填写邮箱与密码')
    return
  }
  loading.value = true
  try {
    if (mode.value === 'login') {
      await auth.login(email.value, password.value)
    } else {
      await auth.register(email.value, password.value, displayName.value)
    }
    ElMessage.success('登录成功')
    const redirect = (route.query.redirect as string) || '/projects'
    router.push(redirect)
  } catch {
    // 错误提示由拦截器处理
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-left">
      <div class="brand" style="margin-bottom: 40px">
        <div class="brand-mark">漫</div>
        <span style="color: #fff">AIGC 漫剧创作平台</span>
      </div>
      <h1>从一句灵感到可发布成片</h1>
      <p class="lead">
        流水线 + 智能画布双模式，资产一致性为核心，一处修改全剧同步。
      </p>
      <ul>
        <li>灵感 / 小说 → 分场剧本（SSE 流式生成）</li>
        <li>实体抽取 → 六类资产库 → 版本链与钉住</li>
        <li>按集拆镜 → 生成队列 → 多轨时间轴</li>
        <li>MP4 成片与剪映草稿一键导出</li>
        <li>Agnes / MiniMax / 阿里百炼 模型可切换</li>
      </ul>
    </div>
    <div class="login-right">
      <el-card class="login-card" shadow="never">
        <h2 style="margin: 0 0 6px">{{ mode === 'login' ? '登录' : '注册账号' }}</h2>
        <p class="muted" style="margin: 0 0 22px">一期支持邮箱 + 密码</p>
        <el-form label-position="top" @submit.prevent="submit">
          <el-form-item label="邮箱">
            <el-input v-model="email" placeholder="you@example.com" size="large" />
          </el-form-item>
          <el-form-item v-if="mode === 'register'" label="昵称">
            <el-input v-model="displayName" placeholder="显示名称" size="large" />
          </el-form-item>
          <el-form-item label="密码">
            <el-input v-model="password" type="password" show-password size="large" @keyup.enter="submit" />
          </el-form-item>
          <el-button type="primary" size="large" :loading="loading" style="width: 100%" @click="submit">
            {{ mode === 'login' ? '登录' : '注册并登录' }}
          </el-button>
        </el-form>
        <div style="margin-top: 14px; display: flex; justify-content: space-between">
          <el-link type="primary" @click="mode = mode === 'login' ? 'register' : 'login'">
            {{ mode === 'login' ? '没有账号？去注册' : '已有账号？去登录' }}
          </el-link>
          <el-link @click="email = 'demo@aigc.com'; password = 'demo1234'; mode = 'login'">
            使用演示账号
          </el-link>
        </div>
        <el-alert
          style="margin-top: 18px"
          type="info"
          :closable="false"
          title="演示账号：demo@aigc.com / demo1234"
        />
      </el-card>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: grid;
  grid-template-columns: 1.15fr 1fr;
}
.login-left {
  color: #c8d0dc;
  padding: 56px 64px;
  position: relative;
}
.login-left h1 {
  font-size: 34px;
  margin: 0 0 16px;
  color: #e4e8f0;
  font-weight: 600;
  letter-spacing: 0.5px;
}
.login-left .lead {
  font-size: 16px;
  line-height: 1.8;
  color: #a8b0be;
  margin-bottom: 28px;
}
.login-left ul {
  line-height: 2.2;
  padding-left: 20px;
  color: #b4bcc9;
}
.login-left ul li::marker { color: var(--brand); }
.login-right {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px;
}
.login-card {
  width: 400px;
  border-radius: 10px;
  padding: 14px 22px;
  background: rgba(22, 26, 35, 0.82) !important;
  backdrop-filter: blur(14px) saturate(120%);
  -webkit-backdrop-filter: blur(14px) saturate(120%);
  border: 1px solid var(--panel-border) !important;
  box-shadow:
    0 2px 12px rgba(0, 0, 0, 0.35),
    inset 0 1px 0 rgba(255, 255, 255, 0.02);
}
.login-card :deep(h2) {
  color: var(--text);
  font-size: 22px;
  letter-spacing: 0.3px;
}
.login-card :deep(.muted) { color: var(--muted); }
@media (max-width: 1000px) {
  .login-page {
    grid-template-columns: 1fr;
  }
  .login-left {
    display: none;
  }
}
</style>
