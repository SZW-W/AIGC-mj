<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { providerApi } from '@/api'
import { useSettingsStore } from '@/stores/settings'

const settings = useSettingsStore()
const loading = ref(false)
const providers = ref<any[]>([])
const defaultId = ref<number | null>(null)
const modelOptions = ref<any[]>([])
const modelSelections = ref<Record<string, any>>({})
const selectionDraft = ref<Record<string, string>>({})
const savingCapability = ref('')
const modelManagerVisible = ref(false)
const modelManagerProvider = ref<any>(null)
const managedModels = ref<any[]>([])
const newModelName = ref('')
const newModelCapability = ref('text')
const discovering = ref(false)
const modelManagerLoading = ref(false)
const expandedCatalogs = ref<Record<number, boolean>>({})
const collapsedModelLimit = 6
const draggingProviderId = ref<number | null>(null)
const savingProviderOrder = ref(false)
const autoDiscoveryAttempted = new Set<number>()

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
    let modelSettings: any = null
    try {
      modelSettings = (await providerApi.modelSelections()).data
    } catch {
      // Keep selectors useful if an older running backend has not yet loaded
      // the new discovery endpoint; provider cards already contain the catalog.
    }
    modelOptions.value = modelSettings?.options?.length
      ? modelSettings.options
      : providers.value.flatMap((provider: any) => (provider.models || []).map((model: any) => ({
          provider_id: provider.id,
          provider_name: provider.name,
          platform: provider.platform,
          capability: model.capability,
          model_name: model.model_name,
          has_api_key: provider.has_api_key,
          scope: provider.scope,
        })))
    modelSelections.value = modelSettings?.selections || {}
    for (const capability of capabilityOptions) {
      const selected = modelSelections.value[capability.value]
      const selectable = selected && modelOptions.value.some((option) => option.capability === capability.value
        && option.provider_id === selected.provider_id && option.model_name === selected.model_name
        && option.has_api_key
        && (capability.value !== 'video' || isVideoProtocolSupported(option))
        && (capability.value !== 'tts' || isTtsProtocolSupported(option.platform)))
      selectionDraft.value[capability.value] = selectable
        ? `${selected.provider_id}:${selected.model_name}`
        : ''
    }
  } finally {
    loading.value = false
  }
}

onMounted(load)

function optionsFor(capability: string) {
  return modelOptions.value.filter((option) => option.capability === capability && option.has_api_key
    && (capability !== 'video' || isVideoProtocolSupported(option))
    && (capability !== 'tts' || isTtsProtocolSupported(option.platform)))
}

function visibleModels(provider: any) {
  const models = provider.models || []
  return expandedCatalogs.value[provider.id] ? models : models.slice(0, collapsedModelLimit)
}

function toggleCatalog(providerId: number) {
  expandedCatalogs.value[providerId] = !expandedCatalogs.value[providerId]
}

function startProviderDrag(provider: any, event: DragEvent) {
  if (savingProviderOrder.value) {
    event.preventDefault()
    return
  }
  draggingProviderId.value = provider.id
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', String(provider.id))
  }
}

async function dropProvider(target: any) {
  const sourceId = draggingProviderId.value
  draggingProviderId.value = null
  if (sourceId == null || sourceId === target.id || savingProviderOrder.value) return

  const previous = [...providers.value]
  const from = previous.findIndex((provider) => provider.id === sourceId)
  const to = previous.findIndex((provider) => provider.id === target.id)
  if (from < 0 || to < 0) return
  const reordered = [...previous]
  const [moved] = reordered.splice(from, 1)
  reordered.splice(to, 0, moved)
  providers.value = reordered
  savingProviderOrder.value = true
  try {
    await providerApi.reorder(reordered.map((provider) => provider.id))
    ElMessage.success('供应商顺序已保存')
  } catch (error: any) {
    providers.value = previous
    ElMessage.error(error?.response?.data?.message || error?.response?.data?.detail?.message || '保存供应商顺序失败')
    await load()
  } finally {
    savingProviderOrder.value = false
  }
}

function isVideoProtocolSupported(option: any) {
  const platform = String(option.platform || '').toLowerCase()
  if (['bailian', 'aliyun', 'dashscope'].includes(platform)) return true
  if (platform === 'seedance') return true
  return platform === 'agnes' && /^agnes-video-2\.5(?:-flash)?$/i.test(option.model_name || '')
}

function isTtsProtocolSupported(platform: string) {
  return ['bailian', 'aliyun', 'dashscope', 'minimax', 'seedance'].includes(String(platform || '').toLowerCase())
}

async function openModelManager(provider: any) {
  modelManagerProvider.value = provider
  newModelName.value = ''
  newModelCapability.value = (provider.capabilities || [])[0] || 'text'
  modelManagerVisible.value = true
  await loadManagedModels()
  if (provider.platform === 'seedance' && provider.has_api_key && !autoDiscoveryAttempted.has(provider.id)) {
    autoDiscoveryAttempted.add(provider.id)
    await discoverModels()
  }
}

async function loadManagedModels() {
  if (!modelManagerProvider.value) return
  modelManagerLoading.value = true
  try {
    const response = await providerApi.configs(modelManagerProvider.value.id)
    managedModels.value = response.data.map((item: any) => ({
      ...item,
      costHintText: JSON.stringify(item.default_params?.cost_hint || {}, null, 0),
    }))
  } finally {
    modelManagerLoading.value = false
  }
}

async function discoverModels() {
  if (!modelManagerProvider.value) return
  discovering.value = true
  try {
    const { data } = await providerApi.discoverModels(modelManagerProvider.value.id)
    const addedCount = data.added?.length || 0
    ElMessage.success(`模型目录搜索完成：接口返回 ${data.found} 个模型，新增 ${addedCount} 个可识别模型`)
    if (data.note) ElMessage.info(data.note)
    await loadManagedModels()
    await load()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail?.message || error?.response?.data?.detail || '模型目录搜索失败，请检查供应商连接后重试')
  } finally {
    discovering.value = false
  }
}

async function addModelConfig() {
  const modelName = newModelName.value.trim()
  if (!modelName) {
    ElMessage.warning('请输入模型 ID')
    return
  }
  await providerApi.createConfig({
    provider_id: modelManagerProvider.value.id,
    model_name: modelName,
    capability: newModelCapability.value,
    scope: modelManagerProvider.value.scope,
  })
  newModelName.value = ''
  ElMessage.success('模型已添加到对应能力目录')
  await loadManagedModels()
  await load()
}

async function saveModelConfig(item: any) {
  let costHint = {}
  try {
    costHint = JSON.parse(item.costHintText || '{}')
    if (!costHint || typeof costHint !== 'object' || Array.isArray(costHint)) throw new Error('invalid')
    if (Object.values(costHint).some((value: any) => !Number.isFinite(Number(value)) || Number(value) < 0)) throw new Error('invalid')
  } catch {
    ElMessage.error('模型计费参数需为非负数值 JSON，例如视频 {"per_sec":0.5}、图像 {"per_image":0.08}')
    return
  }
  await providerApi.updateConfig(item.id, {
    model_name: item.model_name,
    capability: item.capability,
    default_params: { ...(item.default_params || {}), cost_hint: costHint },
  })
  ElMessage.success('模型配置已更新')
  await loadManagedModels()
  await load()
}

function costHintPlaceholder(capability: string) {
  if (capability === 'video') return '{"per_sec":0.5}'
  if (capability === 'image') return '{"per_image":0.08}'
  if (capability === 'tts') return '{"per_1k_chars":0.02}'
  return '{"input_per_1k":0.002,"output_per_1k":0.006}'
}

async function deleteModelConfig(item: any) {
  await ElMessageBox.confirm(`从「${item.capability}」能力中移除模型 ${item.model_name}？`, '移除模型')
  await providerApi.deleteConfig(item.id)
  ElMessage.success('模型已移除')
  await loadManagedModels()
  await load()
}

async function saveModelSelection(capability: string) {
  savingCapability.value = capability
  try {
    const key = selectionDraft.value[capability]
    const selected = optionsFor(capability).find((option) => `${option.provider_id}:${option.model_name}` === key)
    await providerApi.setModelSelection(capability, selected
      ? { provider_id: selected.provider_id, model_name: selected.model_name }
      : { provider_id: null })
    ElMessage.success(`${capabilityOptions.find((item) => item.value === capability)?.label}模型已更新`)
    await load()
  } finally {
    savingCapability.value = ''
  }
}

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
    platform: form.platform,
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
  try {
    await ElMessageBox.confirm(
      `删除供应商「${provider.name}」及其模型目录？该供应商的 API 配置和能力选择会清除，历史用量记录会保留。系统预设供应商之后可重新添加。`,
      '删除模型供应商',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
    await providerApi.remove(provider.id)
    ElMessage.success(`供应商「${provider.name}」已删除`)
    await load()
  } catch (error: any) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error?.response?.data?.message || error?.response?.data?.detail?.message || '删除供应商失败')
    }
  }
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
        <div class="page-sub">文本、图像、视频、语音可分别指定模型；默认供应商保留为未指定时的兼容回退</div>
      </div>
      <el-button type="primary" @click="openCreate">+ 添加供应商</el-button>
    </div>

    <el-alert style="margin-bottom: 16px" type="info" :closable="false">
      <template #title>配置流程：添加或启用供应商 → 搜索/维护该供应商的模型目录 → 为每种能力指定默认模型。</template>
      <div class="muted">生成流程会按能力读取所选模型；视频与语音可在分镜卡片中直接生成，并自动加入项目时间轴。</div>
    </el-alert>

    <section class="model-selection-panel">
      <div class="selection-heading">
        <div>
          <h3>能力默认模型</h3>
          <p class="muted">四类能力单独设置；选项来自供应商模型目录，保存后只影响对应能力。</p>
        </div>
      </div>
      <div class="selection-grid">
        <div v-for="capability in capabilityOptions" :key="capability.value" class="selection-row">
          <div class="selection-label">
            <strong>{{ capability.label }}</strong>
          </div>
          <div class="selection-controls">
            <el-select
              v-model="selectionDraft[capability.value]"
              clearable
              placeholder="沿用默认供应商及模型"
              empty-text="暂无模型，请到供应商模型目录搜索或添加"
            >
              <el-option
                v-for="option in optionsFor(capability.value)"
                :key="`${option.provider_id}:${option.model_name}`"
                :value="`${option.provider_id}:${option.model_name}`"
                :label="`${option.provider_name} — ${option.model_name}`"
              />
            </el-select>
            <el-button
              type="primary"
              :loading="savingCapability === capability.value"
              :disabled="savingCapability !== ''"
              @click="saveModelSelection(capability.value)"
            >保存</el-button>
          </div>
        </div>
      </div>
      <el-alert v-if="!modelOptions.length" type="warning" :closable="false" title="目前没有可选模型。请在下方供应商卡片中打开“模型目录”，自动搜索或手动添加模型，并确认供应商已启用且 API Key 已配置。" />
      <el-alert v-else type="info" :closable="false" title="文本、图像、视频和语音分别维护模型目录；Seedance 可配置这四类模型，并按对应兼容接口调用。供应商需启用对应能力，模型列表需搜索或手动添加。" />
    </section>

    <div class="catalog-section-head">
      <div>
        <h3>供应商与模型目录</h3>
        <p class="muted">拖动卡片左上角的排序手柄调整位置；在对应供应商中搜索可用模型，或手动维护模型 ID 与能力归属。</p>
      </div>
      <el-tag effect="plain">{{ providers.length }} 个供应商</el-tag>
    </div>
    <div class="provider-grid">
      <div
        v-for="p in providers"
        :key="p.id"
        class="provider-card"
        :class="{ default: p.id === defaultId, dragging: draggingProviderId === p.id }"
        @dragover.prevent
        @drop.prevent="dropProvider(p)"
      >
        <div class="provider-head">
          <button
            class="provider-drag-handle"
            type="button"
            draggable="true"
            :aria-label="`拖动以调整${p.name}的位置`"
            title="按住拖动排序"
            @dragstart="startProviderDrag(p, $event)"
            @dragend="draggingProviderId = null"
          >⠿</button>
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
          <div class="kv"><span class="muted">模型目录</span>
            <span>
              <el-tag v-for="m in visibleModels(p)" :key="m.id" size="small" type="info" effect="plain" style="margin-right: 4px">
                {{ m.capability }}:{{ m.model_name }}
              </el-tag>
              <span v-if="!p.models?.length" class="muted">尚未维护模型</span>
              <el-button v-if="p.models?.length > collapsedModelLimit" size="small" link type="primary" @click="toggleCatalog(p.id)">
                {{ expandedCatalogs[p.id] ? '收起' : `展开其余 ${p.models.length - collapsedModelLimit} 个` }}
              </el-button>
            </span>
          </div>
        </div>
        <div class="provider-actions">
          <el-button size="small" type="primary" plain @click="openModelManager(p)">模型目录 · {{ p.models?.length || 0 }}</el-button>
          <el-button size="small" @click="test(p)">连通性测试</el-button>
          <el-button size="small" @click="openEdit(p)">编辑</el-button>
          <el-button size="small" type="primary" :disabled="p.id === defaultId" @click="setDefault(p)">设为默认</el-button>
          <el-button size="small" type="danger" plain @click="remove(p)">删除供应商</el-button>
        </div>
      </div>
    </div>

    <el-dialog v-model="modelManagerVisible" :title="`${modelManagerProvider?.name || ''} · 模型目录`" width="760px" destroy-on-close>
      <div class="catalog-toolbar">
        <div>
          <strong>模型可用性</strong>
          <p class="muted">自动搜索调用供应商的 OpenAI 兼容 /models 接口。百炼等平台可能不公开图像、视频、语音模型，可按控制台提供的模型 ID 手动添加。</p>
        </div>
        <el-button type="primary" :loading="discovering" :disabled="!modelManagerProvider?.has_api_key" @click="discoverModels">自动搜索模型</el-button>
      </div>
      <el-alert v-if="modelManagerProvider?.platform === 'seedance'" type="info" :closable="false" style="margin: 12px 0" title="Seedance 可启用文本、图像、视频和语音能力。模型目录按模型 ID/返回的模态信息分类；模型接口与模型 ID 需由 Seedance 账号实际开放。" />
      <el-alert v-if="!modelManagerProvider?.has_api_key" type="warning" :closable="false" title="此供应商尚未设置 API Key，自动搜索不可用；先编辑供应商填写密钥。" />
      <div class="add-model-row">
        <el-select v-model="newModelCapability" style="width: 140px">
          <el-option v-for="capability in capabilityOptions.filter((item) => modelManagerProvider?.capabilities?.includes(item.value))" :key="capability.value" :label="capability.label" :value="capability.value" />
        </el-select>
        <el-input v-model="newModelName" placeholder="输入模型 ID，例如 qwen-plus / wan2.6-t2v" clearable @keyup.enter="addModelConfig" />
        <el-button type="primary" @click="addModelConfig">添加模型</el-button>
      </div>
      <el-table v-loading="modelManagerLoading" :data="managedModels" empty-text="目录暂无模型。可以自动搜索，或在上方按能力手动添加。">
        <el-table-column label="能力" width="120">
          <template #default="{ row }">
            <el-select v-model="row.capability" size="small">
              <el-option v-for="capability in capabilityOptions.filter((item) => modelManagerProvider?.capabilities?.includes(item.value))" :key="capability.value" :label="capability.label" :value="capability.value" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="模型 ID" min-width="220">
          <template #default="{ row }"><el-input v-model="row.model_name" size="small" /></template>
        </el-table-column>
        <el-table-column label="模型计费参数 JSON（可选）" min-width="230">
          <template #default="{ row }">
            <el-input v-model="row.costHintText" size="small" :placeholder="costHintPlaceholder(row.capability)" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" align="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" link @click="saveModelConfig(row)">保存</el-button>
            <el-button size="small" type="danger" link @click="deleteModelConfig(row)">移除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer><el-button @click="modelManagerVisible = false">完成</el-button></template>
    </el-dialog>

    <el-dialog v-model="editVisible" title="编辑供应商" width="560px">
      <el-form label-position="top">
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="平台协议">
          <el-select v-model="form.platform" style="width: 100%">
            <el-option v-for="(preset, key) in presets" :key="key" :label="preset.name" :value="preset.platform" />
            <el-option label="自定义 OpenAI 兼容" value="custom" />
          </el-select>
        </el-form-item>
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
.model-selection-panel {
  margin-bottom: 20px;
  padding: 18px;
  border: 1px solid var(--panel-border, rgba(61, 214, 198, 0.18));
  border-radius: 12px;
  background: var(--panel-bg, rgba(12, 20, 40, 0.55));
}
.selection-heading h3 { margin: 0 0 4px; font-size: 16px; }
.selection-heading p { margin: 0; font-size: 13px; }
.selection-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 16px; }
.selection-row { min-width: 0; padding: 14px; border: 1px solid var(--line); border-radius: 10px; background: rgba(255,255,255,.025); }
.selection-label { display: flex; align-items: center; gap: 8px; }
.selection-controls { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; margin-top: 12px; }
.catalog-section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 24px 0 14px; }
.catalog-section-head h3 { margin: 0 0 4px; font-size: 16px; }
.catalog-section-head p { margin: 0; font-size: 13px; }
.catalog-toolbar { display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; margin-bottom: 16px; }
.catalog-toolbar p { margin: 6px 0 0; max-width: 520px; line-height: 1.55; }
.add-model-row { display: grid; grid-template-columns: 140px minmax(180px, 1fr) auto; gap: 10px; margin: 16px 0; }
@media (max-width: 760px) {
  .selection-grid { grid-template-columns: 1fr; }
  .selection-grid { grid-template-columns: 1fr; }
  .catalog-toolbar { flex-direction: column; }
  .add-model-row { grid-template-columns: 1fr; }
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
.provider-card.dragging { opacity: .55; }
.provider-drag-handle {
  flex: 0 0 auto;
  width: 26px;
  height: 34px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  color: var(--text-secondary, #8b9bb4);
  background: transparent;
  font-size: 21px;
  line-height: 1;
  cursor: grab;
  touch-action: none;
}
.provider-drag-handle:hover { color: var(--el-color-primary); background: rgba(64, 158, 255, .1); }
.provider-drag-handle:active { cursor: grabbing; }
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
