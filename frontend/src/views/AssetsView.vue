<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { MagicStick, Picture } from '@element-plus/icons-vue'
import { assetApi, scriptApi, syncApi } from '@/api'

const route = useRoute()
const projectId = computed(() => Number(route.params.id))

const loading = ref(false)
const assets = ref<any[]>([])
const drafts = ref<any[]>([])
const activeType = ref('all')
const keyword = ref('')

const typeTabs = [
  { key: 'all', label: '全部' },
  { key: 'character', label: '人物' },
  { key: 'scene', label: '场景' },
  { key: 'prop', label: '道具' },
  { key: 'costume', label: '服装' },
  { key: 'voice', label: '音色' },
]

const createVisible = ref(false)
const newAsset = reactive({ type: 'character', name: '', canonical_prompt: '', source: 'original' })

const drawerVisible = ref(false)
const current = ref<any>(null)
const editForm = reactive({
  name: '',
  canonical_prompt: '',
  negative_prompt: '',
  change_note: '',
  source: 'original',
})
const versions = ref<any[]>([])
const versionsVisible = ref(false)

async function load() {
  loading.value = true
  try {
    const [a, d] = await Promise.all([
      assetApi.list(projectId.value, { type: activeType.value, keyword: keyword.value || undefined }),
      scriptApi.drafts(projectId.value),
    ])
    assets.value = a.data
    drafts.value = d.data
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function createAsset() {
  if (!newAsset.name.trim()) {
    ElMessage.warning('请填写资产名称')
    return
  }
  await assetApi.create({ project_id: projectId.value, ...newAsset })
  ElMessage.success('资产已创建')
  createVisible.value = false
  newAsset.name = ''
  newAsset.canonical_prompt = ''
  await load()
}

function openEdit(asset: any) {
  current.value = asset
  editForm.name = asset.name
  editForm.canonical_prompt = asset.canonical_prompt
  editForm.negative_prompt = asset.negative_prompt
  editForm.source = asset.source
  editForm.change_note = ''
  drawerVisible.value = true
}

async function saveEdit() {
  if (!editForm.change_note.trim()) {
    ElMessage.warning('修改说明必填')
    return
  }
  const payload = {
    name: editForm.name,
    canonical_prompt: editForm.canonical_prompt,
    negative_prompt: editForm.negative_prompt,
    source: editForm.source,
    change_note: editForm.change_note,
  }
  const { data } = await assetApi.update(current.value.id, payload)
  const impact = data.impact.affected_shot_count
  drawerVisible.value = false
  await load()
  if (!impact) {
    ElMessage.success('已保存新版本')
    return
  }
  const action = await ElMessageBox.confirm(
    `该资产被 ${impact} 个镜头引用，如何处理受影响镜头？`,
    '同步影响',
    {
      distinguishCancelAndClose: true,
      confirmButtonText: '立即整批重生成',
      cancelButtonText: '仅标记待同步',
      type: 'warning',
    },
  )
    .then(() => 'auto')
    .catch((action: string) => (action === 'cancel' ? 'confirm' : 'none'))
  if (action === 'none') return
  await syncApi.create({
    project_id: projectId.value,
    trigger_type: 'asset',
    trigger_id: current.value.id,
    strategy: action,
  })
  ElMessage.success(action === 'auto' ? '已提交重生成' : '已标记待同步')
  await load()
}

async function openVersions(asset: any) {
  current.value = asset
  const { data } = await assetApi.versions(asset.id)
  versions.value = data
  versionsVisible.value = true
}

async function rollback(version: any) {
  await assetApi.rollback(current.value.id, version.id)
  ElMessage.success('已回滚并生成新版本')
  versionsVisible.value = false
  await load()
}

async function uploadRef(file: File) {
  await assetApi.uploadReference(current.value.id, file)
  ElMessage.success('参考图已上传')
  const { data } = await assetApi.get(current.value.id)
  current.value = data
  await load()
}

// AI 生成参考图（每资产独立 loading）
const generating = reactive<Record<number, boolean>>({})
const batchRunning = ref(false)

const missingCount = computed(() =>
  filtered.value.filter((a: any) => !['voice', 'bgm'].includes(a.type) && !(a.reference_urls || []).length).length
)

async function generateBatch() {
  if (!missingCount.value) {
    ElMessage.info('所有资产都已有参考图')
    return
  }
  batchRunning.value = true
  try {
    const { data } = await assetApi.generateReferenceBatch({ project_id: projectId.value })
    if (data.total === 0) {
      ElMessage.info(data.message || '没有需要生成的资产')
    } else if (data.failed) {
      ElMessage.warning(`批量生成完成：成功 ${data.succeeded} 个，失败 ${data.failed} 个`)
    } else {
      ElMessage.success(`已批量生成 ${data.succeeded} 张参考图`)
    }
    await load()
  } catch {
    // 错误提示由拦截器统一处理
  } finally {
    batchRunning.value = false
  }
}

async function generateRef(asset: any) {
  if (!asset.canonical_prompt?.trim()) {
    ElMessage.warning('该资产没有标准提示词，请先编辑填写')
    return
  }
  generating[asset.id] = true
  try {
    const { data } = await assetApi.generateReference(asset.id)
    ElMessage.success('参考图已生成')
    if (current.value?.id === asset.id) current.value = data.asset
    await load()
  } catch {
    // 错误提示由拦截器统一处理
  } finally {
    generating[asset.id] = false
  }
}

async function confirmDraft(draft: any) {
  await scriptApi.confirmDraft(draft.id)
  ElMessage.success('已确认并创建资产')
  await load()
}

async function discardDraft(draft: any) {
  await scriptApi.discardDraft(draft.id)
  await load()
}

async function confirmAll() {
  await scriptApi.confirmBatch(projectId.value)
  ElMessage.success('已批量确认')
  await load()
}

async function archive(asset: any) {
  await ElMessageBox.confirm(`归档资产「${asset.name}」？`, '归档')
  await assetApi.remove(asset.id)
  await load()
}

const filtered = computed(() => assets.value)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">资产库</h2>
        <div class="page-sub">人物 / 场景 / 道具 / 服装 / 音色，版本链可回滚，改动自动计算影响范围</div>
      </div>
      <el-button :loading="batchRunning" :disabled="!missingCount" @click="generateBatch">
        {{ batchRunning ? '批量生成中…' : `批量生成缺图（${missingCount}）` }}
      </el-button>
      <el-button type="primary" @click="createVisible = true">+ 新建资产</el-button>
    </div>

    <div class="panel" v-if="drafts.length">
      <div class="toolbar" style="margin-bottom: 10px">
        <strong>待确认实体（{{ drafts.length }}）</strong>
        <span class="muted">低置信优先展示，确认后生成资产</span>
        <div style="flex: 1"></div>
        <el-button size="small" type="primary" @click="confirmAll">全部确认</el-button>
      </div>
      <el-table :data="drafts" size="small" border max-height="240">
        <el-table-column prop="entity_type" label="类型" width="100">
          <template #default="{ row }">
            <el-tag size="small">{{ row.entity_type }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" width="180" />
        <el-table-column prop="description" label="描述" />
        <el-table-column label="置信度" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.confidence < 0.85 ? 'warning' : 'success'">
              {{ (Number(row.confidence) * 100).toFixed(0) }}%
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150">
          <template #default="{ row }">
            <el-button size="small" link type="primary" @click="confirmDraft(row)">确认</el-button>
            <el-button size="small" link @click="discardDraft(row)">忽略</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="toolbar" style="margin-top: 16px">
      <el-radio-group v-model="activeType" @change="load">
        <el-radio-button v-for="t in typeTabs" :key="t.key" :value="t.key">{{ t.label }}</el-radio-button>
      </el-radio-group>
      <el-input v-model="keyword" placeholder="搜索资产名称" style="width: 220px" clearable @keyup.enter="load" @clear="load" />
    </div>

    <div v-if="!filtered.length" class="panel empty">
      暂无资产。先在剧本页“解析实体”，或手动新建。
    </div>
    <div v-else class="asset-grid">
      <div v-for="asset in filtered" :key="asset.id" class="asset-card">
        <div class="refs">
          <!-- 已有参考图：首图大图 + 缩略 -->
          <template v-if="(asset.reference_urls || []).length">
            <img class="ref-main" :src="asset.reference_urls[0]" alt="ref" />
            <div v-if="(asset.reference_urls || []).length > 1" class="ref-thumbs">
              <img v-for="(url, i) in asset.reference_urls.slice(1, 4)" :key="i" :src="url" alt="ref" />
              <span v-if="asset.reference_urls.length > 4" class="ref-more">+{{ asset.reference_urls.length - 4 }}</span>
            </div>
          </template>
          <!-- 无参考图：引导生成 -->
          <button v-else class="ref-empty" :disabled="generating[asset.id]" @click="generateRef(asset)">
            <template v-if="generating[asset.id]">
              <el-icon class="is-loading"><MagicStick /></el-icon>
              <span>AI 生成中…</span>
            </template>
            <template v-else>
              <el-icon :size="22"><Picture /></el-icon>
              <span class="ref-empty-title">AI 生成参考图</span>
              <span class="ref-empty-hint">基于标准提示词一键出图</span>
            </template>
          </button>
        </div>

        <div class="asset-head">
          <div class="asset-name">{{ asset.name }}</div>
          <div class="asset-tags">
            <el-tag size="small" effect="plain">{{ asset.type }}</el-tag>
            <el-tag size="small" type="info" effect="plain">v{{ asset.version_no }}</el-tag>
          </div>
          <el-dropdown>
            <el-button size="small" text>···</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item @click="openVersions(asset)">版本历史</el-dropdown-item>
                <el-dropdown-item @click="archive(asset)">归档</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>

        <div class="prompt">{{ asset.canonical_prompt || '（暂无提示词）' }}</div>

        <div class="asset-foot">
          <span class="muted">绑定镜头：{{ asset.bound_shot_count ?? '-' }}</span>
          <div class="foot-actions">
            <el-button size="small" :loading="!!generating[asset.id]"
              :icon="MagicStick" @click="generateRef(asset)">
              {{ (asset.reference_urls || []).length ? '再生成' : '生成' }}
            </el-button>
            <el-button size="small" type="primary" link @click="openEdit(asset)">编辑</el-button>
          </div>
        </div>
      </div>
    </div>

    <el-dialog v-model="createVisible" title="新建资产" width="520px">
      <el-form label-position="top">
        <el-form-item label="类型">
          <el-select v-model="newAsset.type" style="width: 100%">
            <el-option label="人物 character" value="character" />
            <el-option label="场景 scene" value="scene" />
            <el-option label="道具 prop" value="prop" />
            <el-option label="服装 costume" value="costume" />
            <el-option label="音色 voice" value="voice" />
          </el-select>
        </el-form-item>
        <el-form-item label="名称"><el-input v-model="newAsset.name" /></el-form-item>
        <el-form-item label="标准提示词（可留空自动生成）">
          <el-input v-model="newAsset.canonical_prompt" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="版权来源">
          <el-select v-model="newAsset.source" style="width: 100%">
            <el-option label="原创 original" value="original" />
            <el-option label="授权 licensed" value="licensed" />
            <el-option label="第三方 third_party" value="third_party" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" @click="createAsset">创建</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="drawerVisible" title="编辑资产" size="520px">
      <template v-if="current">
        <el-form label-position="top">
          <el-form-item label="名称"><el-input v-model="editForm.name" /></el-form-item>
          <el-form-item label="标准提示词">
            <el-input v-model="editForm.canonical_prompt" type="textarea" :rows="4" />
          </el-form-item>
          <el-form-item label="负向提示词">
            <el-input v-model="editForm.negative_prompt" type="textarea" :rows="2" />
          </el-form-item>
          <el-form-item label="修改说明（必填）">
            <el-input v-model="editForm.change_note" placeholder="例如：统一发色为银白" />
          </el-form-item>
          <el-form-item label="参考图">
            <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 8px">
              <img v-for="(u, i) in current.reference_urls || []" :key="i" :src="u" style="width: 72px; height: 72px; object-fit: cover; border-radius: 6px" />
            </div>
            <div style="display: flex; gap: 8px">
              <el-button size="small" :loading="!!generating[current.id]" :icon="MagicStick" @click="generateRef(current)">
                AI 生成参考图
              </el-button>
              <el-upload :auto-upload="false" :show-file-list="false" accept="image/*" :on-change="(f: any) => uploadRef(f.raw)">
                <el-button size="small">上传参考图</el-button>
              </el-upload>
            </div>
          </el-form-item>
        </el-form>
        <div class="muted">当前版本 v{{ current.version_no }} · 绑定镜头 {{ current.bound_shot_count ?? 0 }}</div>
      </template>
      <template #footer>
        <el-button @click="drawerVisible = false">取消</el-button>
        <el-button type="primary" @click="saveEdit">保存为新版本</el-button>
      </template>
    </el-drawer>

    <el-dialog v-model="versionsVisible" title="版本历史" width="640px">
      <el-table :data="versions" border size="small">
        <el-table-column prop="version_no" label="版本" width="80" />
        <el-table-column prop="change_note" label="修改说明" />
        <el-table-column prop="created_at" label="时间" width="170" />
        <el-table-column label="操作" width="100">
          <template #default="{ row, $index }">
            <el-button v-if="$index !== 0" size="small" link type="primary" @click="rollback(row)">回滚</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<style scoped>
.asset-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  gap: 16px;
}
.asset-card {
  background: var(--panel-bg, rgba(12, 20, 40, 0.55));
  backdrop-filter: blur(14px) saturate(160%);
  -webkit-backdrop-filter: blur(14px) saturate(160%);
  border: 1px solid var(--panel-border, rgba(61, 214, 198, 0.18));
  border-radius: 12px;
  padding: 12px 14px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  transition: border-color .2s, transform .18s, box-shadow .2s;
}
.asset-card:hover {
  border-color: var(--panel-border-bright, rgba(61, 214, 198, 0.38));
  transform: translateY(-2px);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
}

/* 参考图区 */
.refs {
  display: flex;
  gap: 6px;
  height: 150px;
  border-radius: 10px;
  overflow: hidden;
}
.refs img {
  object-fit: cover;
  border-radius: 8px;
  border: 1px solid var(--panel-border, rgba(61, 214, 198, 0.18));
  background: rgba(6, 12, 28, 0.6);
}
.ref-main {
  width: 150px;
  height: 150px;
  flex-shrink: 0;
}
.ref-thumbs {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  position: relative;
}
.ref-thumbs img {
  width: 100%;
  height: 31px;
}
.ref-more {
  position: absolute;
  right: 4px;
  bottom: 4px;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: rgba(0, 0, 0, 0.55);
  color: #d8e6f5;
}

/* 无图引导态 */
.ref-empty {
  width: 100%;
  height: 100%;
  border: 1.5px dashed var(--panel-border-bright, rgba(61, 214, 198, 0.38));
  border-radius: 10px;
  background: rgba(61, 214, 198, 0.05);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  color: var(--brand, #3dd6c6);
  cursor: pointer;
  transition: background .2s, border-color .2s;
  font-size: 13px;
}
.ref-empty:hover:not(:disabled) {
  background: rgba(61, 214, 198, 0.12);
  box-shadow: 0 0 18px rgba(61, 214, 198, 0.12);
}
.ref-empty:disabled { cursor: wait; opacity: 0.85; }
.ref-empty-title { font-weight: 600; }
.ref-empty-hint { font-size: 11px; color: var(--muted, #5d6f8d); }

.asset-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.asset-name {
  font-weight: 600;
  font-size: 15px;
  color: var(--text, #e8f4ff);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.asset-tags { display: flex; gap: 5px; margin-left: auto; }

.prompt {
  font-size: 12px;
  color: var(--text-2, #9fb6d8);
  line-height: 1.6;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 38px;
}
.asset-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-top: 1px dashed var(--panel-border, rgba(61, 214, 198, 0.18));
  padding-top: 8px;
}
.foot-actions { display: flex; align-items: center; gap: 4px; }
</style>
