<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { providerApi } from '@/api'
import { useSettingsStore } from '@/stores/settings'

const settings = useSettingsStore()
const loading = ref(false)
const providers = ref<any[]>([])
const defaultId = ref<number | null>(null)

const editVisible = ref(false)
const editing = ref<any>(null)
const form = reactive({
  name: '',
  platform: 'custom',
  base_url: '',
  api_key: '',
  capabilities: ['text'],
  timeout_sec: 90,
  scope: 'global',
  cost_hint_text: '{}',
})

const testResult = ref<any>(null)
const testVisible = ref(false)

const createVisible = ref(false)
const presetKey = ref('agnes')
const presets = ref<Record<string, any>>({})

const capabilityOptions = [
  { value: 'text', label: '文本' },
  { value: 'image', label: '图像' },
  { value: 'video', label: '视频' },
  { value: 'tts', label: '语音' },
]

async function load() {
  loading.value = true
  try {
    await settings.load(true)
    providers.value = settings.providers
    defaultId.value = settings.defaultProvider?.provider_id || null
    presets.value = settings.platforms
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function setDefault(provider: any) {
  await providerApi.setDefault(provider.id)
  defaultId.value = provider.id
  ElMessage.success(`已切换默认平台为 ${provider.name}`)
  await load()
}

function openEdit(provider: any) {
  editing.value = provider
  form.name = provider.name
  form.platform = provider.platform
  form.base_url = provider.base_url
  form.api_key = ''
  form.capabilities = [...(provider.capabilities || [])]
  form.timeout_sec = provider.timeout_sec
  form.scope = provider.scope
  form.cost_hint_text = JSON.stringify(provider.cost_hint || {}, null, 2)
  editVisible.value = true
}

function openCreate() {
  presetKey.value = 'agnes'
  applyPreset('agnes')
  createVisible.value = true
}

function applyPreset(key: string) {
  const preset = presets.value[key]
  if (!preset) return
  form.name = preset.name
  form.platform = preset.platform
  form.base_url = preset.base_url
  form.capabilities = [...(preset.capabilities || [])]
  form.cost_hint_text = JSON.stringify(preset.cost_hint || {}, null, 2)
}

async function saveEdit() {
  let costHint = {}
  try {
    costHint = JSON.parse(form.cost_hint_text || '{}')
  } catch {
    ElMessage.error('成本参数 JSON 格式错误')
    return
  }
  await providerApi.update(editing.value.id, {
    name: form.name,
    base_url: form.base_url,
    api_key: form.api_key || undefined,
    capabilities: form.capabilities,
    timeout_sec: form.timeout_sec,
    cost_hint: costHint,
  })
  ElMessage.success('已保存')
  editVisible.value = false
  await load()
}

async function createProvider() {
  let costHint = {}
  try {
    costHint = JSON.parse(form.cost_hint_text || '{}')
  } catch {
    ElMessage.error('成本参数 JSON 格式错误')
    return
  }
  await providerApi.create({
    name: form.name,
    platform: form.platform,
    base_url: form.base_url,
    api_key: form.api_key,
    capabilities: form.capabilities,
    timeout_sec: form.timeout_sec,
    scope: form.scope,
    cost_hint: costHint,
  })
  ElMessage.success('供应商已创建')
  createVisible.value = false
  await load()
}

async function test(provider: any) {
  testResult.value = { loading: true, provider }
  testVisible.value = true
  const { data } = await providerApi.test(provider.id)
  testResult.value = { ...data, provider }
}

async function remove(provider: any) {
  await ElMessageBox.confirm(`删除供应商「${provider.name}」？`, '删除')
  await providerApi.remove(provider.id)
  ElMessage.success('已删除')
  await load()
}

async function toggleEnabled(provider: any, enabled: boolean) {
  await providerApi.update(provider.id, { enabled })
  ElMessage.success(enabled ? '已启用' : '已停用')
  await load()
}

function platformBadge(p: string) {
  return ({ agnes: 'A', minimax: 'M', bailian: '百炼' } as any)[p] || p
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">模型设置</h2>
        <div class="page-sub">内置 Agnes AI / MiniMax / 阿里百炼，均可切换为系统默认；密钥加密存储</div>
      </div>
      <el-button type="primary" @click="openCreate">+ 添加供应商</el-button>
    </div>

    <el-alert
      style="margin-bottom: 16px"
      type="info"
      :closable="false"
      title="切换默认平台后，剧本生成与图像生成会优先使用该平台；调用失败且开启演示兜底时自动使用内置生成器，保证流程不中断。"
    />

    <div class="provider-grid">
      <div v-for="p in providers" :key="p.id" class="provider-card" :class="{ default: p.id === defaultId }">
        <div class="provider-head">
          <div class="badge">{{ platformBadge(p.platform) }}</div>
          <div style="flex: 1">
            <div class="provider-name">{{ p.name }}</div>
            <div class="muted" style="font-size: 12px">{{ p.platform }} · {{ p.scope }}</div>
          </div>
          <el-tag v-if="p.id === defaultId" type="success" effect="dark" size="small">默认</el-tag>
          <el-switch
            :model-value="p.enabled"
            size="small"
            @change="(v: any) => toggleEnabled(p, Boolean(v))"
          />
        </div>
        <div class="provider-body">
          <div class="kv"><span class="muted">Base URL</span><span class="mono">{{ p.base_url }}</span></div>
          <div class="kv"><span class="muted">API Key</span><span class="mono">{{ p.has_api_key ? (p.api_key_masked || '已配置') : '未配置' }}</span></div>
          <div class="kv"><span class="muted">能力</span>
            <span>
              <el-tag v-for="c in p.capabilities" :key="c" size="small" effect="plain" style="margin-right: 4px">{{ c }}</el-tag>
            </span>
          </div>
          <div class="kv"><span class="muted">模型</span>
            <span>
              <el-tag v-for="m in p.models" :key="m.id" size="small" type="info" effect="plain" style="margin-right: 4px">
                {{ m.capability }}:{{ m.model_name }}
              </el-tag>
            </span>
          </div>
        </div>
        <div class="provider-actions">
          <el-button size="small" @click="test(p)">连通性测试</el-button>
          <el-button size="small" @click="openEdit(p)">编辑</el-button>
          <el-button size="small" type="primary" :disabled="p.id === defaultId" @click="setDefault(p)">设为默认</el-button>
          <el-button v-if="!presets[p.platform]" size="small" type="danger" link @click="remove(p)">删除</el-button>
        </div>
      </div>
    </div>

    <el-dialog v-model="editVisible" title="编辑供应商" width="560px">
      <el-form label-position="top">
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="Base URL"><el-input v-model="form.base_url" /></el-form-item>
        <el-form-item label="API Key（留空不修改）"><el-input v-model="form.api_key" placeholder="sk-..." show-password /></el-form-item>
        <el-form-item label="能力">
          <el-checkbox-group v-model="form.capabilities">
            <el-checkbox v-for="c in capabilityOptions" :key="c.value" :value="c.value">{{ c.label }}</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item label="超时（秒）"><el-input-number v-model="form.timeout_sec" :min="10" :max="300" /></el-form-item>
        <el-form-item label="成本参数（JSON）">
          <el-input v-model="form.cost_hint_text" type="textarea" :rows="4" class="mono" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="createVisible" title="添加供应商" width="560px">
      <el-form label-position="top">
        <el-form-item label="预设平台">
          <el-select v-model="presetKey" style="width: 100%" @change="applyPreset">
            <el-option v-for="(preset, key) in presets" :key="key" :label="preset.name" :value="key" />
          </el-select>
        </el-form-item>
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="Base URL"><el-input v-model="form.base_url" /></el-form-item>
        <el-form-item label="API Key"><el-input v-model="form.api_key" placeholder="sk-..." show-password /></el-form-item>
        <el-form-item label="能力">
          <el-checkbox-group v-model="form.capabilities">
            <el-checkbox v-for="c in capabilityOptions" :key="c.value" :value="c.value">{{ c.label }}</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item label="作用域">
          <el-radio-group v-model="form.scope">
            <el-radio-button value="global">全局</el-radio-button>
            <el-radio-button value="user">仅自己</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" @click="createProvider">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="testVisible" title="连通性测试" width="480px">
      <div v-if="testResult?.loading">测试中…</div>
      <template v-else-if="testResult">
        <el-result
          :icon="testResult.success ? 'success' : 'error'"
          :title="testResult.success ? '连接成功' : '连接失败'"
          :sub-title="`模型：${testResult.model || '-'} · 延迟：${testResult.latency_ms || 0}ms`"
        >
          <template #extra>
            <div class="chat-log" style="text-align: left">{{ testResult.success ? testResult.reply : testResult.error }}</div>
          </template>
        </el-result>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.provider-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 16px;
}
.provider-card {
  background: var(--panel-bg, rgba(12, 20, 40, 0.55));
  backdrop-filter: blur(14px) saturate(160%);
  -webkit-backdrop-filter: blur(14px) saturate(160%);
  border: 1px solid var(--panel-border, rgba(61, 214, 198, 0.18));
  border-radius: 12px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  transition: border-color .2s, transform .18s, box-shadow .2s;
}
.provider-card:hover {
  border-color: var(--panel-border-bright, rgba(61, 214, 198, 0.38));
  transform: translateY(-2px);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
}
.provider-card.default {
  border-color: var(--panel-border-bright, rgba(61, 214, 198, 0.38));
  box-shadow: 0 0 20px rgba(61, 214, 198, 0.12);
}
.provider-head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.badge {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  background: linear-gradient(135deg, #409eff, #6f7bff);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 13px;
}
.provider-name {
  font-weight: 600;
  font-size: 15px;
}
.provider-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12px;
}
.kv {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.kv .mono {
  word-break: break-all;
}
.provider-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  border-top: 1px dashed var(--line);
  padding-top: 10px;
}
</style>
