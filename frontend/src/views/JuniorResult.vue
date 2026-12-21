<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { get } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import type { Page, PlanStatsRow, RunRow } from '../types'

interface AdmissionRow {
  student_id: string
  student_name: string
  plan_id: number
  school_id: string
  school_name?: string
  batch: number
  category?: string
  grad_no: number
  vol_no: number
  seq_no: number
  total_score: number
  tie_no: number
}

interface JuniorResultData {
  junior_id: string
  junior?: { school_id: string; school_name: string }
  plans: Array<PlanStatsRow & { admissions: AdmissionRow[] }>
  admissions: AdmissionRow[]
  other_batches: AdmissionRow[]
}

const route = useRoute()
const router = useRouter()
const juniorId = computed(() => String(route.params.id))
const runId = ref<number | null>(route.query.run_id ? Number(route.query.run_id) : null)
const batch = ref<number | null>(route.query.batch ? Number(route.query.batch) : null)
const page = ref(1)
const pageSize = 20

const runs = useAsync(() => get<Page<RunRow>>('/runs', { page: 1, size: 50 }))
const detail = useAsync(async (isCurrent) => {
  if (!runId.value) {
    const d = await get<Page<RunRow>>('/runs', { page: 1, size: 50 })
    if (!isCurrent()) return null
    runId.value = d.items.find((r) => r.status === 2 && r.viewable !== false)?.run_id ?? d.items[0]?.run_id ?? null
  }
  if (!runId.value) throw new Error('没有可查询的运行记录')
  return get<JuniorResultData>(`/juniors/${juniorId.value}/result`, {
    run_id: runId.value,
    batch: batch.value ?? undefined
  })
})

const plans = computed(() => detail.data.value?.plans ?? [])
const filtered = computed(() => {
  const rows = detail.data.value?.admissions ?? []
  return batch.value ? rows.filter((r) => r.batch === batch.value) : rows
})
const paged = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))

function reload() {
  page.value = 1
  void router.replace({ path: route.path, query: {
    ...route.query,
    run_id: runId.value ? String(runId.value) : undefined,
    batch: batch.value ? String(batch.value) : undefined
  } })
  void detail.run()
}

function text(v: unknown) {
  return v === null || v === undefined || v === '' ? '无' : String(v)
}

watch(() => [route.query.run_id, route.query.batch], ([qRun, qBatch]) => {
  const nextRun = qRun ? Number(qRun) : null
  const nextBatch = qBatch ? Number(qBatch) : null
  if (nextRun !== runId.value || nextBatch !== batch.value) {
    runId.value = nextRun
    batch.value = nextBatch
    page.value = 1
    void detail.run()
  }
})

onMounted(async () => {
  await runs.run()
  await detail.run()
})
</script>

<template>
  <div>
    <div class="section">
      <div class="row-between">
        <div class="toolbar" style="margin-bottom: 0">
          <span class="muted">运行</span>
          <el-select v-model="runId" style="width: 280px" @change="reload">
            <el-option v-for="r in runs.data.value?.items ?? []" :key="r.run_id"
              :label="`R${r.run_id} · ${r.run_code}`" :value="r.run_id" :disabled="r.status !== 2" />
          </el-select>
          <span class="muted">批次</span>
          <el-select v-model="batch" clearable placeholder="全部批次" style="width: 120px" @change="reload">
            <el-option :value="1" label="第1批" />
            <el-option :value="2" label="第2批" />
            <el-option :value="3" label="第3批" />
            <el-option :value="4" label="第4批" />
          </el-select>
        </div>
        <div>
          <el-button @click="router.push('/results')">结果查询</el-button>
          <el-button @click="router.push(`/runs/${runId}`)">结果总览</el-button>
        </div>
      </div>
    </div>

    <PageState :loading="detail.loading.value" :error="detail.error.value" :empty="!detail.data.value">
      <template v-if="detail.data.value">
        <div class="section">
          <h3 class="section-title">
            初中 {{ detail.data.value.junior?.school_name ?? juniorId }} · 第二批名额分配子计划
          </h3>
          <el-table :data="plans" size="small">
            <el-table-column prop="plan_id" label="计划" width="70" />
            <el-table-column prop="school_id" label="高中" width="80" />
            <el-table-column prop="school_name" label="高中名称" min-width="130" />
            <el-table-column prop="init_quota" label="名额" width="70" />
            <el-table-column prop="admitted" label="录取" width="70" />
            <el-table-column prop="remain" label="净余额" width="75" />
            <el-table-column label="最低分" width="80">
              <template #default="{ row }">{{ text(row.min_score) }}</template>
            </el-table-column>
            <el-table-column label="末位考生" min-width="110">
              <template #default="{ row }">{{ text(row.last_student) }}</template>
            </el-table-column>
            <el-table-column label="末位分" width="80">
              <template #default="{ row }">{{ text(row.last_score) }}</template>
            </el-table-column>
            <el-table-column label="名单" width="80">
              <template #default="{ row }">
                <router-link :to="`/plans/${row.plan_id}?run_id=${runId}`">查看</router-link>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div class="section">
          <h3 class="section-title">该初中全部录取名单（含其他批次，共 {{ filtered.length }} 人）</h3>
          <el-table :data="paged" size="small">
            <el-table-column prop="batch" label="批次" width="65" />
            <el-table-column prop="plan_id" label="计划" width="70" />
            <el-table-column prop="school_id" label="高中" width="80" />
            <el-table-column prop="school_name" label="高中名称" min-width="130" />
            <el-table-column prop="category" label="类别" width="65" />
            <el-table-column prop="student_id" label="考生" width="90" />
            <el-table-column prop="student_name" label="姓名" width="110" />
            <el-table-column prop="grad_no" label="梯度" width="65" />
            <el-table-column prop="vol_no" label="志愿" width="65" />
            <el-table-column prop="seq_no" label="顺序号" width="80" />
            <el-table-column prop="total_score" label="总分" width="80" />
            <el-table-column prop="tie_no" label="同分序号" width="90" />
            <el-table-column label="操作" width="90">
              <template #default="{ row }">
                <router-link :to="`/students/${row.student_id}/track?run_id=${runId}`">轨迹</router-link>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination style="margin-top: 12px" layout="total, prev, pager, next"
            :total="filtered.length" :page-size="pageSize" :current-page="page"
            @current-change="(p: number) => (page = p)" />
        </div>
      </template>
    </PageState>
  </div>
</template>