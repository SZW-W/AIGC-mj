<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { projectApi } from '@/api'
import { useProjectStore } from '@/stores/project'

const route = useRoute()
const store = useProjectStore()
const projectId = computed(() => Number(route.params.id))

const members = ref<any[]>([])
const loading = ref(false)
const addVisible = ref(false)
const addEmail = ref('')
const addRole = ref('editor')

const isOwner = computed(() => store.current?.role === 'owner')

async function load() {
  loading.value = true
  try {
    await store.load(projectId.value)
    const { data } = await projectApi.members(projectId.value)
    members.value = data
  } finally {
    loading.value = false
  }
}

onMounted(load)

async function addMember() {
  if (!addEmail.value.trim()) {
    ElMessage.warning('请输入成员邮箱')
    return
  }
  await projectApi.addMember(projectId.value, { email: addEmail.value, role: addRole.value })
  ElMessage.success('成员已添加')
  addVisible.value = false
  addEmail.value = ''
  await load()
}

async function changeRole(member: any, role: string) {
  await projectApi.updateMember(projectId.value, member.id, { role })
  ElMessage.success('角色已更新')
  await load()
}

async function remove(member: any) {
  await ElMessageBox.confirm(`移除成员 ${member.display_name || member.email}？`, '移除成员')
  await projectApi.removeMember(projectId.value, member.id)
  ElMessage.success('已移除')
  await load()
}
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="page-head">
      <div>
        <h2 class="page-title">成员与权限</h2>
        <div class="page-sub">owner 可管理，editor 可创作，viewer 只读 · 项目上限 20 人</div>
      </div>
      <el-button type="primary" :disabled="!isOwner" @click="addVisible = true">+ 添加成员</el-button>
    </div>

    <div class="panel">
      <el-table :data="members" border>
        <el-table-column prop="display_name" label="成员" min-width="160">
          <template #default="{ row }">
            <div style="display: flex; align-items: center; gap: 8px">
              <el-avatar :size="26">{{ (row.display_name || row.email || 'U').slice(0, 1) }}</el-avatar>
              {{ row.display_name || row.email }}
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="email" label="邮箱" min-width="200" />
        <el-table-column label="角色" width="150">
          <template #default="{ row }">
            <el-select
              :model-value="row.role"
              size="small"
              :disabled="!isOwner || row.role === 'owner'"
              @change="(v: string) => changeRole(row, v)"
            >
              <el-option label="所有者 owner" value="owner" />
              <el-option label="编辑者 editor" value="editor" />
              <el-option label="只读 viewer" value="viewer" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="加入时间" width="180" />
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button
              v-if="isOwner && row.role !== 'owner'"
              size="small"
              link
              type="danger"
              @click="remove(row)"
            >
              移除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!members.length" class="empty">暂无成员</div>
    </div>

    <el-dialog v-model="addVisible" title="添加成员" width="420px">
      <el-form label-position="top">
        <el-form-item label="成员邮箱（需已注册）">
          <el-input v-model="addEmail" placeholder="user@example.com" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="addRole" style="width: 100%">
            <el-option label="编辑者 editor" value="editor" />
            <el-option label="只读 viewer" value="viewer" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addVisible = false">取消</el-button>
        <el-button type="primary" @click="addMember">添加</el-button>
      </template>
    </el-dialog>
  </div>
</template>
