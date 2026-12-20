<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { get, post } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import type { Page, RunRow, SchoolRow, TrackData } from '../types'

interface VolunteerInput {
  batch: number
  vol_no: number
  school_id: string
}

interface Admission {
  plan_id: number
  school_id?: string
  school_name?: string
  batch: number
  grad_no?: number
  vol_no: number
  seq_no: number
}

interface PresetItem {
  preset_id: string
  title: string
  student_id: string
  desc: string
  volunteers: VolunteerInput[]
}

interface SummarySnapshot {
  school_id?: string
  school_name?: string
  batch?: number
  admitted?: number
  remain?: number
  min_score?: number | null
  last_student?: string | null
  last_student_id?: string | null
  last_score?: number | null
}

interface ExperimentReport {
  experiment_id: string
  created_at: string
  base_run_id: number
  new_run_id?: number
  experiment_data_hash?: string
  conclusion?: string
  preset_id?: string
  preset_title?: string
  preset_desc?: string
  student: { student_id: string; name: string; total_score: number; junior_name: string }
  before: { admission: Admission | null; unadmitted: boolean; reason_code?: string | null }
  after: {
    admission: Admission | null
    unadmitted: boolean
    reason_code?: string | null
    run_id: number
    total_admitted: number
  }
  volunteers_before: VolunteerInput[]
  volunteers_after: VolunteerInput[]
  changed_students: Array<{
    student_id: string
    student_name?: string
    total_score?: number
    before_plan: number | null
    before_school?: string | null
    before_batch?: number | null
    before_vol?: number | null
    before_reason?: string | null
    after_plan: number | null
    after_school?: string | null
    after_batch?: number | null
    after_vol?: number | null
    after_reason?: string | null
    before_seq: number | null
    after_seq: number | null
  }>
  summary_diff: Array<{
    school_id: string
    batch: number
    before: SummarySnapshot
    after: SummarySnapshot
  }>
  checks: Array<{ code: string; ok: boolean; detail: string }>
}

const baseRunId = ref<number | null>(null)
const studentId = ref('K16')
const rows = ref<VolunteerInput[]>([])
const loadingTrack = ref(false)
const running = ref(false)
const presetLoading = ref<string | null>(null)
const report = ref<ExperimentReport | null>(null)

const presets = useAsync(async () => {
  const d = await get<{ items: PresetItem[] }>('/experiments/presets')
  return d.items
})

const runs = useAsync(async () => {
  const d = await get<Page<RunRow>>('/runs', { page: 1, size: 50 })
  return d.items.filter((r) => r.status === 2 && r.viewable !== false)
})

const schools = useAsync(async () => {
  const d = await get<Page<SchoolRow>>('/schools', { page: 1, size: 200, school_type: 'H' })
  return d.items
})

async function loadStudent() {
  if (!baseRunId.value) {
    ElMessage.warning('先选择基准运行')
    return
  }
  loadingTrack.value = true
  try {
    const t = await get<TrackData>(`/students/${studentId.value}/track`, { run_id: baseRunId.value })
    rows.value = t.batches
      .flatMap((b) => b.volunteers)
      .map((v) => ({ batch: v.batch, vol_no: v.vol_no, school_id: v.school_id }))
    report.value = null
    ElMessage.success(`已载入 ${studentId.value} 的 ${rows.value.length} 条志愿`)
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    loadingTrack.value = false
  }
}

function addRow() {
  const batch = rows.value.length ? Math.max(...rows.value.map((r) => r.batch)) : 3
  const vol = rows.value.filter((r) => r.batch === batch).length + 1
  rows.value.push({ batch, vol_no: vol, school_id: schools.data.value?.[0]?.school_id ?? 'H1' })
}

function removeRow(i: number) {
  rows.value.splice(i, 1)
}

async function runExperiment() {
  if (!baseRunId.value) {
    ElMessage.warning('先选择基准运行')
    return
  }
  running.value = true
  try {
    report.value = await post<ExperimentReport>('/experiments', {
      base_run_id: baseRunId.value,
      student_id: studentId.value,
      volunteers: rows.value
    })
    ElMessage.success('实验完成：已生成独立实验库与对比报告')
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    running.value = false
  }
}

async function runPreset(presetId: string) {
  presetLoading.value = presetId
  try {
    report.value = await post<ExperimentReport>(`/experiments/presets/${presetId}`, {})
    ElMessage.success(`预置对照实验 ${presetId} 运行完成`)
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    presetLoading.value = null
  }
}

function admissionText(a: Admission | null, reason?: string | null) {
  if (!a) return reason ? `未录取（${reason}）` : '未录取'
  const sch = a.school_name ? `${a.school_id} ${a.school_name}` : a.school_id ?? `计划 ${a.plan_id}`
  return `第${a.batch}批 ${sch}（志愿${a.vol_no}，序${a.seq_no}）`
}

function formatVols(vols: VolunteerInput[]) {
  if (!vols?.length) return '无志愿'
  return vols.map((v) => `第${v.batch}批志愿${v.vol_no}→${v.school_id}`).join('、')
}

function formatChangedSide(
  plan: number | null,
  school: string | null | undefined,
  batch: number | null | undefined,
  seq: number | null,
  reason: string | null | undefined
) {
  if (!plan) return reason ? `未录取（${reason}）` : '未录取'
  return `第${batch ?? '?'}批 ${school ?? `计划${plan}`}（序${seq ?? '?'}）`
}

function formatSummarySide(s: SummarySnapshot) {
  const min = s.min_score ?? '无'
  const last = s.last_student ? `${s.last_student}(${s.last_score ?? '-'})` : '无'
  return `录取 ${s.admitted ?? 0} ｜ 最低分 ${min} ｜ 末位 ${last}`
}

onMounted(async () => {
  await Promise.all([presets.run(), runs.run(), schools.run()])
  const first = runs.data.value?.[0]
  if (first) baseRunId.value = first.run_id
  if (baseRunId.value) await loadStudent()
})
</script>

<template>
  <div>
    <div class="section">
      <h3 class="section-title">内置高分滑档案例一键对照实验（20 人独立案例库）</h3>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
        title="在独立案例库（data/case_slide.db，20 名考生 / A、B、C 三所高中）上实时执行调整志愿前后对照，不改动主运行库。"
      />
      <div class="card-grid">
        <div v-for="p in presets.data.value ?? []" :key="p.preset_id" class="metric">
          <div class="metric-label">{{ p.preset_id }}</div>
          <div style="margin: 6px 0; font-weight: 600; font-size: 14px">{{ p.title }}</div>
          <div class="muted" style="margin-bottom: 10px">{{ p.desc }}</div>
          <el-button
            type="primary"
            size="small"
            :loading="presetLoading === p.preset_id"
            @click="runPreset(p.preset_id)"
          >
            一键运行该对照实验
          </el-button>
        </div>
      </div>
    </div>

    <div class="section">
      <h3 class="section-title">自定义滑档对照实验（基于当前主库）</h3>
      <div class="toolbar">
        <span class="muted">基准运行</span>
        <el-select v-model="baseRunId" style="width: 260px" placeholder="选择已完成运行">
          <el-option v-for="r in runs.data.value ?? []" :key="r.run_id" :value="r.run_id"
            :label="`R${r.run_id} · ${r.run_code}`" />
        </el-select>
        <el-input v-model="studentId" style="width: 140px" placeholder="考生编号" />
        <el-button :loading="loadingTrack" @click="loadStudent">载入原志愿</el-button>
        <el-button type="primary" :loading="running" @click="runExperiment">执行自定义实验</el-button>
      </div>
      <el-alert type="info" :closable="false" show-icon
        title="实验在整库副本上执行：不改主库成绩与志愿，只改该生志愿后重跑，再逐人比对。" />

      <el-table :data="rows" size="small" style="margin-top: 12px">
        <el-table-column label="批次" width="110">
          <template #default="{ row }">
            <el-input-number v-model="row.batch" :min="1" :max="4" size="small" />
          </template>
        </el-table-column>
        <el-table-column label="志愿序号" width="130">
          <template #default="{ row }">
            <el-input-number v-model="row.vol_no" :min="1" :max="6" size="small" />
          </template>
        </el-table-column>
        <el-table-column label="学校" min-width="200">
          <template #default="{ row }">
            <el-select v-model="row.school_id" filterable size="small">
              <el-option v-for="s in schools.data.value ?? []" :key="s.school_id" :value="s.school_id"
                :label="`${s.school_id} ${s.school_name}`" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90">
          <template #default="{ $index }">
            <el-button link type="danger" @click="removeRow($index)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-button size="small" style="margin-top: 8px" @click="addRow">增加一条志愿</el-button>
    </div>

    <PageState :loading="false" :error="null">
      <template v-if="report">
        <div class="section">
          <h3 class="section-title">
            实验报告 {{ report.experiment_id }}
            <span v-if="report.preset_title" class="muted" style="margin-left: 8px">{{ report.preset_title }}</span>
          </h3>
          <div class="card-grid">
            <div class="metric">
              <div class="metric-label">目标考生</div>
              <div class="metric-value small">{{ report.student.name }}（{{ report.student.student_id }}）</div>
              <div class="metric-sub">{{ report.student.total_score }} 分 · {{ report.student.junior_name }}</div>
            </div>
            <div class="metric">
              <div class="metric-label">调整前结果</div>
              <div class="metric-value small">{{ admissionText(report.before.admission, report.before.reason_code) }}</div>
              <div class="metric-sub">{{ formatVols(report.volunteers_before) }}</div>
            </div>
            <div class="metric highlight">
              <div class="metric-label">调整后结果</div>
              <div class="metric-value small">{{ admissionText(report.after.admission, report.after.reason_code) }}</div>
              <div class="metric-sub">{{ formatVols(report.volunteers_after) }}</div>
            </div>
            <div class="metric">
              <div class="metric-label">实验总录取</div>
              <div class="metric-value small">{{ report.after.total_admitted }} 人</div>
              <div class="metric-sub">影响 {{ report.changed_students.length }} 人 · {{ report.created_at }}</div>
            </div>
          </div>
          <el-alert v-if="report.conclusion" :closable="false" type="info" show-icon
            :title="`实验结论：${report.conclusion}`" style="margin-top: 12px" />
        </div>

        <div class="section">
          <h3 class="section-title">受影响考生结果差异（共 {{ report.changed_students.length }} 人）</h3>
          <el-empty v-if="!report.changed_students.length" description="考生录取结果未变化" />
          <el-table v-else :data="report.changed_students" size="small">
            <el-table-column prop="student_id" label="考生" width="90" />
            <el-table-column prop="student_name" label="姓名" width="110" />
            <el-table-column prop="total_score" label="总分" width="80" />
            <el-table-column label="调整前去向" min-width="190">
              <template #default="{ row }">
                {{ formatChangedSide(row.before_plan, row.before_school, row.before_batch, row.before_seq, row.before_reason) }}
              </template>
            </el-table-column>
            <el-table-column label="调整后去向" min-width="190">
              <template #default="{ row }">
                {{ formatChangedSide(row.after_plan, row.after_school, row.after_batch, row.after_seq, row.after_reason) }}
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div class="section">
          <h3 class="section-title">学校 × 批次录取线与末位考生变化（{{ report.summary_diff.length }} 项）</h3>
          <el-empty v-if="!report.summary_diff.length" description="学校 × 批次汇总无变化" />
          <el-table v-else :data="report.summary_diff" size="small">
            <el-table-column prop="school_id" label="学校" width="85" />
            <el-table-column label="批次" width="80">
              <template #default="{ row }">第{{ row.batch }}批</template>
            </el-table-column>
            <el-table-column label="调整前" min-width="230">
              <template #default="{ row }">{{ formatSummarySide(row.before) }}</template>
            </el-table-column>
            <el-table-column label="调整后" min-width="230">
              <template #default="{ row }">{{ formatSummarySide(row.after) }}</template>
            </el-table-column>
          </el-table>
        </div>

        <div class="section">
          <h3 class="section-title">实验运行 C1—C5 断言</h3>
          <el-table :data="report.checks" size="small">
            <el-table-column prop="code" label="断言" width="110" />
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
