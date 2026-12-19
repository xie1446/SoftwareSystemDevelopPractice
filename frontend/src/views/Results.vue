<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { get } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import type { Page, PlanStatsRow, RunRow, SchoolRow } from '../types'

interface AdmissionRow {
  student_id: string
  student_name?: string
  plan_id: number
  batch: number
  category?: string
  grad_no: number
  vol_no: number
  seq_no: number
  total_score: number
  tie_no: number
}

const router = useRouter()
const runId = ref<number | null>(null)
const batch = ref<number | null>(null)
const schoolId = ref('')
const juniorId = ref('')
const planId = ref<number | null>(null)
const studentId = ref('')
const keyword = ref('')

const runs = useAsync(() => get<Page<RunRow>>('/runs', { page: 1, size: 50 }))
const schools = useAsync(() => get<Page<SchoolRow>>('/schools', {
  school_type: 'H', keyword: keyword.value, page: 1, size: 200
}))
const juniors = useAsync(() => get<Page<SchoolRow>>('/schools', {
  school_type: 'J', keyword: keyword.value, page: 1, size: 500
}))

type Kind = 'none' | 'school' | 'junior' | 'plan' | 'student'
const kind = ref<Kind>('none')
const result = useAsync(async () => {
  if (!runId.value) return null
  if (kind.value === 'school' && schoolId.value) {
    return { kind: 'school' as const, data: await get<Record<string, unknown>>(`/schools/${schoolId.value}/result`, {
      run_id: runId.value, batch: batch.value ?? undefined
    }) }
  }
  if (kind.value === 'junior' && juniorId.value) {
    return { kind: 'junior' as const, data: await get<Record<string, unknown>>(`/juniors/${juniorId.value}/result`, {
      run_id: runId.value, batch: batch.value ?? undefined
    }) }
  }
  if (kind.value === 'plan' && planId.value) {
    return { kind: 'plan' as const, data: await get<Record<string, unknown>>(`/plans/${planId.value}/admissions`, {
      run_id: runId.value
    }) }
  }
  if (kind.value === 'student' && studentId.value) {
    return { kind: 'student' as const, data: await get<Record<string, unknown>>(`/students/${studentId.value}/track`, {
      run_id: runId.value
    }) }
  }
  return null
})

const schoolResult = computed(() => result.data.value?.kind === 'school'
  ? result.data.value.data as {
    summary: Array<Record<string, unknown>>
    plans: PlanStatsRow[]
    admissions: AdmissionRow[]
    totals: Record<string, number>
  } : null)
const juniorResult = computed(() => result.data.value?.kind === 'junior'
  ? result.data.value.data as {
    plans: PlanStatsRow[]
    admissions: AdmissionRow[]
  } : null)
const planResult = computed(() => result.data.value?.kind === 'plan'
  ? result.data.value.data as {
    plan: PlanStatsRow
    rows: AdmissionRow[]
    min_score: number | string
    min_score_tie_no: number | string
    last_student: string
    last_student_id: string | number
    last_score: number | string
    last_vol_no: number | string
    last_tie_no: number | string
    count: number
  } : null)
const studentResult = computed(() => result.data.value?.kind === 'student'
  ? result.data.value.data as {
    student: { student_id: string; name: string; junior_name: string; total_score: number; tie_no: number }
    final: string
    final_reason: string | null
    admitted: Record<string, unknown> | null
    batches: Array<{ batch: number; volunteers: Array<Record<string, unknown>> }>
  } : null)

function search(k?: Kind) {
  if (k) kind.value = k
  void result.run()
}

function text(v: unknown) {
  return v === null || v === undefined || v === '' ? '无' : String(v)
}

onMounted(async () => {
  await Promise.all([runs.run(), schools.run(), juniors.run()])
  runId.value = (runs.data.value?.items ?? []).find((r) => r.status === 2)?.run_id ?? null
})
</script>

<template>
  <div>
    <div class="section">
      <h3 class="section-title">结果查询（高中 / 初中 / 批次 / 计划 / 考生）</h3>
      <div class="toolbar">
        <span class="muted">运行</span>
        <el-select v-model="runId" style="width: 260px" placeholder="选择已完成运行">
          <el-option v-for="r in runs.data.value?.items ?? []" :key="r.run_id"
            :label="`R${r.run_id} · ${r.run_code}`" :value="r.run_id" :disabled="r.status !== 2" />
        </el-select>
        <span class="muted">批次</span>
        <el-select v-model="batch" clearable placeholder="全部" style="width: 110px">
          <el-option :value="1" label="第1批" />
          <el-option :value="2" label="第2批" />
          <el-option :value="3" label="第3批" />
          <el-option :value="4" label="第4批" />
        </el-select>
      </div>

      <el-tabs type="border-card">
        <el-tab-pane label="按高中">
          <div class="toolbar">
            <el-select v-model="schoolId" filterable placeholder="选择高中" style="width: 280px">
              <el-option v-for="s in schools.data.value?.items ?? []" :key="s.school_id"
                :label="`${s.school_id} ${s.school_name}`" :value="s.school_id" />
            </el-select>
            <el-button type="primary" @click="search('school')">查询学校结果</el-button>
            <el-button :disabled="!schoolId || !runId"
              @click="router.push(`/schools/${schoolId}/result?run_id=${runId}${batch ? `&batch=${batch}` : ''}`)">
              打开学校结果页
            </el-button>
          </div>
        </el-tab-pane>

        <el-tab-pane label="按初中">
          <div class="toolbar">
            <el-select v-model="juniorId" filterable placeholder="选择初中" style="width: 280px">
              <el-option v-for="s in juniors.data.value?.items ?? []" :key="s.school_id"
                :label="`${s.school_id} ${s.school_name}`" :value="s.school_id" />
            </el-select>
            <el-button type="primary" @click="search('junior')">查询初中结果</el-button>
            <el-button :disabled="!juniorId || !runId"
              @click="router.push(`/juniors/${juniorId}/result?run_id=${runId}${batch ? `&batch=${batch}` : ''}`)">
              打开初中结果页
            </el-button>
          </div>
        </el-tab-pane>

        <el-tab-pane label="按招生计划">
          <div class="toolbar">
            <el-input-number v-model="planId" :min="1" placeholder="计划 ID" />
            <el-button type="primary" @click="search('plan')">查询计划名单</el-button>
            <el-button :disabled="!planId || !runId"
              @click="router.push(`/plans/${planId}?run_id=${runId}`)">打开计划名单页</el-button>
          </div>
        </el-tab-pane>

        <el-tab-pane label="按考生">
          <div class="toolbar">
            <el-input v-model="studentId" placeholder="考生编号，如 K01" style="width: 180px" />
            <el-button type="primary" @click="search('student')">查询考生轨迹</el-button>
            <el-button :disabled="!studentId || !runId"
              @click="router.push(`/students/${studentId}/track?run_id=${runId}`)">打开完整轨迹页</el-button>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <PageState :loading="result.loading.value" :error="result.error.value" :empty="!result.data.value"
      empty-text="请选择查询条件并点击查询">
      <div v-if="schoolResult" class="section">
        <h3 class="section-title">高中结果与学生名单</h3>
        <p class="muted">
          计划 {{ schoolResult.totals.plan_cnt }} ｜ 有效名额 {{ schoolResult.totals.eff_quota }} ｜
          录取 {{ schoolResult.totals.admitted }} ｜ 实际剩余 {{ schoolResult.totals.actual_remain }}
        </p>
        <el-table :data="schoolResult.summary" size="small" style="margin-bottom: 12px">
          <el-table-column prop="batch" label="批次" width="70" />
          <el-table-column prop="plan_cnt" label="计划数" width="80" />
          <el-table-column prop="eff_quota" label="有效名额" width="90" />
          <el-table-column prop="admitted" label="录取" width="70" />
          <el-table-column prop="remain" label="账面余额" width="90" />
          <el-table-column prop="actual_remain" label="实际余额" width="90" />
          <el-table-column label="最低分" width="80"><template #default="{ row }">{{ text(row.min_score) }}</template></el-table-column>
          <el-table-column label="末位考生" min-width="140">
            <template #default="{ row }">{{ text(row.last_student) }}（{{ text(row.last_student_id) }}）</template>
          </el-table-column>
          <el-table-column label="末位分" width="80"><template #default="{ row }">{{ text(row.last_score) }}</template></el-table-column>
        </el-table>
        <el-table :data="schoolResult.admissions" size="small" max-height="360">
          <el-table-column prop="batch" label="批次" width="65" />
          <el-table-column prop="plan_id" label="计划" width="70" />
          <el-table-column prop="student_id" label="考生" width="90" />
          <el-table-column prop="student_name" label="姓名" width="110" />
          <el-table-column prop="junior_name" label="初中" min-width="130" />
          <el-table-column prop="grad_no" label="梯度" width="65" />
          <el-table-column prop="vol_no" label="志愿" width="65" />
          <el-table-column prop="seq_no" label="顺序号" width="80" />
          <el-table-column prop="total_score" label="总分" width="80" />
          <el-table-column prop="tie_no" label="同分序号" width="90" />
        </el-table>
      </div>

      <div v-if="juniorResult" class="section">
        <h3 class="section-title">初中结果与学生名单</h3>
        <el-table :data="juniorResult.plans" size="small" style="margin-bottom: 12px">
          <el-table-column prop="plan_id" label="二批计划" width="90" />
          <el-table-column prop="school_name" label="高中" min-width="140" />
          <el-table-column prop="init_quota" label="名额" width="70" />
          <el-table-column prop="admitted" label="录取" width="70" />
          <el-table-column prop="remain" label="余额" width="70" />
          <el-table-column label="最低分" width="80"><template #default="{ row }">{{ text(row.min_score) }}</template></el-table-column>
          <el-table-column label="末位考生" min-width="110"><template #default="{ row }">{{ text(row.last_student) }}</template></el-table-column>
        </el-table>
        <el-table :data="juniorResult.admissions" size="small" max-height="360">
          <el-table-column prop="batch" label="批次" width="65" />
          <el-table-column prop="plan_id" label="计划" width="70" />
          <el-table-column prop="school_name" label="高中" min-width="140" />
          <el-table-column prop="student_id" label="考生" width="90" />
          <el-table-column prop="student_name" label="姓名" width="110" />
          <el-table-column prop="grad_no" label="梯度" width="65" />
          <el-table-column prop="vol_no" label="志愿" width="65" />
          <el-table-column prop="seq_no" label="顺序号" width="80" />
          <el-table-column prop="total_score" label="总分" width="80" />
        </el-table>
      </div>

      <div v-if="planResult" class="section">
        <h3 class="section-title">计划名单与末位信息</h3>
        <div class="toolbar">
          <el-tag>最低分：{{ text(planResult.min_score) }}</el-tag>
          <el-tag>最低分同分序号：{{ text(planResult.min_score_tie_no) }}</el-tag>
          <el-tag>末位考生：{{ text(planResult.last_student) }}（{{ text(planResult.last_student_id) }}）</el-tag>
          <el-tag>末位分：{{ text(planResult.last_score) }}</el-tag>
          <el-tag>末位志愿序号：{{ text(planResult.last_vol_no) }}</el-tag>
          <el-tag>末位同分序号：{{ text(planResult.last_tie_no) }}</el-tag>
        </div>
        <el-table :data="planResult.rows" size="small">
          <el-table-column prop="seq_no" label="顺序号" width="80" />
          <el-table-column prop="student_id" label="考生" width="90" />
          <el-table-column prop="student_name" label="姓名" width="110" />
          <el-table-column prop="junior_name" label="初中" min-width="130" />
          <el-table-column prop="total_score" label="总分" width="80" />
          <el-table-column prop="tie_no" label="同分序号" width="90" />
          <el-table-column prop="vol_no" label="志愿" width="70" />
        </el-table>
      </div>

      <div v-if="studentResult" class="section">
        <h3 class="section-title">考生轨迹与结果</h3>
        <div class="toolbar">
          <el-tag>{{ studentResult.student.student_id }} {{ studentResult.student.name }}</el-tag>
          <el-tag>{{ studentResult.student.junior_name }}</el-tag>
          <el-tag>总分 {{ studentResult.student.total_score }} / 同分 {{ studentResult.student.tie_no }}</el-tag>
          <el-tag :type="studentResult.final === 'ADMITTED' ? 'success' : 'danger'">{{ studentResult.final }}</el-tag>
          <el-tag v-if="studentResult.final_reason">{{ studentResult.final_reason }}</el-tag>
        </div>
        <el-table :data="studentResult.batches" size="small">
          <el-table-column prop="batch" label="批次" width="70" />
          <el-table-column label="志愿与结论" min-width="500">
            <template #default="{ row }">
              <div v-for="v in row.volunteers" :key="`${row.batch}-${v.vol_no}`" class="muted">
                志愿 {{ v.vol_no }} → {{ v.school_id }}（{{ v.conclusion }}<template v-if="v.reason_code">，{{ v.reason_code }}</template>，
                余额 {{ v.quota_before }}→{{ v.quota_after }}）
              </div>
              <span v-if="!row.volunteers.length" class="muted">未填报该批次志愿</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </PageState>
  </div>
</template>