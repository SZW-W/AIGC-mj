<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { projectApi } from '@/api'

const loading = ref(false)
const rows = ref<any[]>([])

async function load() {
  loading.value = true
  try {
    const { data } = await projectApi.trash()
    rows.value = data
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function restore(row: any) {
  await projectApi.restore(row.id)
  ElMessage.success('已恢复')
  load()
}

async function purge(row: any) {
  try {
    await ElMessageBox.confirm(
      `永久删除「${row.name}」及其本地生成文件？此操作无法恢复。`,
      '彻底删除项目',
      { type: 'error', confirmButtonText: '永久删除', cancelButtonText: '取消' },
    )
    await projectApi.purge(row.id)
    ElMessage.success('项目及本地文件已彻底删除')
    await load()
  } catch (error: any) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error?.response?.data?.detail?.message || '删除失败，项目仍保留在回收站')
    }
  }
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2 class="page-title">回收站</h2>
        <div class="page-sub">删除的项目保留 30 天，超期自动清理</div>
      </div>
      <el-button @click="$router.push('/projects')">返回工作台</el-button>
    </div>
    <div class="panel" v-loading="loading">
      <el-table :data="rows" border>
        <el-table-column prop="name" label="项目名称" min-width="200" />
        <el-table-column prop="deleted_at" label="删除时间" width="180" />
        <el-table-column prop="days_left" label="剩余保留天数" width="130">
          <template #default="{ row }">
            <el-tag :type="row.days_left <= 7 ? 'danger' : 'info'">{{ row.days_left }} 天</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200">
          <template #default="{ row }">
            <el-button size="small" type="primary" link @click="restore(row)">恢复</el-button>
            <el-button size="small" type="danger" link @click="purge(row)">彻底删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!loading && !rows.length" class="empty">回收站为空</div>
    </div>
  </div>
</template>
