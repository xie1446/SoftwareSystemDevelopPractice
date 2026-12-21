<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { exportUrl, get } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import type { Page, RunRow, TrackData, Volunteer } from '../types'

const route = useRoute()
const studentId = computed(() => String(route.params.id))
const runId = ref<number | null>(route.query.run_id ? Number(route.query.run_id) : null)

const track = useAsync(async (isCurrent) => {
  if (!runId.value) {
    const runs = await get<Page<RunRow>>('/runs', { page: 1, size: 1 })
    if (!isCurrent()) return null
    runId.value = runs.items[0]?.run_id ?? null
  }
  if (!runId.value) throw new Error('没有可用的运行记录，请先执行投档')
  return get<TrackData>(`/students/${studentId.value}/track`, { run_id: runId.value })
})

const batches = computed(() => track.data.value?.batches.filter((b) => b.volunteers.length) ?? [])

function conclusionType(c: Volunteer['conclusion']) {
  return c === 'ADMITTED' ? 'success' : c === 'EXITED' ? 'info' : 'danger'
}

function conclusionText(c: Volunteer['conclusion']) {
  return c === 'ADMITTED' ? '录取' : c === 'EXITED' ? '已退出（前批录取）' : '未录取'
}

function quotaText(v: Volunteer) {
  if (v.quota_before === null || v.quota_after === null) return '—（无日志）'
  return `${v.quota_before} → ${v.quota_after}`
}

function openExport() {
  if (runId.value) window.open(exportUrl('students', runId.value), '_blank')
}

watch(() => [route.params.id, route.query.run_id], ([, q]) => {
  runId.value = q ? Number(q) : null
  void track.run()
})

onMounted(() => {
  void track.run()
})
</script>

<template>
  <div>
    <PageState :loading="track.loading.value" :error="track.error.value" :empty="!track.data.value">
      <template v-if="track.data.value">
        <div class="card-grid">
          <div class="metric">
            <div class="metric-label">考生</div>
            <div class="metric-value small">{{ track.data.value.student.name }}（{{ track.data.value.student.student_id }}）</div>
          </div>
          <div class="metric">
            <div class="metric-label">总分</div>
            <div class="metric-value">{{ track.data.value.student.total_score }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">同分序号</div>
            <div class="metric-value">{{ track.data.value.student.tie_no }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">初中</div>
            <div class="metric-value small">{{ track.data.value.student.junior_name }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">梯度档</div>
            <div class="metric-value">{{ track.data.value.gradient ?? '低于 L' }}</div>
          </div>
          <div class="metric">
            <div class="metric-label">最终结果</div>
            <div class="metric-value small">
              <el-tag :type="track.data.value.final === 'ADMITTED' ? 'success' : 'danger'">
                {{ track.data.value.final === 'ADMITTED' ? '已录取' : '未录取' }}
              </el-tag>
              <span v-if="track.data.value.final_reason" class="mono" style="margin-left: 8px">
                {{ track.data.value.final_reason }}
              </span>
            </div>
          </div>
        </div>

        <div class="section">
          <div class="row-between">
            <h3 class="section-title">逐志愿时间线</h3>
            <div>
              <el-button size="small" @click="openExport">
                导出考生结果 CSV
              </el-button>
              <el-button size="small" @click="$router.push(`/runs/${runId}`)">返回结果</el-button>
            </div>
          </div>
          <div class="muted" style="margin-bottom: 10px">
            参数：L={{ track.data.value.params.L }} / G1={{ track.data.value.params.G1 }} /
            Δ={{ track.data.value.params.STEP }} / K={{ track.data.value.params.K }}；运行 R{{ track.data.value.run.run_id }}
          </div>

          <el-empty v-if="!batches.length" description="该考生没有填报志愿" />
          <div v-for="b in batches" :key="b.batch">
            <h4>第 {{ b.batch }} 批</h4>
            <div v-for="v in b.volunteers" :key="`${v.batch}-${v.vol_no}`"
              class="timeline-card" :class="v.conclusion.toLowerCase()">
              <div class="row-between">
                <div>
                  志愿 {{ v.vol_no }} · {{ v.school_name }}（{{ v.school_id }}）· 计划 {{ v.plan_id ?? '—' }}
                </div>
                <el-tag :type="conclusionType(v.conclusion)">{{ conclusionText(v.conclusion) }}</el-tag>
              </div>
              <div class="muted" style="margin-top: 6px">
                原因码：{{ v.reason_code ?? '—' }} · 余额：{{ quotaText(v) }} · 顺序号：{{ v.seq_no ?? '—' }} ·
                证据：{{ v.evidence === 'bid_log' ? '投档日志' : '按规则回推（日志缺失）' }}
              </div>
            </div>
          </div>
        </div>
      </template>
    </PageState>
  </div>
</template>