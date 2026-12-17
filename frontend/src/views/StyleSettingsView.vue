<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import StyleProfileForm from '@/components/StyleProfileForm.vue'
import { projectApi } from '@/api'
import { useProjectStore } from '@/stores/project'

const route = useRoute()
const router = useRouter()
const store = useProjectStore()
const loading = ref(false)
const saving = ref(false)
const profile = reactive<Record<string, string>>({
  style: '国风漫剧', character_style: '', costume_style: '', scene_style: '',
  prop_style: '', storyboard_style: '', negative_prompt: '',
})

async function load() {
  loading.value = true
  try {
    const { data } = await projectApi.get(Number(route.params.id))
    store.current = data
    Object.assign(profile, {
      style: '国风漫剧', character_style: '', costume_style: '', scene_style: '',
      prop_style: '', storyboard_style: '', negative_prompt: '',
      ...(data.style_profile || {}),
    })
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    const { data } = await projectApi.update(Number(route.params.id), { style_profile: { ...profile } })
    store.current = data
    ElMessage.success('项目风格已保存；后续生成将使用新风格')
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">项目风格</h2>
        <div class="page-sub">统一后续剧本、资产参考图和分镜的视觉方向，并可分别指定人物、服装等风格。</div>
      </div>
      <el-button @click="router.back()">返回</el-button>
    </div>
    <div class="panel">
      <StyleProfileForm v-model="profile" />
      <div class="actions">
        <el-button :disabled="!store.canEdit" type="primary" :loading="saving" @click="save">保存风格</el-button>
      </div>
      <el-alert v-if="!store.canEdit" type="info" :closable="false" title="当前账号只有查看权限，无法修改项目风格。" />
    </div>
  </div>
</template>

<style scoped>
.actions { margin: 22px 0 0 130px; }
@media (max-width: 640px) { .actions { margin-left: 0; } }
</style>
