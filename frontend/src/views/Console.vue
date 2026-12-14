<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { get, post, ApiError } from '../api/http'
import { useAsync } from '../composables/useAsync'
import { useMetaStore } from '../stores/meta'
import PageState from '../components/PageState.vue'
import type { CheckRow, PlanRow, PrecheckRow, RunRow } from '../types'

interface RunResponse {
  run_id: number
  rounds: number
  admitted: number
  totals: Record<string, number>
  checks: CheckRow[]
  precheck: PrecheckRow[]
}

const router = useRouter()
const meta = useMetaStore()

const runCode = ref('2027-V1-R01')
const runs = useAsync(async () => {
  const d = await get<{ items: RunRow[] }>('/runs', { page: 1, size: 20 })
  if (d.items[0]) {
    const last = d.items[0]
    if (last.status === 2 && !runCode.value.startsWith('2027-V1-R0')) {
      runCode.value = `2027-V1-R${String(last.run_id + 1).padStart(2, '0')}`
    }
  }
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
  return d.items
})

const latest = useAsync(async () => {
  const d = await get<{ items: RunRow[] }>('/runs', { page: 1, size: 1 })
  return d.items[0] ?? null
})

const progress = ref<{ admitted: number; status: number; status_text: string; last_round: unknown } | null>(null)
const running = ref(false)
const runError = ref<ApiError | null>(null)
const result = ref<RunResponse | null>(null)
let timer: number | null = null

const blockedItems = computed(() => {
  const d = runError.value?.detail as { blocking?: PrecheckRow[] } | null
  return d?.blocking ?? []
})

const balanceRows = computed(() =>
  plans.data.value?.map((p) => ({
    ...p,
    label: `${p.school_id}-B${p.batch}-${p.category}${p.junior_id ? '-' + p.junior_id : ''}`
  })) ?? []
)

function stopPolling() {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

async function pollProgress(runId: number) {
  try {
    const p = await get<{ admitted: number; status: number; status_text: string; last_round: unknown }>(
      `/runs/${runId}/progress`
    )
    progress.value = p
    if (p.status !== 1) stopPolling()
  } catch {
    stopPolling()
  }
}

async function doRun() {
  try {
    await ElMessageBox.confirm(
      `将清空全部历史运行明细，按 ${meta.year}-V${meta.ver} 重新投档，是否继续？`,
      '执行投档',
      { type: 'warning', confirmButtonText: '执行', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  running.value = true
  runError.value = null
  result.value = null
  progress.value = null
  try {
    const p = post<RunResponse>('/runs', {
      year: meta.year,
      ver: meta.ver,
      run_code: runCode.value.trim(),
      scope: 0
    })
    p.then(() => undefined).catch(() => undefined)
    // 运行期间每 2 s 拉一次进度；运行请求返回后立刻停表。
    timer = window.setInterval(() => {
      const id = result.value?.run_id ?? latest.data.value?.run_id
      if (id) void pollProgress(id)
    }, 2000)
    const r = await p
    result.value = r
    stopPolling()
    await latest.run()
    await plans.run()
    ElMessage.success(`运行完成：${r.rounds} 轮 / 录取 ${r.admitted} 人`)
    await router.push(`/runs/${r.run_id}`)
  } catch (e) {
    runError.value = e as ApiError
    ElMessage.error(`${runError.value.code} · ${runError.value.message}`)
  } finally {
    running.value = false
    stopPolling()
  }
}

function tagType(ok: boolean) {
  return ok ? 'success' : 'danger'
}

onMounted(async () => {
  await meta.load()
  await Promise.all([runs.run(), precheck.run(), plans.run(), latest.run()])
  if (latest.data.value?.status === 1) {
    void pollProgress(latest.data.value.run_id)
    timer = window.setInterval(() => {
      if (latest.data.value) void pollProgress(latest.data.value.run_id)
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
          <div class="metric-label">四批控制线</div>
          <div class="metric-value small">
            {{ meta.current?.ctrl_b1 ?? '-' }} / {{ meta.current?.ctrl_b2 ?? '-' }} /
            {{ meta.current?.ctrl_b3 ?? '-' }} / {{ meta.current?.ctrl_b4 ?? '-' }}
          </div>
        </div>
      </div>

      <div class="section">
        <h3 class="section-title">执行</h3>
        <div class="toolbar">
          <span class="muted">运行号</span>
          <el-input v-model="runCode" style="width: 220px" maxlength="40" />
          <el-button type="primary" :loading="running" @click="doRun">执行完整投档</el-button>
          <el-button @click="precheck.run()">重新预检</el-button>
          <span v-if="latest.data.value" class="muted">
            最近运行 R{{ latest.data.value.run_id }} · {{ latest.data.value.status_text }}
          </span>
        </div>

        <el-alert v-if="runError" type="error" :closable="false" show-icon>
          <template #title>{{ runError.code }} · {{ runError.message }}</template>
          <div v-if="blockedItems.length" class="mono">
            阻塞项：
            <span v-for="b in blockedItems" :key="b.code">{{ b.code }}（{{ b.rows }} 行） </span>
          </div>
        </el-alert>

        <div v-if="progress" class="toolbar" style="margin-top: 12px">
          <el-tag>状态：{{ progress.status_text }}</el-tag>
          <el-tag type="success">已录：{{ progress.admitted }}</el-tag>
          <span class="muted">批次 / 梯度 / 志愿进度以最近一条日志为准</span>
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
                <el-tag :type="tagType(row.ok)">{{ row.ok ? 'PASS' : 'BLOCK' }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </PageState>
      </div>

      <div class="section">
        <h3 class="section-title">余额面板（计划 × 名额）</h3>
        <PageState :loading="plans.loading.value" :error="plans.error.value" :empty="!balanceRows.length">
          <el-table :data="balanceRows" size="small" max-height="360">
            <el-table-column prop="label" label="计划" min-width="150" />
            <el-table-column prop="school_name" label="学校" min-width="120" />
            <el-table-column prop="init_quota" label="初始" width="80" />
            <el-table-column prop="transfer_in" label="转入" width="80" />
            <el-table-column prop="eff_quota" label="有效" width="80" />
            <el-table-column prop="admitted" label="已录" width="80" />
            <el-table-column prop="remain" label="余额" width="80" />
          </el-table>
        </PageState>
      </div>
    </PageState>
  </div>
</template>