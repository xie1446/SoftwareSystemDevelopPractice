<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { get } from '../api/http'
import { useTablePage } from '../composables/useTablePage'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import Chart from '../components/Chart.vue'
import type { EChartsOption } from 'echarts'
import type { Page, PlanStatsRow, RunRow } from '../types'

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
    plan_rate: number
    actual_rate: number
    students: number
    unadmitted: number
    admit_rate: number
    reasons: Array<{ code: string; title: string; count: number; share?: number }>
  }>('/stats/overview', { run_id: runId.value })
})

const levels = useAsync(async () => {
  if (!runId.value) return null
  return get<{
    caliber: Record<string, string>
    school: Array<Record<string, unknown>>
    school_batch: Array<Record<string, unknown>>
    school_batch_category: Array<Record<string, unknown>>
    plan: PlanStatsRow[]
  }>('/stats/levels', { run_id: runId.value })
})

const levelTab = ref<'school' | 'school_batch' | 'school_batch_category' | 'plan'>('school')
const levelRows = computed<Array<Record<string, unknown>>>(() => {
  const d = levels.data.value
  if (!d) return []
  if (levelTab.value === 'plan') return d.plan as unknown as Array<Record<string, unknown>>
  return d[levelTab.value] ?? []
})

const score = useAsync(async () => {
  if (!runId.value) return { items: [] as Array<{ bucket: number; admitted: number; unadmitted: number }>, gradient: [] as Array<Record<string, unknown>> }
  return get<{
    items: Array<{ bucket: number; admitted: number; unadmitted: number }>
    gradient: Array<Record<string, unknown>>
  }>('/stats/score-distribution', { run_id: runId.value, bucket: 10 })
})

const inversion = useAsync(async () => {
  if (!runId.value) return { items: [] as Array<Record<string, unknown>>, count: 0 }
  return get<{ items: Array<Record<string, unknown>>; count: number }>('/stats/inversion', {
    run_id: runId.value
  })
})

// 淘汰原因下钻
const drill = ref<{
  open: boolean
  code: string
  title: string
  total: number
  page: number
  size: number
  items: Array<Record<string, unknown>>
}>({ open: false, code: '', title: '', total: 0, page: 1, size: 50, items: [] })
const drillLoading = ref(false)
let drillSequence = 0

function resetDrill() {
  drillSequence++
  drillLoading.value = false
  drill.value.open = false
  drill.value.items = []
}

async function openReason(code: string, title: string, page = 1) {
  if (!runId.value) return
  const id = ++drillSequence
  drillLoading.value = true
  try {
    const d = await get<{ code: string; title: string; total: number; page: number; size: number; items: Array<Record<string, unknown>> }>(
      `/stats/reasons/${code}/students`, { run_id: runId.value, page, size: 50 }
    )
    if (id === drillSequence) drill.value = { open: true, ...d }
  } catch (error) {
    if (id === drillSequence) {
      ElMessage.error(error instanceof Error ? error.message : '未录取考生清单加载失败')
    }
  } finally {
    if (id === drillSequence) drillLoading.value = false
  }
}

async function loadAll() {
  if (!runId.value) return
  resetDrill()
  for (const request of [overview, levels, score, inversion]) request.reset()
  await Promise.all([overview.run(), levels.run(), score.run(), inversion.run()])
}

function onSelectRun(val: number) {
  runId.value = val
  void router.replace({ path: '/stats', query: { run_id: String(val) } })
  void loadAll()
}

function text(v: unknown) {
  return v === null || v === undefined || v === '' ? '无' : String(v)
}

const scoreOption = computed<EChartsOption>(() => {
  const rows = score.data.value?.items ?? []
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

const gradientOption = computed<EChartsOption>(() => {
  const rows = score.data.value?.gradient ?? []
  return {
    tooltip: { trigger: 'axis' },
    legend: { top: 0 },
    grid: { left: 48, right: 16, top: 38, bottom: 48 },
    xAxis: { type: 'category', data: rows.map((r) => String(r.label ?? '')), axisLabel: { rotate: 20, fontSize: 10 } },
    yAxis: { type: 'value', name: '人数', minInterval: 1 },
    series: [
      { name: '已录取', type: 'bar', stack: 'total', data: rows.map((r) => Number(r.admitted ?? 0)) },
      { name: '未录取', type: 'bar', stack: 'total', data: rows.map((r) => Number(r.unadmitted ?? 0)) }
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
  if (runId.value) return
  const qId = Number(route.query.run_id)
  if (qId) {
    runId.value = qId
  } else {
    runId.value = viewableRuns.value[0]?.run_id ?? runList.data.value?.items[0]?.run_id ?? null
  }
  await loadAll()
})
const { page: levelPage, rows: levelRowsPage } = useTablePage(() => levelRows.value)
const { page: planPage, rows: planRowsPage } = useTablePage(() => levels.data.value?.plan)
const { page: inversionPage, rows: inversionRowsPage } = useTablePage(() => inversion.data.value?.items)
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
          <el-button v-if="runId" @click="router.push(`/results?run_id=${runId}`)">结果查询</el-button>
        </div>
        <span class="muted">支持切换任意历史运行快照进行对比分析</span>
      </div>
    </div>

    <PageState :loading="overview.loading.value" :error="overview.error.value" :empty="!overview.data.value">
      <template v-if="overview.data.value">
        <div class="card-grid">
          <div class="metric">
            <div class="metric-label">计划初始总额</div>
            <div class="metric-value">{{ overview.data.value.init_quota }}</div>
            <div class="metric-sub">全市总计划（初始名额）</div>
          </div>
          <div class="metric">
            <div class="metric-label">调入 / 调出名额</div>
            <div class="metric-value">{{ overview.data.value.transfer_in }} / {{ overview.data.value.transfer_out }}</div>
            <div class="metric-sub">校内一二批结转到三批：调入合计 / 调出合计</div>
          </div>
          <div class="metric">
            <div class="metric-label">净有效招生计划</div>
            <div class="metric-value">{{ overview.data.value.eff_quota }}</div>
            <div class="metric-sub">初始 {{ overview.data.value.init_quota }} + 调入 {{ overview.data.value.transfer_in }} − 调出 {{ overview.data.value.transfer_out }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">已录取人数</div>
            <div class="metric-value">{{ overview.data.value.admitted }}</div>
            <div class="metric-sub">考生总数 {{ overview.data.value.students }} / 未录 {{ overview.data.value.unadmitted }}</div>
          </div>
          <div class="metric highlight">
            <div class="metric-label">净余额</div>
            <div class="metric-value">{{ overview.data.value.remain }}</div>
            <div class="metric-sub">净有效招生计划 {{ overview.data.value.eff_quota }} − 已录取 {{ overview.data.value.admitted }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">按计划录取率 / 按考生录取率</div>
            <div class="metric-value">{{ (overview.data.value.plan_rate * 100).toFixed(1) }}% / {{ (overview.data.value.admit_rate * 100).toFixed(1) }}%</div>
            <div class="metric-sub">按计划：录取 / 净有效名额；按考生：录取 / 考生总数</div>
          </div>
        </div>

        <el-alert type="info" :closable="false" show-icon style="margin-bottom: 16px">
          <template #title>
            名额口径说明：计划初始总额 <b>{{ overview.data.value.init_quota }}</b>，调入
            <b>{{ overview.data.value.transfer_in }}</b>、调出 <b>{{ overview.data.value.transfer_out }}</b>，
            <b>净有效招生计划 {{ overview.data.value.eff_quota }}</b>（初始 + 调入 − 调出，不再重复累加结转名额）。
            已录取 <b>{{ overview.data.value.admitted }}</b>，<b>净余额 {{ overview.data.value.remain }}</b>
            （净有效 − 已录取 = 初始 − 已录取，满足调出转入守恒）。
            按计划录取率 {{ (overview.data.value.plan_rate * 100).toFixed(1) }}%（录取 / 净有效计划），
            按考生录取率 {{ (overview.data.value.admit_rate * 100).toFixed(1) }}%（录取 / 考生总数）。
          </template>
        </el-alert>
      </template>
    </PageState>

    <div class="chart-grid" style="margin-bottom: 16px">
      <div class="section">
        <h3 class="section-title">分数段分布</h3>
        <Chart :option="scoreOption" />
      </div>
      <div class="section">
        <h3 class="section-title">梯度区间分布（按录取梯度档）</h3>
        <Chart :option="gradientOption" />
        <el-table :data="score.data.value?.gradient ?? []" size="small" style="margin-top: 8px">
          <el-table-column prop="grad_no" label="档" width="55" />
          <el-table-column prop="label" label="区间" min-width="130" />
          <el-table-column prop="low" label="下限" width="70" />
          <el-table-column prop="high" label="上限" width="70" />
          <el-table-column prop="admitted" label="已录取" width="80" />
          <el-table-column prop="unadmitted" label="未录取" width="80" />
        </el-table>
      </div>
    </div>

    <div class="section">
      <div class="row-between">
        <h3 class="section-title">淘汰原因分布与下钻</h3>
        <span class="muted">点击“查看考生”按原因码分页查看完整未录取考生清单</span>
      </div>
      <div class="chart-grid">
        <Chart :option="reasonOption" />
        <el-table :data="overview.data.value?.reasons ?? []" size="small">
          <el-table-column prop="code" label="原因码" width="80" />
          <el-table-column prop="title" label="含义" min-width="150" />
          <el-table-column prop="count" label="人数" width="75" />
          <el-table-column label="占比" width="85">
            <template #default="{ row }">{{ ((row.share ?? 0) * 100).toFixed(1) }}%</template>
          </el-table-column>
          <el-table-column label="下钻" width="100">
            <template #default="{ row }">
              <el-button link type="primary" :loading="drillLoading" @click="openReason(row.code, row.title)">查看考生</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <div class="section">
      <h3 class="section-title">四级统计（R-TJ-05）</h3>
      <el-tabs v-model="levelTab" type="border-card">
        <el-tab-pane label="学校总体" name="school" />
        <el-tab-pane label="学校 × 批次" name="school_batch" />
        <el-tab-pane label="学校 × 批次 × 类别" name="school_batch_category" />
        <el-tab-pane label="计划" name="plan" />
      </el-tabs>
      <p v-if="levels.data.value" class="muted">{{ levels.data.value.caliber[levelTab] }}</p>
      <PageState :loading="levels.loading.value" :error="levels.error.value" :empty="!levelRows.length">
        <el-table :data="levelRowsPage" size="small" max-height="420">
          <el-table-column v-if="levelTab !== 'school'" prop="batch" label="批次" width="65" />
          <el-table-column v-if="levelTab === 'plan'" label="计划" width="80">
            <template #default="{ row }">
              <router-link :to="`/plans/${row.plan_id}?run_id=${runId}`">{{ row.plan_id }}</router-link>
            </template>
          </el-table-column>
          <el-table-column label="学校" width="90">
            <template #default="{ row }">
              <router-link :to="`/schools/${row.school_id}/result?run_id=${runId}${row.batch ? `&batch=${row.batch}` : ''}`">
                {{ row.school_id }}
              </router-link>
            </template>
          </el-table-column>
          <el-table-column v-if="levelTab === 'plan' || levelTab === 'school_batch_category'" prop="category" label="类别" width="65" />
          <el-table-column v-if="levelTab === 'plan'" prop="junior_name" label="初中" min-width="110" />
          <el-table-column prop="plan_cnt" label="计划数" width="75" />
          <el-table-column prop="eff_quota" label="净有效名额" width="100" />
          <el-table-column prop="admitted" label="录取" width="70" />
          <el-table-column prop="remain" label="净余额" width="75" />
          <el-table-column label="最低分" width="80">
            <template #default="{ row }">{{ text(row.min_score) }}</template>
          </el-table-column>
          <el-table-column label="最低分同分序号" width="120">
            <template #default="{ row }">{{ text(row.min_score_tie_no) }}</template>
          </el-table-column>
          <el-table-column label="末位考生姓名" min-width="110">
            <template #default="{ row }">{{ text(row.last_student) }}</template>
          </el-table-column>
          <el-table-column label="末位考生编号" width="110">
            <template #default="{ row }">{{ text(row.last_student_id) }}</template>
          </el-table-column>
          <el-table-column label="末位总分" width="85">
            <template #default="{ row }">{{ text(row.last_score) }}</template>
          </el-table-column>
          <el-table-column label="末位志愿序号" width="105">
            <template #default="{ row }">{{ text(row.last_vol_no) }}</template>
          </el-table-column>
          <el-table-column label="末位同分序号" width="105">
            <template #default="{ row }">{{ text(row.last_tie_no) }}</template>
          </el-table-column>
        </el-table>
        <el-pagination v-if="(levelRows?.length ?? 0) > 50" v-model:current-page="levelPage"
          :total="levelRows?.length ?? 0" :page-size="50" layout="total, prev, pager, next" />
      </PageState>
    </div>

    <div class="section">
      <h3 class="section-title">计划明细（净有效名额 + 最低分 / 末位考生）</h3>
      <PageState :loading="levels.loading.value" :error="levels.error.value" :empty="!levels.data.value?.plan.length">
        <el-table :data="planRowsPage" size="small" max-height="420">
          <el-table-column label="ID" width="70">
            <template #default="{ row }">
              <router-link :to="`/plans/${row.plan_id}?run_id=${runId}`">{{ row.plan_id }}</router-link>
            </template>
          </el-table-column>
          <el-table-column prop="school_id" label="学校" width="75" />
          <el-table-column prop="batch" label="批次" width="65" />
          <el-table-column prop="category" label="类别" width="65" />
          <el-table-column prop="junior_name" label="初中" min-width="110" />
          <el-table-column prop="init_quota" label="初始" width="70" />
          <el-table-column prop="transfer_in" label="转入" width="70" />
          <el-table-column prop="transfer_out" label="转出" width="70" />
          <el-table-column prop="eff_quota" label="净有效" width="70" />
          <el-table-column prop="admitted" label="录取" width="70" />
          <el-table-column prop="remain" label="净余额" width="75" />
          <el-table-column label="最低分" width="80">
            <template #default="{ row }">{{ text(row.min_score) }}</template>
          </el-table-column>
          <el-table-column label="最低分同分序号" width="120">
            <template #default="{ row }">{{ text(row.min_score_tie_no) }}</template>
          </el-table-column>
          <el-table-column label="末位考生" width="110">
            <template #default="{ row }">{{ text(row.last_student) }}</template>
          </el-table-column>
          <el-table-column label="末位分" width="80">
            <template #default="{ row }">{{ text(row.last_score) }}</template>
          </el-table-column>
          <el-table-column label="末位志愿" width="85">
            <template #default="{ row }">{{ text(row.last_vol_no) }}</template>
          </el-table-column>
          <el-table-column label="末位同分序号" width="115">
            <template #default="{ row }">{{ text(row.last_tie_no) }}</template>
          </el-table-column>
        </el-table>
        <el-pagination v-if="(levels.data.value?.plan?.length ?? 0) > 50" v-model:current-page="planPage"
          :total="levels.data.value?.plan?.length ?? 0" :page-size="50" layout="total, prev, pager, next" />
      </PageState>
    </div>

    <div class="section">
      <h3 class="section-title">倒挂分析（二批子计划 vs 三批统招，含末位考生）</h3>
      <PageState :loading="inversion.loading.value" :error="inversion.error.value"
        :empty="!inversion.data.value?.items.length" empty-text="没有倒挂记录">
        <el-table :data="inversionRowsPage" size="small">
          <el-table-column prop="school_id" label="学校" width="75" />
          <el-table-column prop="school_name" label="名称" min-width="120" />
          <el-table-column prop="junior_name" label="初中" min-width="120" />
          <el-table-column prop="plan_id" label="计划" width="70" />
          <el-table-column prop="quota" label="名额" width="65" />
          <el-table-column prop="min2" label="二批最低分" width="100" />
          <el-table-column prop="min3" label="三批最低分" width="100" />
          <el-table-column prop="diff" label="差值" width="75" />
          <el-table-column label="二批末位考生" min-width="130">
            <template #default="{ row }">{{ text(row.b2_last_student) }}（{{ text(row.b2_last_student_id) }}）</template>
          </el-table-column>
          <el-table-column label="二批末位分" width="100">
            <template #default="{ row }">{{ text(row.b2_last_score) }}</template>
          </el-table-column>
          <el-table-column label="二批末位志愿" width="105">
            <template #default="{ row }">{{ text(row.b2_last_vol_no) }}</template>
          </el-table-column>
          <el-table-column label="二批末位同分" width="105">
            <template #default="{ row }">{{ text(row.b2_last_tie_no) }}</template>
          </el-table-column>
          <el-table-column label="三批末位考生" min-width="130">
            <template #default="{ row }">{{ text(row.b3_last_student) }}（{{ text(row.b3_last_student_id) }}）</template>
          </el-table-column>
          <el-table-column label="三批末位分" width="100">
            <template #default="{ row }">{{ text(row.b3_last_score) }}</template>
          </el-table-column>
          <el-table-column label="三批末位志愿" width="105">
            <template #default="{ row }">{{ text(row.b3_last_vol_no) }}</template>
          </el-table-column>
          <el-table-column label="三批末位同分" width="105">
            <template #default="{ row }">{{ text(row.b3_last_tie_no) }}</template>
          </el-table-column>
        </el-table>
        <el-pagination v-if="(inversion.data.value?.items?.length ?? 0) > 50" v-model:current-page="inversionPage"
          :total="inversion.data.value?.items?.length ?? 0" :page-size="50" layout="total, prev, pager, next" />
      </PageState>
    </div>

    <el-dialog v-model="drill.open" @close="resetDrill" :title="`淘汰原因下钻 · ${drill.code} ${drill.title}`" width="820px">
      <p class="muted">共 {{ drill.total }} 名未录取考生</p>
      <el-table :data="drill.items" size="small" max-height="420">
        <el-table-column prop="student_id" label="考生" width="95" />
        <el-table-column prop="student_name" label="姓名" width="110" />
        <el-table-column prop="junior_id" label="初中" width="85" />
        <el-table-column prop="total_score" label="总分" width="80" />
        <el-table-column prop="tie_no" label="同分序号" width="90" />
        <el-table-column prop="reason_code" label="原因码" width="80" />
        <el-table-column prop="reason_title" label="原因" min-width="140" />
      </el-table>
      <el-pagination style="margin-top: 12px" layout="total, prev, pager, next"
        :total="drill.total" :page-size="drill.size" :current-page="drill.page"
        @current-change="(p: number) => openReason(drill.code, drill.title, p)" />
    </el-dialog>
  </div>
</template>