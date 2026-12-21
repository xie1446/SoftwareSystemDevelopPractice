<script setup lang="ts">
import { computed, markRaw, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { get, post, ApiError } from '../api/http'
import { useAsync } from '../composables/useAsync'
import { useMetaStore } from '../stores/meta'
import PageState from '../components/PageState.vue'
import type { CheckRow, PlanRow, PrecheckRow, QuotaSummary, RunRow } from '../types'

interface RunResponse {
  run_id: number
  rounds: number
  admitted: number
  batch_admitted?: number
  completed_batches?: number[]
  continue_from?: number | null
  totals: Record<string, number>
  quota_summary?: QuotaSummary
  checks: CheckRow[]
  precheck: PrecheckRow[]
}

const SCOPE_OPTIONS = [
  { value: 0, label: '完整投档（第1→4批）' },
  { value: 1, label: '第1批 · 自主招生' },
  { value: 2, label: '第2批 · 名额分配（含结转）' },
  { value: 3, label: '第3批 · 统招' },
  { value: 4, label: '第4批 · 统招' }
]

const BATCH_STEPS = [
  { batch: 1, title: '第1批 自招', desc: '按校内考核排名录取，校验 L/计划控制线' },
  { batch: 2, title: '第2批 名额分配', desc: '初中学校隔离投档，结束后一二批余额结转三批' },
  { batch: 3, title: '第3批 统招', desc: '全区梯度投档（含一二批结转名额）' },
  { batch: 4, title: '第4批 统招', desc: '第四批统招梯度投档' }
]

const router = useRouter()
const meta = useMetaStore()

const defaultCtrlText = computed(() => {
  const c = meta.current
  if (!c) return '-'
  const vals = [c.ctrl_b1, c.ctrl_b2, c.ctrl_b3, c.ctrl_b4]
  if (vals.every((x) => x === vals[0])) return String(vals[0] ?? '-')
  return `一${vals[0]} / 二${vals[1]} / 三${vals[2]} / 四${vals[3]}`
})

const runCode = ref('2027-V1-R01')
const selectedScope = ref<number>(0)

function nextRunCode(items: RunRow[], suffix = ''): string {
  const maxId = items.reduce((m, r) => Math.max(m, r.run_id), 0)
  const base = `${meta.year}-V${meta.ver}-R${String(maxId + 1).padStart(2, '0')}`
  return suffix ? `${base}-${suffix}` : base
}

const runs = useAsync(async () => {
  await meta.load()
  const d = await get<{ items: RunRow[] }>('/runs', { page: 1, size: 20 })
  runCode.value = nextRunCode(d.items)
  return d
})

const precheck = useAsync(async () => {
  await meta.load()
  return post<{ items: PrecheckRow[]; blocking: PrecheckRow[]; passed: boolean }>('/precheck', {
    year: meta.year,
    ver: meta.ver
  })
})

const plans = useAsync(async () => {
  await meta.load()
  const d = await get<{ items: PlanRow[] }>('/plans', { year: meta.year, ver: meta.ver })
  // 计划列表只做只读汇总和分页展示，避免 Vue 为 1.6 万条计划逐项建立深层响应式代理。
  return markRaw(d.items)
})

const latest = computed<RunRow | null>(() => runs.data.value?.items[0] ?? null)

const activeCompletedBatches = computed<number[]>(() => {
  const r = latest.value
  if (!r || r.status !== 2) return []
  return r.completed_batches ?? (r.scope_batch === 0 ? [1, 2, 3, 4] : [r.scope_batch])
})

const nextSequentialBatch = computed<number | null>(() => {
  const r = latest.value
  if (!r || r.status !== 2 || !r.viewable) return null
  const done = activeCompletedBatches.value
  if (!done.length || done.includes(4)) return null
  const maxB = Math.max(...done)
  return maxB >= 1 && maxB < 4 ? maxB + 1 : null
})

interface ProgressData {
  admitted: number
  status: number
  status_text: string
  last_round: unknown
  current_batch?: number | null
  current_grad?: number | null
  current_vol?: number | null
  current_plan_id?: number | null
  current_action?: string | null
  current_student_id?: string | null
  current_quota_before?: number | null
  current_quota_after?: number | null
  current_remain?: number | null
  stage?: string
  rounds?: number
  updated_at?: string
  note?: string
}

const progress = ref<ProgressData | null>(null)
const running = ref(false)
const runError = ref<ApiError | null>(null)
const result = ref<RunResponse | null>(null)
let timer: number | null = null

const blockedItems = computed(() => {
  const d = runError.value?.detail as { blocking?: PrecheckRow[] } | null
  return d?.blocking ?? []
})

const balancePage = ref(1)
const balanceSize = ref(50)
const balanceTotal = computed(() => plans.data.value?.length ?? 0)

const balanceSummary = computed(() => {
  const rows = plans.data.value ?? []
  let init = 0
  let tin = 0
  let tout = 0
  let eff = 0
  let admitted = 0
  let remain = 0
  let actualRemain = 0
  for (const p of rows) {
    init += p.init_quota
    tin += p.transfer_in
    tout += p.transfer_out ?? 0
    eff += p.eff_quota
    admitted += p.admitted
    remain += p.remain
    actualRemain += p.actual_remain ?? p.remain
  }
  return { init, tin, tout, eff, admitted, remain, actualRemain }
})

const pagedBalanceRows = computed(() => {
  const rows = plans.data.value ?? []
  const start = (balancePage.value - 1) * balanceSize.value
  return rows.slice(start, start + balanceSize.value).map((p) => ({
    ...p,
    transfer_out: p.transfer_out ?? 0,
    actual_remain: p.actual_remain ?? p.remain,
    label: `${p.school_id}-B${p.batch}-${p.category}${p.junior_id ? '-' + p.junior_id : ''}`
  }))
})

watch(balanceSize, () => {
  balancePage.value = 1
})

watch(balanceTotal, (total) => {
  const maxPage = Math.max(1, Math.ceil(total / balanceSize.value))
  if (balancePage.value > maxPage) balancePage.value = maxPage
})

function stopPolling() {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

async function pollProgress(runId: number) {
  try {
    const p = await get<ProgressData>(`/runs/${runId}/progress`)
    progress.value = p
    if (p.status !== 1) stopPolling()
  } catch {
    stopPolling()
  }
}

async function pollLatestRunning() {
  try {
    const d = await get<{ items: RunRow[] }>('/runs', { page: 1, size: 5 })
    const run = d.items.find((r) => r.status === 1) ?? d.items[0]
    if (run) await pollProgress(run.run_id)
  } catch {
    // 轮询失败不打断用户操作
  }
}

async function executeRun(options: { scope: number; continueFrom?: number | null; code?: string }) {
  const scopeLabel = SCOPE_OPTIONS.find((o) => o.value === options.scope)?.label ?? `第${options.scope}批`
  const isContinue = options.continueFrom !== undefined && options.continueFrom !== null
  const confirmMsg = isContinue
    ? `将衔接运行 R${options.continueFrom} 的已录取名单与结转状态，继续执行「${scopeLabel}」，历史快照将自动保留。是否继续？`
    : `将按 ${meta.year}-V${meta.ver} 开启新运行并执行「${scopeLabel}」（历史运行记录与快照将保留可回看），是否继续？`

  try {
    await ElMessageBox.confirm(confirmMsg, isContinue ? '衔接执行下一批' : '执行投档', {
      type: isContinue ? 'info' : 'warning',
      confirmButtonText: '执行',
      cancelButtonText: '取消'
    })
  } catch {
    return
  }

  running.value = true
  runError.value = null
  result.value = null
  progress.value = null
  const code = (options.code ?? runCode.value).trim() || nextRunCode(runs.data.value?.items ?? [])
  try {
    const payload: Record<string, unknown> = {
      year: meta.year,
      ver: meta.ver,
      run_code: code,
      scope: options.scope
    }
    if (isContinue) {
      payload.continue_from = options.continueFrom
    }
    const p = post<RunResponse>('/runs', payload)
    p.then(() => undefined).catch(() => undefined)
    timer = window.setInterval(() => {
      void pollLatestRunning()
    }, 1000)
    const r = await p
    result.value = r
    stopPolling()
    await Promise.all([runs.run(), plans.run()])
    const batchTip = r.batch_admitted !== undefined ? `（本批新增 ${r.batch_admitted} 人，累计 ${r.admitted} 人）` : `（录取 ${r.admitted} 人）`
    ElMessage.success(`运行 R${r.run_id} 完成：${r.rounds} 轮 ${batchTip}`)
    // 若已完成全部批次则自动跳转结果页；分批中途停留在控制台方便继续衔接下一批
    if (options.scope === 0 || options.scope === 4) {
      await router.push(`/runs/${r.run_id}`)
    }
  } catch (e) {
    runError.value = e as ApiError
    ElMessage.error(`${runError.value.code} · ${runError.value.message}`)
  } finally {
    running.value = false
    stopPolling()
  }
}

function doRun() {
  return executeRun({ scope: selectedScope.value })
}

function doContinueNext() {
  if (!latest.value || !nextSequentialBatch.value) return
  const nextB = nextSequentialBatch.value
  const code = nextRunCode(runs.data.value?.items ?? [], `B${nextB}`)
  return executeRun({ scope: nextB, continueFrom: latest.value.run_id, code })
}

function stepStatus(batch: number): 'finish' | 'process' | 'wait' {
  const done = activeCompletedBatches.value
  if (done.includes(batch)) return 'finish'
  if (nextSequentialBatch.value === batch) return 'process'
  return 'wait'
}

function tagType(ok: boolean) {
  return ok ? 'success' : 'danger'
}

onMounted(async () => {
  await meta.load()
  await Promise.all([runs.run(), precheck.run(), plans.run()])
  if (latest.value?.status === 1) {
    void pollProgress(latest.value.run_id)
    timer = window.setInterval(() => {
      if (latest.value) void pollProgress(latest.value.run_id)
    }, 2000)
  }
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <div>
    <PageState :loading="meta.current === null && runs.loading.value" :error="runs.error.value">
      <div class="card-grid">
        <div class="metric">
          <div class="metric-label">最低控制线 L</div>
          <div class="metric-value">{{ meta.current?.base_l ?? '-' }}</div>
        </div>
        <div class="metric">
          <div class="metric-label">第一梯度线 G1</div>
          <div class="metric-value">{{ meta.current?.base_g1 ?? '-' }}</div>
        </div>
        <div class="metric">
          <div class="metric-label">梯度步长 Δ</div>
          <div class="metric-value">{{ meta.current?.grad_step ?? '-' }}</div>
        </div>
        <div class="metric">
          <div class="metric-label">梯度档数 K</div>
          <div class="metric-value">{{ meta.current?.grad_cnt ?? '-' }}</div>
        </div>
        <div class="metric">
          <div class="metric-label">默认计划控制线（仅生成，默认=L）</div>
          <div class="metric-value">{{ defaultCtrlText }}</div>
        </div>
      </div>
      <p class="muted" style="margin-top: -4px">
        注意：默认计划控制线仅用于生成计划，默认等于 L，四批一致时只显示一个值，<b>不是各批次录取分数线</b>；
        实际投档门槛：一、二批取 max(L, 各计划控制线)，三、四批取 L。各计划最低录取分请以统计/结果页为准。
      </p>

      <div class="section">
        <h3 class="section-title">分批连续投档进度</h3>
        <el-steps :active="activeCompletedBatches.length" align-center finish-status="success" style="margin-bottom: 14px">
          <el-step
            v-for="s in BATCH_STEPS"
            :key="s.batch"
            :title="s.title"
            :description="s.desc"
            :status="stepStatus(s.batch)"
          />
        </el-steps>

        <div v-if="latest && nextSequentialBatch" style="margin-bottom: 12px">
          <el-alert type="info" :closable="false" show-icon style="margin-bottom: 10px">
            <template #title>
              最近运行 <b>R{{ latest.run_id }}（{{ latest.run_code }}）</b> 已完成第
              {{ activeCompletedBatches.join('、') }} 批（累计录取 {{ latest.admitted }} 人），可无缝衔接继续执行下一步：
            </template>
          </el-alert>
          <div class="toolbar" style="margin-bottom: 0">
            <el-button type="success" :loading="running" @click="doContinueNext">
              衔接 R{{ latest.run_id }} 执行第 {{ nextSequentialBatch }} 批
            </el-button>
            <el-button @click="router.push(`/runs/${latest.run_id}`)">查看当前批结果</el-button>
          </div>
        </div>

        <h3 class="section-title" style="margin-top: 8px">开启新投档</h3>
        <div class="toolbar">
          <span class="muted">运行号</span>
          <el-input v-model="runCode" style="width: 210px" maxlength="40" />
          <span class="muted">执行范围</span>
          <el-select v-model="selectedScope" style="width: 220px">
            <el-option v-for="o in SCOPE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
          <el-button type="primary" :loading="running" @click="doRun">
            {{ selectedScope === 0 ? '执行完整投档' : `执行第 ${selectedScope} 批` }}
          </el-button>
          <el-button @click="precheck.run()">重新预检</el-button>
          <span v-if="latest" class="muted">
            最近运行 R{{ latest.run_id }} · {{ latest.scope_text ?? `范围${latest.scope_batch}` }} · {{ latest.status_text }}
          </span>
        </div>

        <el-alert v-if="runError" type="error" :closable="false" show-icon>
          <template #title>{{ runError.code }} · {{ runError.message }}</template>
          <div v-if="blockedItems.length" class="mono">
            阻塞项：
            <span v-for="b in blockedItems" :key="b.code">{{ b.code }}（{{ b.rows }} 行） </span>
          </div>
        </el-alert>

        <div v-if="progress" class="progress-panel" style="margin-top: 12px">
          <div class="toolbar" style="margin-bottom: 6px">
            <el-tag>状态：{{ progress.status_text }}</el-tag>
            <el-tag type="success">已录：{{ progress.admitted }}</el-tag>
            <el-tag v-if="progress.current_batch">当前批次：第 {{ progress.current_batch }} 批</el-tag>
            <el-tag v-if="progress.current_grad">当前梯度：第 {{ progress.current_grad }} 档</el-tag>
            <el-tag v-if="progress.current_vol">当前志愿序号：{{ progress.current_vol }}</el-tag>
            <el-tag v-if="progress.current_plan_id">当前计划：{{ progress.current_plan_id }}</el-tag>
            <el-tag v-if="progress.current_action">{{ progress.current_action }}</el-tag>
            <span v-if="progress.updated_at" class="muted">更新于 {{ progress.updated_at }}</span>
          </div>
          <div class="muted">
            当前考生：{{ progress.current_student_id ?? '-' }} ｜
            投档前余额：{{ progress.current_quota_before ?? '-' }} →
            投档后余额：{{ progress.current_quota_after ?? '-' }} ｜
            当前计划剩余：{{ progress.current_remain ?? '-' }} ｜
            阶段：{{ progress.stage ?? '-' }}
            <template v-if="progress.note"> ｜ {{ progress.note }}</template>
          </div>
          <div v-if="progress.last_round" class="muted mono" style="margin-top: 4px">
            最近轮次：{{ JSON.stringify(progress.last_round) }}
          </div>
        </div>

        <el-table v-if="result" :data="result.checks" size="small" style="margin-top: 12px">
          <el-table-column prop="code" label="断言" width="110" />
          <el-table-column prop="title" label="含义" min-width="180" />
          <el-table-column label="结果" width="90">
            <template #default="{ row }">
              <el-tag :type="tagType(row.ok)">{{ row.ok ? 'PASS' : 'FAIL' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="detail" label="明细" min-width="260" />
        </el-table>
      </div>

      <div class="section">
        <h3 class="section-title">12 项预检</h3>
        <PageState :loading="precheck.loading.value" :error="precheck.error.value" :empty="!precheck.data.value">
          <el-table :data="precheck.data.value?.items ?? []" size="small">
            <el-table-column prop="code" label="编号" width="80" />
            <el-table-column prop="name" label="检查项" min-width="180" />
            <el-table-column prop="level" label="级别" width="80" />
            <el-table-column prop="rows" label="命中行数" width="100" />
            <el-table-column label="判定" width="90">
              <template #default="{ row }">
                <el-tag v-if="row.ok" type="success">PASS</el-tag>
                <el-tag v-else-if="row.level === '警告'" type="warning">WARN</el-tag>
                <el-tag v-else type="danger">BLOCK</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </PageState>
      </div>

      <div class="section">
        <div class="row-between" style="margin-bottom: 10px">
          <h3 class="section-title" style="margin: 0">余额面板（计划 × 名额）</h3>
          <span class="muted">
            初始 {{ balanceSummary.init }} ｜ 内部结转 {{ balanceSummary.tout }} ｜ 已录 {{ balanceSummary.admitted }} ｜
            净有效名额 {{ balanceSummary.eff }} ｜ <b>净余额 {{ balanceSummary.remain }}</b>
            <span class="muted">（初始 {{ balanceSummary.init }} + 调入 {{ balanceSummary.tin }} − 调出 {{ balanceSummary.tout }} − 录取 {{ balanceSummary.admitted }}）</span>
          </span>
        </div>
        <PageState :loading="plans.loading.value" :error="plans.error.value" :empty="!balanceTotal">
          <el-table :data="pagedBalanceRows" size="small" max-height="360">
            <el-table-column prop="label" label="计划" min-width="150" />
            <el-table-column prop="school_name" label="学校" min-width="120" />
            <el-table-column prop="ctrl_line" label="控制线" width="75" />
            <el-table-column prop="init_quota" label="初始" width="70" />
            <el-table-column prop="transfer_in" label="转入" width="70" />
            <el-table-column prop="transfer_out" label="转出" width="70" />
            <el-table-column prop="eff_quota" label="有效" width="70" />
            <el-table-column prop="admitted" label="已录" width="70" />
            <el-table-column prop="eff_quota" label="净有效名额" width="90" />
            <el-table-column prop="admitted" label="录取" width="65" />
            <el-table-column prop="remain" label="净余额" width="75" />
          </el-table>
          <el-pagination
            v-model:current-page="balancePage"
            v-model:page-size="balanceSize"
            style="margin-top: 12px"
            layout="total, sizes, prev, pager, next, jumper"
            :page-sizes="[20, 50, 100]"
            :total="balanceTotal"
          />
        </PageState>
      </div>
    </PageState>
  </div>
</template>
