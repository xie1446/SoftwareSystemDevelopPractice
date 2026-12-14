<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { exportUrl, get } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import Chart from '../components/Chart.vue'
import type { EChartsOption } from 'echarts'
import type { PlanRow, ResultData } from '../types'

const route = useRoute()
const runId = Number(route.params.id)

const result = useAsync(() => get<ResultData>(`/runs/${runId}/result`))
const overview = useAsync(() =>
  get<{ rate: number; admit_rate: number }>('/stats/overview', { run_id: runId })
)
const planStats = useAsync(async () => {
  const d = await get<{ items: PlanRow[] }>('/stats/plans', { run_id: runId })
  return d.items
})
const scoreDist = useAsync(async () => {
  const d = await get<{ items: Array<{ bucket: number; admitted: number; unadmitted: number }> }>(
    '/stats/score-distribution',
    { run_id: runId, bucket: 10 }
  )
  return d.items
})
const reasons = useAsync(async () => {
  const d = await get<{ items: Array<{ code: string; title: string; count: number }> }>('/stats/reasons', {
    run_id: runId
  })
  return d.items
})

const rateOption = computed<EChartsOption>(() => {
  const rows = [...(planStats.data.value ?? [])].sort((a, b) =>
    `${a.school_id}-${a.batch}`.localeCompare(`${b.school_id}-${b.batch}`)
  )
  return {
    tooltip: { trigger: 'axis' },
    grid: { left: 48, right: 16, top: 24, bottom: 64 },
    xAxis: {
      type: 'category',
      data: rows.map((r) => `${r.school_id}-B${r.batch}`),
      axisLabel: { rotate: 45, fontSize: 10 }
    },
    yAxis: { type: 'value', name: '完成率(%)', max: 100 },
    series: [
      {
        type: 'bar',
        data: rows.map((r) => Number((r.rate * 100).toFixed(1))),
        barMaxWidth: 26,
        itemStyle: { color: '#1f4e79' }
      }
    ]
  }
})

const scoreOption = computed<EChartsOption>(() => {
  const rows = scoreDist.data.value ?? []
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
  const rows = reasons.data.value ?? []
  return {
    tooltip: { trigger: 'item', formatter: '{b}: {c}（{d}%）' },
    legend: { bottom: 0, fontSize: 11 },
    series: [
      {
        type: 'pie',
        radius: ['38%', '64%'],
        center: ['50%', '44%'],
        data: rows.map((r) => ({ name: `${r.code} ${r.title}`, value: r.count })),
        label: { fontSize: 11 }
      }
    ]
  }
})

function displayScore(v: number | null | undefined) {
  return v === null || v === undefined ? '无' : v
}

function openExport(kind: string) {
  window.open(exportUrl(kind, runId), '_blank')
}

onMounted(() => {
  void result.run()
  void overview.run()
  void planStats.run()
  void scoreDist.run()
  void reasons.run()
})
</script>

<template>
  <div>
    <PageState :loading="result.loading.value" :error="result.error.value" :empty="!result.data.value">
      <template v-if="result.data.value">
        <div class="card-grid">
          <div class="metric">
            <div class="metric-label">计划数</div>
            <div class="metric-value">{{ result.data.value.totals.plans }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">有效名额</div>
            <div class="metric-value">{{ result.data.value.totals.eff }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">录取人数</div>
            <div class="metric-value">{{ result.data.value.totals.admitted }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">余额</div>
            <div class="metric-value">{{ result.data.value.totals.remain }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">名额完成率</div>
            <div class="metric-value">
              {{ overview.data.value ? (overview.data.value.rate * 100).toFixed(1) + '%' : '—' }}
            </div>
          </div>
        </div>

        <div class="section">
          <div class="row-between">
            <h3 class="section-title">学校 × 批次</h3>
            <div>
              <el-button v-for="k in ['summary', 'details', 'plans', 'students', 'reasons']" :key="k" size="small"
                @click="openExport(k)">
                导出 {{ k }}
              </el-button>
            </div>
          </div>
          <el-table :data="result.data.value.summary" size="small" max-height="360">
            <el-table-column prop="school_id" label="学校" width="90" />
            <el-table-column prop="batch" label="批次" width="70" />
            <el-table-column prop="plan_cnt" label="计划数" width="80" />
            <el-table-column prop="eff_quota" label="有效名额" width="90" />
            <el-table-column prop="admitted" label="录取" width="80" />
            <el-table-column prop="remain" label="余额" width="80" />
            <el-table-column label="最低分" width="90">
              <template #default="{ row }">{{ displayScore(row.min_score) }}</template>
            </el-table-column>
            <el-table-column prop="last_student" label="末位考生" width="100" />
            <el-table-column label="末位分" width="90">
              <template #default="{ row }">{{ displayScore(row.last_score) }}</template>
            </el-table-column>
          </el-table>
        </div>

        <div class="section">
          <h3 class="section-title">图表</h3>
          <div class="chart-grid">
            <div>
              <div class="muted">各计划名额完成率</div>
              <Chart :option="rateOption" />
            </div>
            <div>
              <div class="muted">分数分布（10 分一档）</div>
              <Chart :option="scoreOption" />
            </div>
            <div>
              <div class="muted">未录取原因分布</div>
              <Chart :option="reasonOption" />
            </div>
          </div>
        </div>

        <div class="section">
          <h3 class="section-title">录取明细</h3>
          <el-table :data="result.data.value.details" size="small" max-height="420">
            <el-table-column prop="batch" label="批次" width="70" />
            <el-table-column prop="grad_no" label="梯度" width="70" />
            <el-table-column prop="vol_no" label="志愿" width="70" />
            <el-table-column prop="plan_id" label="计划" width="70" />
            <el-table-column prop="school_id" label="学校" width="80" />
            <el-table-column prop="student_id" label="考生" width="90" />
            <el-table-column prop="student_name" label="姓名" width="100" />
            <el-table-column prop="total_score" label="总分" width="80" />
            <el-table-column prop="seq_no" label="顺序号" width="80" />
            <el-table-column label="轨迹" width="90">
              <template #default="{ row }">
                <router-link :to="`/students/${row.student_id}/track?run_id=${runId}`">查看</router-link>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div class="section">
          <h3 class="section-title">未录取</h3>
          <el-empty v-if="!result.data.value.unadmitted.length" description="全部考生均有录取" />
          <el-table v-else :data="result.data.value.unadmitted" size="small">
            <el-table-column prop="student_id" label="考生" width="100" />
            <el-table-column prop="student_name" label="姓名" width="120" />
            <el-table-column prop="total_score" label="总分" width="90" />
            <el-table-column prop="reason_code" label="主原因码" width="110" />
          </el-table>
        </div>

        <div class="section">
          <h3 class="section-title">C1—C5 断言</h3>
          <el-table :data="result.data.value.checks" size="small">
            <el-table-column prop="code" label="断言" width="110" />
            <el-table-column prop="title" label="含义" min-width="200" />
            <el-table-column label="结果" width="90">
              <template #default="{ row }">
                <el-tag :type="row.ok ? 'success' : 'danger'">{{ row.ok ? 'PASS' : 'FAIL' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="detail" label="明细" min-width="300" />
          </el-table>
        </div>
      </template>
    </PageState>
  </div>
</template>