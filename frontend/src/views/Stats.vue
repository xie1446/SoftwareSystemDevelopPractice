<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { get } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import Chart from '../components/Chart.vue'
import type { EChartsOption } from 'echarts'
import type { Page, PlanRow, RunRow } from '../types'

const route = useRoute()
const router = useRouter()

const runId = ref<number | null>(null)
const runList = useAsync(() => get<Page<RunRow>>('/runs', { page: 1, size: 50 }))

const viewableRuns = computed(() => (runList.data.value?.items ?? []).filter((r) => r.viewable !== false && r.status === 2))

const overview = useAsync(async () => {
  if (!runId.value) return null
  return get<{
    plans: number
    init_quota: number
    transfer_in: number
    transfer_out: number
    eff_quota: number
    admitted: number
    remain: number
    booked_remain: number
    actual_remain: number
    rate: number
    actual_rate: number
    students: number
    unadmitted: number
    admit_rate: number
    reasons: Array<{ code: string; title: string; count: number }>
  }>('/stats/overview', { run_id: runId.value })
})

const plans = useAsync(async () => {
  if (!runId.value) return []
  const d = await get<{ items: PlanRow[] }>('/stats/plans', { run_id: runId.value })
  return d.items
})

const score = useAsync(async () => {
  if (!runId.value) return []
  const d = await get<{ items: Array<{ bucket: number; admitted: number; unadmitted: number }> }>(
    '/stats/score-distribution',
    { run_id: runId.value, bucket: 10 }
  )
  return d.items
})

const inversion = useAsync(async () => {
  if (!runId.value) return { items: [], count: 0 }
  return get<{ items: Array<Record<string, unknown>>; count: number }>('/stats/inversion', {
    run_id: runId.value
  })
})

async function loadAll() {
  if (!runId.value) return
  await Promise.all([overview.run(), plans.run(), score.run(), inversion.run()])
}

function onSelectRun(val: number) {
  runId.value = val
  void router.replace({ path: '/stats', query: { run_id: String(val) } })
  void loadAll()
}

const scoreOption = computed<EChartsOption>(() => {
  const rows = score.data.value ?? []
  return {
    tooltip: { trigger: 'axis' },
    legend: { top: 0 },
    grid: { left: 48, right: 16, top: 38, bottom: 32 },
    xAxis: { type: 'category', data: rows.map((r) => `${r.bucket}-${r.bucket + 9}`) },
    yAxis: { type: 'value', name: '人数', minInterval: 1 },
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

watch(
  () => route.query.run_id,
  (q) => {
    if (q) {
      const n = Number(q)
      if (n && n !== runId.value) {
        runId.value = n
        void loadAll()
      }
    }
  }
)

onMounted(async () => {
  await runList.run()
  const qId = Number(route.query.run_id)
  if (qId) {
    runId.value = qId
  } else {
    runId.value = viewableRuns.value[0]?.run_id ?? runList.data.value?.items[0]?.run_id ?? null
  }
  await loadAll()
})
</script>

<template>
  <div>
    <div class="section">
      <div class="row-between">
        <div class="toolbar" style="margin-bottom: 0">
          <span class="muted">统计运行记录</span>
          <el-select
            :model-value="runId ?? undefined"
            placeholder="请选择已完成运行"
            style="width: 340px"
            @change="onSelectRun"
          >
            <el-option
              v-for="r in viewableRuns"
              :key="r.run_id"
              :label="`R${r.run_id} · ${r.run_code}（${r.scope_text ?? `范围${r.scope_batch}`}，录取 ${r.admitted}）`"
              :value="r.run_id"
            />
          </el-select>
          <el-button v-if="runId" @click="router.push(`/runs/${runId}`)">查看该次录取明细</el-button>
        </div>
        <span class="muted">支持切换任意历史运行快照进行对比分析</span>
      </div>
    </div>

    <PageState :loading="overview.loading.value" :error="overview.error.value" :empty="!overview.data.value">
      <template v-if="overview.data.value">
        <div class="card-grid">
          <div class="metric">
            <div class="metric-label">初始招生名额</div>
            <div class="metric-value">{{ overview.data.value.init_quota }}</div>
            <div class="metric-sub">全市总计划（恒定）</div>
          </div>
          <div class="metric">
            <div class="metric-label">内部结转名额</div>
            <div class="metric-value">{{ overview.data.value.transfer_out }}</div>
            <div class="metric-sub">一、二批转入三批</div>
          </div>
          <div class="metric">
            <div class="metric-label">最终录取人数</div>
            <div class="metric-value">{{ overview.data.value.admitted }}</div>
            <div class="metric-sub">考生总数 {{ overview.data.value.students }} / 未录 {{ overview.data.value.unadmitted }}</div>
          </div>
          <div class="metric highlight">
            <div class="metric-label">实际剩余名额</div>
            <div class="metric-value">{{ overview.data.value.actual_remain }}</div>
            <div class="metric-sub">初始 {{ overview.data.value.init_quota }} − 录取 {{ overview.data.value.admitted }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">账面余额（含已转出）</div>
            <div class="metric-value">{{ overview.data.value.remain }}</div>
            <div class="metric-sub">有效 {{ overview.data.value.eff_quota }} − 录取 {{ overview.data.value.admitted }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">实际名额完成率</div>
            <div class="metric-value">{{ (overview.data.value.actual_rate * 100).toFixed(1) }}%</div>
            <div class="metric-sub">有效口径 {{ (overview.data.value.rate * 100).toFixed(1) }}%</div>
          </div>
        </div>

        <el-alert type="info" :closable="false" show-icon style="margin-bottom: 16px">
          <template #title>
            名额口径说明：全市初始名额 <b>{{ overview.data.value.init_quota }}</b>，其中一、二批向三批内部结转
            <b>{{ overview.data.value.transfer_out }}</b> 个名额（计划有效名额合计
            {{ overview.data.value.eff_quota }}）。按计划账面统计余额为
            <b>{{ overview.data.value.remain }}</b>，扣除已转出的 {{ overview.data.value.transfer_out }} 个名额后，
            <b>实际最终剩余名额为 {{ overview.data.value.actual_remain }}</b>（满足 初始名额 = 最终录取 + 实际剩余）。
          </template>
        </el-alert>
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
      <h3 class="section-title">计划明细（双口径余额）</h3>
      <PageState :loading="plans.loading.value" :error="plans.error.value" :empty="!plans.data.value?.length">
        <el-table :data="plans.data.value ?? []" size="small" max-height="420">
          <el-table-column prop="plan_id" label="ID" width="65" />
          <el-table-column prop="school_id" label="学校" width="75" />
          <el-table-column prop="batch" label="批次" width="65" />
          <el-table-column prop="category" label="类别" width="65" />
          <el-table-column prop="junior_name" label="初中" min-width="110" />
          <el-table-column prop="init_quota" label="初始" width="70" />
          <el-table-column prop="transfer_in" label="转入" width="70" />
          <el-table-column prop="transfer_out" label="转出" width="70" />
          <el-table-column prop="eff_quota" label="有效" width="70" />
          <el-table-column prop="admitted" label="录取" width="70" />
          <el-table-column prop="remain" label="账面余" width="75" />
          <el-table-column prop="actual_remain" label="实际余" width="75" />
          <el-table-column label="完成率" width="85">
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
