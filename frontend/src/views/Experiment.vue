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
  batch: number
  vol_no: number
  seq_no: number
}

interface ExperimentReport {
  experiment_id: string
  created_at: string
  base_run_id: number
  student: { student_id: string; name: string; total_score: number; junior_name: string }
  before: { admission: Admission | null; unadmitted: boolean }
  after: { admission: Admission | null; unadmitted: boolean; run_id: number; total_admitted: number }
  volunteers_after: VolunteerInput[]
  changed_students: Array<{
    student_id: string
    before_plan: number | null
    after_plan: number | null
    before_seq: number | null
    after_seq: number | null
  }>
  summary_diff: Array<{ school_id: string; batch: number; before: Record<string, unknown>; after: Record<string, unknown> }>
  checks: Array<{ code: string; ok: boolean; detail: string }>
}

const baseRunId = ref<number | null>(null)
const studentId = ref('K16')
const rows = ref<VolunteerInput[]>([])
const loadingTrack = ref(false)
const running = ref(false)
const report = ref<ExperimentReport | null>(null)

const runs = useAsync(async () => {
  const d = await get<Page<RunRow>>('/runs', { page: 1, size: 50 })
  return d.items.filter((r) => r.status === 2)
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
  rows.value.push({ batch, vol_no: vol, school_id: 'H1' })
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
    ElMessage.success('实验完成：已生成独立实验库与报告')
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    running.value = false
  }
}

function admissionText(a: Admission | null) {
  return a ? `计划 ${a.plan_id}（第 ${a.batch} 批志愿 ${a.vol_no}，顺序号 ${a.seq_no}）` : '未录取'
}

onMounted(async () => {
  await runs.run()
  await schools.run()
  const first = runs.data.value?.[0]
  if (first) baseRunId.value = first.run_id
  await loadStudent()
})
</script>

<template>
  <div>
    <div class="section">
      <h3 class="section-title">滑档对照实验</h3>
      <div class="toolbar">
        <span class="muted">基准运行</span>
        <el-select v-model="baseRunId" style="width: 260px" placeholder="选择已完成运行">
          <el-option v-for="r in runs.data.value ?? []" :key="r.run_id" :value="r.run_id"
            :label="`R${r.run_id} · ${r.run_code}`" />
        </el-select>
        <el-input v-model="studentId" style="width: 140px" placeholder="考生编号" />
        <el-button :loading="loadingTrack" @click="loadStudent">载入原志愿</el-button>
        <el-button type="primary" :loading="running" @click="runExperiment">执行实验</el-button>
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
          <h3 class="section-title">实验报告 {{ report.experiment_id }}</h3>
          <div class="card-grid">
            <div class="metric">
              <div class="metric-label">考生</div>
              <div class="metric-value small">{{ report.student.name }}（{{ report.student.student_id }}）</div>
            </div>
            <div class="metric">
              <div class="metric-label">总分 / 初中</div>
              <div class="metric-value small">{{ report.student.total_score }} · {{ report.student.junior_name }}</div>
            </div>
            <div class="metric">
              <div class="metric-label">原运行结果</div>
              <div class="metric-value small">{{ admissionText(report.before.admission) }}</div>
            </div>
            <div class="metric">
              <div class="metric-label">实验运行结果</div>
              <div class="metric-value small">{{ admissionText(report.after.admission) }}</div>
            </div>
            <div class="metric">
              <div class="metric-label">实验运行总录取</div>
              <div class="metric-value">{{ report.after.total_admitted }}</div>
            </div>
          </div>
          <p class="muted">实验库运行号 R{{ report.after.run_id }}，生成时间 {{ report.created_at }}</p>
        </div>

        <div class="section">
          <h3 class="section-title">其他考生结果差异（{{ report.changed_students.length }} 人）</h3>
          <el-empty v-if="!report.changed_students.length" description="其他考生录取结果未变化" />
          <el-table v-else :data="report.changed_students" size="small">
            <el-table-column prop="student_id" label="考生" width="110" />
            <el-table-column prop="before_plan" label="原计划" width="100" />
            <el-table-column prop="after_plan" label="实验计划" width="110" />
            <el-table-column prop="before_seq" label="原顺序号" width="110" />
            <el-table-column prop="after_seq" label="实验顺序号" width="120" />
          </el-table>
        </div>

        <div class="section">
          <h3 class="section-title">计划余额差异（{{ report.summary_diff.length }} 项）</h3>
          <el-empty v-if="!report.summary_diff.length" description="学校 × 批次汇总无变化" />
          <el-table v-else :data="report.summary_diff" size="small">
            <el-table-column prop="school_id" label="学校" width="90" />
            <el-table-column prop="batch" label="批次" width="80" />
            <el-table-column label="原汇总" min-width="200">
              <template #default="{ row }">{{ JSON.stringify(row.before) }}</template>
            </el-table-column>
            <el-table-column label="实验汇总" min-width="200">
              <template #default="{ row }">{{ JSON.stringify(row.after) }}</template>
            </el-table-column>
          </el-table>
        </div>

        <div class="section">
          <h3 class="section-title">实验运行断言</h3>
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