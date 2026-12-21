<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { get } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import type { Page, PlanRow, RunRow } from '../types'

interface AdmissionRow {
  student_id: string
  student_name: string
  junior_name: string
  batch: number
  grad_no: number
  vol_no: number
  seq_no: number
  total_score: number
  tie_no: number
}

interface PlanAdmissions {
  plan: PlanRow
  rows: AdmissionRow[]
  min_score: number | string
  min_score_tie_no: number | string
  last: AdmissionRow | null
  last_student: string
  last_student_id: string | number
  last_score: number | string
  last_total_score: number | string
  last_vol_no: number | string
  last_tie_no: number | string
  last_student_tie_no: number | string
  last_grad_no: number | string
  last_seq_no: number | string
  count: number
}

const route = useRoute()
const planId = computed(() => Number(route.params.id))
const runId = ref<number | null>(route.query.run_id ? Number(route.query.run_id) : null)

const detail = useAsync(async (isCurrent) => {
  if (!runId.value) {
    const runs = await get<Page<RunRow>>('/runs', { page: 1, size: 50 })
    if (!isCurrent()) return null
    runId.value = runs.items.find((r) => r.status === 2 && r.viewable !== false)?.run_id ?? null
  }
  if (!runId.value) throw new Error('没有可用的运行记录')
  return get<PlanAdmissions>(`/plans/${planId.value}/admissions`, { run_id: runId.value })
})

const plan = computed(() => detail.data.value?.plan)

watch(() => [route.params.id, route.query.run_id], ([, q]) => {
  runId.value = q ? Number(q) : null
  void detail.run()
})

onMounted(() => {
  void detail.run()
})
</script>

<template>
  <div>
    <PageState :loading="detail.loading.value" :error="detail.error.value" :empty="!detail.data.value">
      <template v-if="detail.data.value && plan">
        <div class="card-grid">
          <div class="metric">
            <div class="metric-label">计划</div>
            <div class="metric-value small">{{ plan.plan_id }} · {{ plan.school_name }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">批次 / 类别</div>
            <div class="metric-value small">第 {{ plan.batch }} 批 · {{ plan.category }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">子计划初中</div>
            <div class="metric-value small">{{ plan.junior_name || '—' }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">净有效名额</div>
            <div class="metric-value">{{ plan.eff_quota }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">最低录取分 / 同分序号</div>
            <div class="metric-value small">
              {{ detail.data.value.min_score }} / {{ detail.data.value.min_score_tie_no }}
            </div>
          </div>
          <div class="metric">
            <div class="metric-label">末位考生（姓名 / 编号）</div>
            <div class="metric-value small">
              {{ detail.data.value.last_student }} / {{ detail.data.value.last_student_id }}
            </div>
          </div>
          <div class="metric">
            <div class="metric-label">末位总分 / 志愿 / 同分序号</div>
            <div class="metric-value small">
              {{ detail.data.value.last_score }} / {{ detail.data.value.last_vol_no }} / {{ detail.data.value.last_tie_no }}
            </div>
          </div>
          <div class="metric">
            <div class="metric-label">计划净余额</div>
            <div class="metric-value small">
              净余额 {{ plan.remain }}
            </div>
          </div>
        </div>

        <div class="section">
          <div class="row-between">
            <h3 class="section-title">录取名单（按顺序号）</h3>
            <router-link :to="`/runs/${runId}`">返回结果总览</router-link>
          </div>
          <el-empty v-if="!detail.data.value.rows.length" description="该计划没有录取记录" />
          <el-table v-else :data="detail.data.value.rows" size="small">
            <el-table-column prop="seq_no" label="顺序号" width="90" />
            <el-table-column prop="student_id" label="考生" width="100" />
            <el-table-column prop="student_name" label="姓名" width="120" />
            <el-table-column prop="junior_name" label="初中" min-width="140" />
            <el-table-column prop="total_score" label="总分" width="90" />
            <el-table-column prop="tie_no" label="同分序号" width="100" />
            <el-table-column prop="vol_no" label="志愿序号" width="100" />
            <el-table-column label="轨迹" width="90">
              <template #default="{ row }">
                <router-link :to="`/students/${row.student_id}/track?run_id=${runId}`">查看</router-link>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </template>
    </PageState>
  </div>
</template>