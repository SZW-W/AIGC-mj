<script setup lang="ts">
const model = defineModel<Record<string, string>>({ required: true })

const styleOptions = [
  '国风漫剧', '仙侠玄幻', '水墨国风', '新国风厚涂', '日系动画', '美式漫画',
  '写实电影感', '赛博朋克', '都市悬疑', '治愈绘本', '热血少年',
]

const fields = [
  { key: 'style', label: '整体风格', placeholder: '例如：新国风厚涂、电影级光影' },
  { key: 'character_style', label: '人物风格', placeholder: '留空则沿用整体风格；例如：国风半写实人物' },
  { key: 'costume_style', label: '服装风格', placeholder: '留空则沿用整体风格；例如：明制汉服、织物细节' },
  { key: 'scene_style', label: '场景风格', placeholder: '留空则沿用整体风格；例如：东方山水、体积雾' },
  { key: 'prop_style', label: '道具风格', placeholder: '留空则沿用整体风格；例如：古朴锻造、纹饰清晰' },
  { key: 'storyboard_style', label: '分镜画面风格', placeholder: '留空则沿用整体风格；例如：电影构图、动态镜头' },
]
</script>

<template>
  <el-form label-width="130px" class="style-profile-form">
    <el-form-item v-for="field in fields" :key="field.key" :label="field.label">
      <el-select
        v-model="model[field.key]"
        filterable
        allow-create
        default-first-option
        clearable
        reserve-keyword
        :placeholder="field.placeholder"
        style="width: min(100%, 520px)"
      >
        <el-option v-for="option in styleOptions" :key="option" :label="option" :value="option" />
      </el-select>
    </el-form-item>
    <el-form-item label="负面提示词">
      <el-input
        v-model="model.negative_prompt"
        type="textarea"
        :rows="2"
        maxlength="1000"
        show-word-limit
        placeholder="可选，例如：避免现代服饰、避免文字水印、避免多余肢体"
        style="max-width: 720px"
      />
    </el-form-item>
  </el-form>
  <div class="muted style-hint">分类风格留空时继承整体风格；保存后用于后续剧本、资产参考图和新生成的分镜，不会自动改写已有素材。</div>
</template>

<style scoped>
.style-profile-form { max-width: 900px; }
.style-hint { margin: 4px 0 0 130px; font-size: 12px; line-height: 1.6; }
@media (max-width: 640px) {
  .style-profile-form :deep(.el-form-item__label) { float: none; justify-content: flex-start; }
  .style-hint { margin-left: 0; }
}
</style>
