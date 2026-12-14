<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import Chart from '../components/Chart.vue'
import type { EChartsOption } from 'echarts'
import type { Page, PlanRow, RunRow } from '../types'

const runId = ref<number | null>(null)

async function latestRun(): Promise<number> {
  const d = await get<Page<RunRow>>('/runs', { page: 1, size: 1 })
  return d.items[0]?.run_id ?? 0
}

const overview = useAsync(async () => {
  runId.value = runId.value ?? (await latestRun())
  return get<{
    plans: number
    init_quota: number
    eff_quota: number
    admitted: number
    remain: number
    rate: number
    students: number
    unadmitted: number
    admit_rate: number
    reasons: Array<{ code: string; title: string; count: number }>
  }>('/stats/overview', { run_id: runId.value })
})

const plans = useAsync(async () => {
  runId.value = runId.value ?? (await latestRun())
  const d = await get<{ items: PlanRow[] }>('/stats/plans', { run_id: runId.value })
  return d.items
})

const score = useAsync(async () => {
  runId.value = runId.value ?? (await latestRun())
  const d = await get<{ items: Array<{ bucket: number; admitted: number; unadmitted: number }> }>(
    '/stats/score-distribution',
    { run_id: runId.value, bucket: 10 }
  )
  return d.items
})

const inversion = useAsync(async () => {
  runId.value = runId.value ?? (await latestRun())
  return get<{ items: Array<Record<string, unknown>>; count: number }>('/stats/inversion', {
    run_id: runId.value
  })
})

const scoreOption = computed<EChartsOption>(() => {
  const rows = score.data.value ?? []
  return {
    tooltip: { trigger: 'axis' },
    legend: { top: 0 },
    grid: { left: 48, right: 16, top: 36, bottom: 32 },
    xAxis: { type: 'category', data: rows.map((r) => `${r.bucket}-${r.bucket + 9}`) },
    yAxis: { type: 'value', name: '人数' },
    series: [
      { name: '已录取', type: 'bar', stack: 'total', data: rows.map((r) => r.admitted) },
      { name: '未录取', type: 'bar', stack: 'total', data: rows.map((r) => r.unadmitted) }
    ]
  }
})

const reasonOption = computed<EChartsOption>(() => {
  const rows = overview.data.value?.reasons ?? []
  return {
    tooltip: { trigger: 'item', formatter: '{b}: {c}（{d}%）' },
    legend: { bottom: 0, fontSize: 11 },
    series: [
      {
        type: 'pie',
        radius: ['38%', '64%'],
        center: ['50%', '44%'],
        data: rows.map((r) => ({ name: `${r.code} ${r.title}`, value: r.count }))
      }
    ]
  }
})

onMounted(() => {
  void overview.run()
  void plans.run()
  void score.run()
  void inversion.run()
})
</script>

<template>
  <div>
    <PageState :loading="overview.loading.value" :error="overview.error.value" :empty="!overview.data.value">
      <template v-if="overview.data.value">
        <div class="card-grid">
          <div class="metric"><div class="metric-label">计划数</div><div class="metric-value">{{ overview.data.value.plans }}</div></div>
          <div class="metric"><div class="metric-label">初始名额</div><div class="metric-value">{{ overview.data.value.init_quota }}</div></div>
          <div class="metric"><div class="metric-label">有效名额</div><div class="metric-value">{{ overview.data.value.eff_quota }}</div></div>
          <div class="metric"><div class="metric-label">录取人数</div><div class="metric-value">{{ overview.data.value.admitted }}</div></div>
          <div class="metric"><div class="metric-label">余额</div><div class="metric-value">{{ overview.data.value.remain }}</div></div>
          <div class="metric"><div class="metric-label">名额完成率</div><div class="metric-value">{{ (overview.data.value.rate * 100).toFixed(1) }}%</div></div>
          <div class="metric"><div class="metric-label">考生总数</div><div class="metric-value">{{ overview.data.value.students }}</div></div>
          <div class="metric"><div class="metric-label">未录取</div><div class="metric-value">{{ overview.data.value.unadmitted }}</div></div>
        </div>
      </template>
    </PageState>

    <div class="chart-grid" style="margin-bottom: 16px">
      <div class="section">
        <h3 class="section-title">分数分布</h3>
        <Chart :option="scoreOption" />
      </div>
      <div class="section">
        <h3 class="section-title">原因分布</h3>
        <Chart :option="reasonOption" />
      </div>
    </div>

    <div class="section">
      <h3 class="section-title">计划明细</h3>
      <PageState :loading="plans.loading.value" :error="plans.error.value" :empty="!plans.data.value?.length">
        <el-table :data="plans.data.value ?? []" size="small" max-height="420">
          <el-table-column prop="plan_id" label="ID" width="70" />
          <el-table-column prop="school_id" label="学校" width="80" />
          <el-table-column prop="batch" label="批次" width="70" />
          <el-table-column prop="category" label="类别" width="70" />
          <el-table-column prop="junior_name" label="初中" min-width="120" />
          <el-table-column prop="eff_quota" label="有效" width="80" />
          <el-table-column prop="admitted" label="录取" width="80" />
          <el-table-column prop="remain" label="余额" width="80" />
          <el-table-column label="完成率" width="100">
            <template #default="{ row }">{{ (row.rate * 100).toFixed(1) }}%</template>
          </el-table-column>
        </el-table>
      </PageState>
    </div>

    <div class="section">
      <h3 class="section-title">倒挂分析（二批子计划 vs 三批统招）</h3>
      <PageState :loading="inversion.loading.value" :error="inversion.error.value"
        :empty="!inversion.data.value?.items.length" empty-text="没有倒挂记录">
        <el-table :data="inversion.data.value?.items ?? []" size="small">
          <el-table-column prop="school_id" label="学校" width="90" />
          <el-table-column prop="school_name" label="名称" min-width="130" />
          <el-table-column prop="junior_name" label="初中" min-width="130" />
          <el-table-column prop="plan_id" label="计划" width="80" />
          <el-table-column prop="quota" label="名额" width="80" />
          <el-table-column prop="min2" label="二批最低分" width="110" />
          <el-table-column prop="min3" label="三批最低分" width="110" />
          <el-table-column prop="diff" label="差值" width="90" />
        </el-table>
      </PageState>
    </div>
  </div>
</template>