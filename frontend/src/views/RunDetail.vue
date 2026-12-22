<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { exportUrl, get } from '../api/http'
import { useTablePage } from '../composables/useTablePage'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import Chart from '../components/Chart.vue'
import type { EChartsOption } from 'echarts'
import type { Page, PlanRow, ResultData } from '../types'

const route = useRoute()
const router = useRouter()
const runId = computed(() => Number(route.params.id))

const result = useAsync(() => get<ResultData>(`/runs/${runId.value}/result`, { include_lists: false }))
// 两份名单独立翻页，切换运行时回到第一页。
function useRoster(kind: 'details' | 'unadmitted') {
  const page = ref(1)
  const request = useAsync(() => get<Page<ResultData[typeof kind][number]>>(
    `/runs/${runId.value}/result/${kind}`, { page: page.value, size: 50 }
  ))
  function load(next: number) {
    page.value = next
    void request.run()
  }
  return { ...request, page, load }
}

const admitted = useRoster('details')
const unadmitted = useRoster('unadmitted')
const overview = useAsync(() =>
  get<{ rate: number; plan_rate: number; actual_rate: number; admit_rate: number; remain: number; transfer_out: number; transfer_in: number; reasons: Array<{ code: string; title: string; count: number }> }>(
    '/stats/overview',
    { run_id: runId.value }
  )
)
const planStats = useAsync(async () => {
  const d = await get<{ plan: PlanRow[] }>('/stats/levels', { run_id: runId.value })
  return d.plan
})
const scoreDist = useAsync(async () => {
  const d = await get<{ items: Array<{ bucket: number; admitted: number; unadmitted: number }> }>(
    '/stats/score-distribution',
    { run_id: runId.value, bucket: 10 }
  )
  return d.items
})
const quotaSummary = computed(() => {
  const r = result.data.value
  if (!r) return null
  if (r.quota_summary) return r.quota_summary
  const t = r.totals
  return {
    plans: t.plans,
    init_quota: t.init,
    transfer_in: t.tin,
    transfer_out: t.tin,
    eff_quota: t.eff,
    admitted: t.admitted,
    remain: t.remain,
    booked_remain: t.remain,
    actual_remain: t.remain,
    rate: t.eff ? t.admitted / t.eff : 0,
    plan_rate: t.eff ? t.admitted / t.eff : 0,
    actual_rate: t.eff ? t.admitted / t.eff : 0,
    admit_rate: 0
  }
})

const rateOption = computed<EChartsOption>(() => {
  const rows = planRowsPage.value
  return {
    tooltip: { trigger: 'axis' },
    grid: { left: 48, right: 16, top: 38, bottom: 76 },
    xAxis: {
      type: 'category',
      data: rows.map((r) => `${r.school_id}-B${r.batch}${r.junior_id ? '-' + r.junior_id : ''}`),
      axisLabel: { rotate: 45, fontSize: 10, interval: 'auto' }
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
        data: rows.map((r) => ({ name: `${r.code} ${r.title}`, value: r.count })),
        label: { fontSize: 11 }
      }
    ]
  }
})

const exportFmt = ref<'csv' | 'xlsx'>('csv')
const exportKinds = ['summary', 'details', 'plans', 'students', 'reasons', 'score_distribution', 'inversion']

function displayScore(v: number | null | undefined) {
  return v === null || v === undefined || (v as unknown) === '' ? '无' : v
}

function openExport(kind: string) {
  window.open(exportUrl(kind, runId.value, exportFmt.value), '_blank')
}

function loadAll() {
  // 各区域独立返回，切换运行后先移除旧图表和名单。
  for (const request of [result, admitted, unadmitted, overview, planStats, scoreDist]) {
    request.reset()
  }
  void result.run()
  admitted.load(1)
  unadmitted.load(1)
  void overview.run()
  void planStats.run()
  void scoreDist.run()
}

watch(runId, loadAll)
onMounted(loadAll)
const { page: planPage, rows: planRowsPage } = useTablePage(() => planStats.data.value)
const { page: summaryPage, rows: summaryRowsPage } = useTablePage(() => result.data.value?.summary)
</script>

<template>
  <div>
    <PageState :loading="result.loading.value" :error="result.error.value" :empty="!result.data.value">
      <template v-if="result.data.value && quotaSummary">
        <div class="section">
          <div class="row-between">
            <div>
              <b>R{{ result.data.value.run.run_id }} · {{ result.data.value.run.run_code }}</b>
              <el-tag size="small" style="margin-left: 8px">
                {{ result.data.value.run.scope_text ?? `范围 ${result.data.value.run.scope_batch}` }}
              </el-tag>
              <el-tag v-if="result.data.value.run.continue_from" size="small" type="info" style="margin-left: 6px">
                衔接自 R{{ result.data.value.run.continue_from }}
              </el-tag>
              <span v-if="result.data.value.run.completed_batches?.length" class="muted" style="margin-left: 8px">
                已覆盖批次：{{ result.data.value.run.completed_batches.map((b) => `第${b}批`).join(' → ') }}
              </span>
            </div>
            <div>
              <el-button size="small" @click="router.push(`/stats?run_id=${runId}`)">在统计页查看</el-button>
              <el-button size="small" @click="router.push('/runs')">返回运行列表</el-button>
            </div>
          </div>
        </div>

        <div class="card-grid">
          <div class="metric">
            <div class="metric-label">计划初始总额</div>
            <div class="metric-value">{{ quotaSummary.init_quota }}</div>
            <div class="metric-sub">计划数 {{ quotaSummary.plans }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">调入 / 调出名额</div>
            <div class="metric-value">{{ quotaSummary.transfer_in }} / {{ quotaSummary.transfer_out }}</div>
            <div class="metric-sub">净有效招生计划 {{ quotaSummary.eff_quota }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">已录取人数</div>
            <div class="metric-value">{{ quotaSummary.admitted }}</div>
            <div class="metric-sub">未录取 {{ unadmitted.data.value?.total ?? '—' }} 人</div>
          </div>
          <div class="metric highlight">
            <div class="metric-label">净余额</div>
            <div class="metric-value">{{ quotaSummary.remain }}</div>
            <div class="metric-sub">净有效 {{ quotaSummary.eff_quota }} − 已录取 {{ quotaSummary.admitted }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">按计划录取率</div>
            <div class="metric-value">{{ (quotaSummary.rate * 100).toFixed(1) }}%</div>
            <div class="metric-sub">录取 / 净有效招生计划</div>
          </div>
          <div class="metric">
            <div class="metric-label">按考生录取率</div>
            <div class="metric-value">
              {{ (((overview.data.value?.admit_rate ?? 0) * 100)).toFixed(1) }}%
            </div>
            <div class="metric-sub">录取 / 考生总数（与按计划口径区分）</div>
          </div>
        </div>

        <div class="section">
          <div class="row-between">
            <h3 class="section-title">学校 × 批次</h3>
            <div>
              <el-radio-group v-model="exportFmt" size="small" style="margin-right: 8px">
                <el-radio-button value="csv">CSV</el-radio-button>
                <el-radio-button value="xlsx">XLSX</el-radio-button>
              </el-radio-group>
              <el-button v-for="k in exportKinds" :key="k" size="small"
                @click="openExport(k)">
                导出 {{ k }}
              </el-button>
            </div>
          </div>
          <el-table :data="summaryRowsPage" size="small" max-height="360">
            <el-table-column label="学校" width="90">
              <template #default="{ row }">
                <router-link :to="`/schools/${row.school_id}/result?run_id=${runId}&batch=${row.batch}`">
                  {{ row.school_id }}
                </router-link>
              </template>
            </el-table-column>
            <el-table-column label="批次" width="75">
              <template #default="{ row }">
                <router-link :to="`/schools/${row.school_id}/result?run_id=${runId}&batch=${row.batch}`">
                  第{{ row.batch }}批
                </router-link>
              </template>
            </el-table-column>
            <el-table-column prop="plan_cnt" label="计划数" width="75" />
            <el-table-column prop="eff_quota" label="净有效名额" width="95" />
            <el-table-column prop="admitted" label="录取" width="70" />
            <el-table-column prop="transfer_out" label="转出" width="70" />
            <el-table-column prop="remain" label="净余额" width="75" />
            <el-table-column label="最低分" width="80">
              <template #default="{ row }">{{ displayScore(row.min_score) }}</template>
            </el-table-column>
            <el-table-column label="末位考生" width="120">
              <template #default="{ row }">
                {{ row.last_student === '无' || !row.last_student ? '无' : `${row.last_student}（${row.last_student_id ?? ''}）` }}
              </template>
            </el-table-column>
            <el-table-column label="末位分" width="80">
              <template #default="{ row }">{{ displayScore(row.last_score) }}</template>
            </el-table-column>
          </el-table>
          <el-pagination v-if="(result.data.value?.summary?.length ?? 0) > 50" v-model:current-page="summaryPage"
            :total="result.data.value?.summary?.length ?? 0" :page-size="50" layout="total, prev, pager, next" />
        </div>

        <div class="section">
          <h3 class="section-title">计划级统计（可跳转计划名单）</h3>
          <el-table :data="planRowsPage" size="small" max-height="360">
            <el-table-column label="计划" width="90">
              <template #default="{ row }">
                <router-link :to="`/plans/${row.plan_id}?run_id=${runId}`">{{ row.plan_id }}</router-link>
              </template>
            </el-table-column>
            <el-table-column prop="school_id" label="学校" width="75" />
            <el-table-column prop="batch" label="批次" width="65" />
            <el-table-column prop="category" label="类别" width="65" />
            <el-table-column prop="junior_name" label="初中" min-width="110" />
            <el-table-column prop="eff_quota" label="有效" width="70" />
            <el-table-column prop="admitted" label="录取" width="70" />
            <el-table-column prop="remain" label="余额" width="70" />
            <el-table-column prop="min_score" label="最低分" width="80" />
            <el-table-column prop="min_score_tie_no" label="最低分同分序号" width="120" />
            <el-table-column prop="last_student" label="末位考生" width="110" />
            <el-table-column prop="last_score" label="末位分" width="80" />
            <el-table-column prop="last_vol_no" label="末位志愿" width="85" />
            <el-table-column prop="last_tie_no" label="末位同分序号" width="115" />
          </el-table>
          <el-pagination v-if="(planStats.data.value?.length ?? 0) > 50" v-model:current-page="planPage"
            :total="planStats.data.value?.length ?? 0" :page-size="50" layout="total, prev, pager, next" />
        </div>

        <div class="section">
          <h3 class="section-title">图表</h3>
          <div class="chart-grid">
            <div>
              <div class="muted">各计划名额完成率（计划表第 {{ planPage }} 页）</div>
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
          <PageState :loading="admitted.loading.value" :error="admitted.error.value">
            <el-table :data="admitted.data.value?.items ?? []" size="small" max-height="420">
              <el-table-column prop="batch" label="批次" width="70" />
              <el-table-column prop="grad_no" label="梯度" width="70" />
              <el-table-column prop="vol_no" label="志愿" width="70" />
              <el-table-column label="计划" width="80">
                <template #default="{ row }">
                  <router-link :to="`/plans/${row.plan_id}?run_id=${runId}`">{{ row.plan_id }}</router-link>
                </template>
              </el-table-column>
              <el-table-column label="学校" width="90">
                <template #default="{ row }">
                  <router-link :to="`/schools/${row.school_id}/result?run_id=${runId}&batch=${row.batch}`">
                    {{ row.school_id }}
                  </router-link>
                </template>
              </el-table-column>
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
            <el-pagination v-if="admitted.data.value" :total="admitted.data.value.total"
              :current-page="admitted.page.value" :page-size="50" layout="total, prev, pager, next, jumper"
              @current-change="admitted.load" />
          </PageState>
        </div>

        <div class="section">
          <h3 class="section-title">未录取</h3>
          <PageState :loading="unadmitted.loading.value" :error="unadmitted.error.value">
            <el-table :data="unadmitted.data.value?.items ?? []" size="small">
              <el-table-column prop="student_id" label="考生" width="100" />
              <el-table-column prop="student_name" label="姓名" width="120" />
              <el-table-column prop="total_score" label="总分" width="90" />
              <el-table-column prop="reason_code" label="主原因码" width="110" />
            </el-table>
            <el-pagination v-if="unadmitted.data.value" :total="unadmitted.data.value.total"
              :current-page="unadmitted.page.value" :page-size="50" layout="total, prev, pager, next, jumper"
              @current-change="unadmitted.load" />
          </PageState>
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
