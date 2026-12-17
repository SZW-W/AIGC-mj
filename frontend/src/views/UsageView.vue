<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { DataAnalysis, Coin, Cpu, Clock, Wallet, VideoCamera } from '@element-plus/icons-vue'
import { usageApi } from '@/api'

const route = useRoute()
const projectId = computed(() => Number(route.params.id))
const groupBy = ref('day')
const days = ref(30)
const summary = ref<any>({ items: [], totals: {} })
const logs = ref<any[]>([])
const tab = ref('summary')

async function load() {
  const { data } = await usageApi.summary({ project_id: projectId.value, group_by: groupBy.value, days: days.value })
  summary.value = data
  const res = await usageApi.logs({ project_id: projectId.value, page_size: 100 })
  logs.value = res.data.items
}

onMounted(load)

function providerName(row: any) {
  return row.model_name || row.key
}

function fmtSec(v: any) {
  const n = Number(v || 0)
  return n >= 1 ? n.toFixed(1) : n
}

function fmtCost(v: any) {
  const n = Number(v || 0)
  return n.toFixed(2)
}
</script>

<template>
  <div class="page usage-page">
    <div class="page-head">
      <div>
        <h2 class="page-title">用量成本</h2>
        <div class="page-sub">按模型 / 供应商 / 用户 / 日期聚合，数据来自真实调用计量（演示降级不计费）</div>
      </div>
      <div class="toolbar" style="margin: 0">
        <el-select v-model="days" style="width: 120px" @change="load">
          <el-option label="近 7 天" :value="7" />
          <el-option label="近 30 天" :value="30" />
          <el-option label="近 90 天" :value="90" />
        </el-select>
      </div>
    </div>

    <!-- 核心成本卡 + 明细指标 -->
    <div class="usage-top">
      <!-- 成本主卡 -->
      <div class="cost-hero">
        <div class="cost-hero-icon">
          <el-icon :size="26"><Wallet /></el-icon>
        </div>
        <div class="cost-hero-info">
          <div class="cost-hero-label">估算成本</div>
          <div class="cost-hero-value">¥{{ fmtCost(summary.totals.cost) }}</div>
          <div class="cost-hero-sub">近 {{ days }} 天 · 按模型目录单价估算，非供应商账单 · 演示图不计费</div>
        </div>
        <div class="cost-hero-ring"></div>
      </div>

      <!-- 明细指标 -->
      <div class="usage-metrics">
        <div class="stat-card glow-teal">
          <div class="label"><el-icon><DataAnalysis /></el-icon> 调用次数</div>
          <div class="value">{{ summary.totals.calls || 0 }}</div>
        </div>
        <div class="stat-card glow-blue">
          <div class="label"><el-icon><Cpu /></el-icon> 输入 Token</div>
          <div class="value">{{ summary.totals.token_in || 0 }}</div>
        </div>
        <div class="stat-card glow-pink">
          <div class="label"><el-icon><Coin /></el-icon> 输出 Token</div>
          <div class="value">{{ summary.totals.token_out || 0 }}</div>
        </div>
        <div class="stat-card glow-teal2">
          <div class="label"><el-icon><Clock /></el-icon> 生成时长</div>
          <div class="value">{{ fmtSec(summary.totals.generated_sec) }}<span class="unit">秒</span></div>
        </div>
      </div>
    </div>

    <div class="panel">
      <el-tabs v-model="tab">
        <el-tab-pane label="聚合统计" name="summary">
          <div class="toolbar">
            <el-radio-group v-model="groupBy" @change="load">
              <el-radio-button value="day">按天</el-radio-button>
              <el-radio-button value="model">按模型</el-radio-button>
              <el-radio-button value="provider">按供应商</el-radio-button>
              <el-radio-button value="user">按用户</el-radio-button>
            </el-radio-group>
          </div>
          <el-table :data="summary.items" size="small">
            <el-table-column label="维度" min-width="200">
              <template #default="{ row }">{{ row.key }}</template>
            </el-table-column>
            <el-table-column prop="calls" label="调用次数" width="110" />
            <el-table-column prop="token_in" label="输入 Token" width="120" />
            <el-table-column prop="token_out" label="输出 Token" width="120" />
            <el-table-column prop="generated_sec" label="生成秒数" width="110" />
            <el-table-column label="成本(CNY)" width="110">
              <template #default="{ row }">¥{{ fmtCost(row.cost) }}</template>
            </el-table-column>
          </el-table>
          <div v-if="!summary.items.length" class="empty">暂无用量数据</div>
        </el-tab-pane>
        <el-tab-pane label="调用明细" name="logs">
          <el-table :data="logs" size="small">
            <el-table-column prop="id" label="ID" width="70" />
            <el-table-column prop="model_name" label="模型" width="180" />
            <el-table-column prop="capability" label="能力" width="90" />
            <el-table-column prop="token_in" label="输入" width="90" />
            <el-table-column prop="token_out" label="输出" width="90" />
            <el-table-column label="成本" width="100">
              <template #default="{ row }">¥{{ row.estimated_cost }}</template>
            </el-table-column>
            <el-table-column prop="created_at" label="时间" />
          </el-table>
          <div v-if="!logs.length" class="empty">暂无调用记录</div>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<style scoped>
.usage-page { max-width: 1280px; }

/* 顶部：成本主卡 + 明细指标 双栏 */
.usage-top {
  display: grid;
  grid-template-columns: 300px 1fr;
  gap: 14px;
  margin-bottom: 16px;
}

/* 成本主卡 */
.cost-hero {
  position: relative;
  overflow: hidden;
  border-radius: var(--radius);
  padding: 20px 22px;
  display: flex;
  align-items: center;
  gap: 16px;
  background:
    linear-gradient(135deg, rgba(183, 110, 240, 0.18) 0%, rgba(61, 214, 198, 0.10) 100%),
    rgba(8, 14, 28, 0.65);
  backdrop-filter: blur(18px) saturate(170%);
  -webkit-backdrop-filter: blur(18px) saturate(170%);
  border: 1px solid rgba(183, 110, 240, 0.35);
  box-shadow: 0 4px 24px rgba(0,0,0,0.4), 0 0 24px rgba(183,110,240,0.12);
}
.cost-hero-icon {
  width: 52px; height: 52px;
  flex-shrink: 0;
  border-radius: 14px;
  display: flex; align-items: center; justify-content: center;
  background: linear-gradient(135deg, var(--brand-pink), var(--brand));
  color: #071018;
  box-shadow: 0 0 20px rgba(183,110,240,0.4);
}
.cost-hero-label { font-size: 12px; color: var(--text-2); letter-spacing: 0.5px; }
.cost-hero-value {
  font-size: 30px;
  font-weight: 800;
  letter-spacing: -0.5px;
  margin: 4px 0 2px;
  background: linear-gradient(120deg, #e8f4ff, #d9b6ff 60%, #7ff5e7);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}
.cost-hero-sub { font-size: 11px; color: var(--muted); }
.cost-hero-ring {
  position: absolute;
  right: -40px; top: -40px;
  width: 140px; height: 140px;
  border-radius: 50%;
  border: 1px solid rgba(183,110,240,0.25);
}
.cost-hero-ring::after {
  content: '';
  position: absolute;
  inset: 18px;
  border-radius: 50%;
  border: 1px dashed rgba(61,214,198,0.25);
}

/* 明细指标区 */
.usage-metrics {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 14px;
}
.usage-metrics .stat-card .value { font-size: 24px; }
.usage-metrics .stat-card .value .unit {
  font-size: 12px;
  font-weight: 400;
  color: var(--muted);
  margin-left: 3px;
}
.stat-card.glow-teal::before { background: linear-gradient(90deg, transparent, var(--brand), transparent); }
.stat-card.glow-pink::before { background: linear-gradient(90deg, transparent, var(--brand-pink), transparent); }
.stat-card.glow-blue::before { background: linear-gradient(90deg, transparent, var(--brand-blue), transparent); }
.stat-card.glow-teal2::before { background: linear-gradient(90deg, transparent, var(--brand), transparent); }

@media (max-width: 1100px) {
  .usage-top { grid-template-columns: 1fr; }
  .usage-metrics { grid-template-columns: repeat(2, 1fr); }
}
</style>
