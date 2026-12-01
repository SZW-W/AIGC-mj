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
  await ElMessageBox.prompt(`彻底删除后不可恢复，请输入项目名「${row.name}」确认`, '彻底删除项目', {
    type: 'error',
    inputValidator: (value: string) => value === row.name || '项目名不一致',
  })
  await projectApi.purge(row.id)
  ElMessage.success('已彻底删除')
  load()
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
