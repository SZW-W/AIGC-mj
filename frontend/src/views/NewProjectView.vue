<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { projectApi, scriptApi } from '@/api'
import { useProjectStore } from '@/stores/project'
import StyleProfileForm from '@/components/StyleProfileForm.vue'

const router = useRouter()
const store = useProjectStore()
const step = ref(0)
const submitting = ref(false)
const uploading = ref(false)

const form = ref({
  mode: 'pipeline',
  name: '',
  sourceType: 'inspiration',
  inspiration: '',
  novelText: '',
  novelName: '',
  needSplit: false,
  episode_count: 3,
  episode_duration_sec: 90,
  aspect_ratio: '9:16',
  style_profile: {
    style: '国风漫剧', character_style: '', costume_style: '', scene_style: '',
    prop_style: '', storyboard_style: '', negative_prompt: '',
  },
})

const canNext = computed(() => {
  if (step.value === 1) {
    return form.value.sourceType === 'inspiration'
      ? form.value.inspiration.trim().length > 0
      : form.value.novelText.trim().length > 0
  }
  if (step.value === 0) return true
  return true
})

async function onUpload(file: File) {
  uploading.value = true
  try {
    const { data } = await scriptApi.upload(file)
    form.value.novelText = data.text
    form.value.novelName = data.filename
    form.value.needSplit = data.need_split
    ElMessage.success(`已解析 ${data.chars} 字`)
  } catch {
    // handled
  } finally {
    uploading.value = false
  }
}

async function create() {
  if (!form.value.name.trim()) {
    ElMessage.warning('请填写项目名称')
    return
  }
  submitting.value = true
  try {
    const { data } = await projectApi.create({
      name: form.value.name,
      mode: form.value.mode,
      aspect_ratio: form.value.aspect_ratio,
      episode_count: form.value.episode_count,
      episode_duration_sec: form.value.episode_duration_sec,
      style_profile: form.value.style_profile,
    })
    if (form.value.sourceType === 'inspiration' && form.value.inspiration.trim()) {
      // 灵感通过 pinia store 内存传递到流水线页预填（不自动调用模型）
      store.pendingInspiration = { projectId: data.id, text: form.value.inspiration }
    }
    ElMessage.success('项目创建成功')
    router.push(`/projects/${data.id}/pipeline`)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="page" style="max-width: 1000px; margin: 0 auto">
    <div class="page-head">
      <div>
        <h2 class="page-title">新建项目</h2>
        <div class="page-sub">选择模式 → 输入内容 → 创作参数 → 确认创建</div>
      </div>
      <el-button @click="router.back()">返回</el-button>
    </div>

    <el-steps :active="step" finish-status="success" style="margin-bottom: 22px">
      <el-step title="选择模式" />
      <el-step title="输入内容" />
      <el-step title="创作参数" />
      <el-step title="确认创建" />
    </el-steps>

    <div class="panel" v-if="step === 0">
      <el-row :gutter="16">
        <el-col :span="12">
          <div class="mode-card" :class="{ active: form.mode === 'pipeline' }" @click="form.mode = 'pipeline'">
            <h3>流水线模式</h3>
            <p>向导式步骤条：剧本→资产→分镜→生成→编辑→导出，每一步手动触发、按需调用模型，资产确认与分镜确认两处集中人工把关。</p>
            <el-tag type="success" effect="plain">效率优先</el-tag>
          </div>
        </el-col>
        <el-col :span="12">
          <div class="mode-card" :class="{ active: form.mode === 'canvas' }" @click="form.mode = 'canvas'">
            <h3>智能画布模式</h3>
            <p>8 类节点（输入/剧本/解析/资产/分镜/生成/编辑/导出），支持分支、局部重跑、保存为模板，与流水线共享状态。</p>
            <el-tag effect="plain">可控优先</el-tag>
          </div>
        </el-col>
      </el-row>
      <el-form-item label="项目名称" style="margin-top: 18px">
        <el-input v-model="form.name" placeholder="例如：剑冢·第一季" maxlength="80" show-word-limit />
      </el-form-item>
    </div>

    <div class="panel" v-if="step === 1">
      <el-radio-group v-model="form.sourceType" style="margin-bottom: 16px">
        <el-radio-button value="inspiration">一句话灵感</el-radio-button>
        <el-radio-button value="novel">上传小说</el-radio-button>
      </el-radio-group>
      <div v-if="form.sourceType === 'inspiration'">
        <el-input
          v-model="form.inspiration"
          type="textarea"
          :rows="6"
          maxlength="500"
          show-word-limit
          placeholder="例如：少年剑客闯入宗门禁地，发现自己竟是三百年前剑冢的主人。"
        />
      </div>
      <div v-else>
        <el-upload
          drag
          :auto-upload="false"
          :show-file-list="false"
          accept=".txt,.md,.docx"
          :on-change="(file: any) => onUpload(file.raw)"
        >
          <div style="padding: 30px">
            <div style="font-size: 16px; margin-bottom: 8px">拖拽 TXT / MD / DOCX 到此处，或点击选择</div>
            <div class="muted">单文件 ≤ 20MB，单卷 ≤ 5 万字，总量 ≤ 100 万字</div>
          </div>
        </el-upload>
        <div v-if="uploading" class="muted" style="margin-top: 8px">解析中…</div>
        <div v-if="form.novelText" style="margin-top: 12px">
          <el-alert
            :type="form.needSplit ? 'warning' : 'success'"
            :closable="false"
            :title="`已加载：${form.novelName}（${form.novelText.length} 字）${form.needSplit ? '，超过 5 万字建议分卷' : ''}`"
          />
          <el-input v-model="form.novelText" type="textarea" :rows="8" style="margin-top: 10px" />
        </div>
      </div>
    </div>

    <div class="panel" v-if="step === 2">
      <el-form label-width="120px">
        <el-form-item label="集数">
          <el-input-number v-model="form.episode_count" :min="1" :max="30" />
          <span class="muted" style="margin-left: 10px">默认 30 集，内测建议 3-5 集快速出样片</span>
        </el-form-item>
        <el-form-item label="单集时长">
          <el-input-number v-model="form.episode_duration_sec" :min="30" :max="300" :step="15" />
          <span class="muted" style="margin-left: 10px">秒</span>
        </el-form-item>
        <el-form-item label="画幅">
          <el-radio-group v-model="form.aspect_ratio">
            <el-radio-button value="9:16">9:16 竖屏</el-radio-button>
            <el-radio-button value="16:9">16:9 横屏</el-radio-button>
            <el-radio-button value="1:1">1:1 方形</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <div class="style-section-label">画面风格</div>
        <StyleProfileForm v-model="form.style_profile" />
      </el-form>
    </div>

    <div class="panel" v-if="step === 3">
      <el-descriptions :column="2" border>
        <el-descriptions-item label="项目名称">{{ form.name }}</el-descriptions-item>
        <el-descriptions-item label="模式">{{ form.mode === 'pipeline' ? '流水线' : '智能画布' }}</el-descriptions-item>
        <el-descriptions-item label="内容来源">{{ form.sourceType === 'inspiration' ? '一句话灵感' : `小说：${form.novelName}` }}</el-descriptions-item>
        <el-descriptions-item label="集数 / 单集">{{ form.episode_count }} 集 / {{ form.episode_duration_sec }} 秒</el-descriptions-item>
        <el-descriptions-item label="画幅">{{ form.aspect_ratio }}</el-descriptions-item>
        <el-descriptions-item label="整体风格">{{ form.style_profile.style || '未设置' }}</el-descriptions-item>
        <el-descriptions-item label="人物 / 服装">{{ form.style_profile.character_style || '继承整体' }} / {{ form.style_profile.costume_style || '继承整体' }}</el-descriptions-item>
      </el-descriptions>
      <el-alert
        style="margin-top: 14px"
        type="info"
        :closable="false"
        title="创建后将进入流水线并自动填入灵感；剧本生成需手动点击「开始生成剧本」触发，调用外部模型才会产生实际费用。"
      />
    </div>

    <div style="display: flex; justify-content: space-between; margin-top: 18px">
      <el-button :disabled="step === 0" @click="step -= 1">上一步</el-button>
      <div>
        <el-button v-if="step < 3" type="primary" :disabled="!canNext" @click="step += 1">下一步</el-button>
        <el-button v-else type="primary" :loading="submitting" @click="create">确认创建</el-button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mode-card {
  border: 2px solid var(--line);
  border-radius: 12px;
  padding: 18px;
  cursor: pointer;
  height: 100%;
  transition: border-color 0.15s, background 0.15s;
}
.mode-card.active {
  border-color: var(--brand);
  background: #f2f8ff;
}
.mode-card h3 {
  margin: 0 0 8px;
}
.mode-card p {
  color: var(--muted);
  line-height: 1.7;
  font-size: 13px;
  min-height: 66px;
}
.style-section-label { font-weight: 600; margin: 20px 0 14px; }
</style>
