<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { exportUrl, get, post } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import type { Page, RunRow, Version } from '../types'

const versions = useAsync(async () => {
  const d = await get<{ items: Version[] }>('/meta/versions')
  return d.items
})

const runs = useAsync(async () => {
  const d = await get<Page<RunRow>>('/runs', { page: 1, size: 50 })
  return d.items
})

const latestDone = computed(() => runs.data.value?.find((r) => r.status === 2) ?? null)

const backupName = ref<string | null>(null)
const generating = ref(false)
const genForm = reactive({ seed: 20261214, students: 2000, high_schools: 20, juniors: 30 })
const genResult = ref<Record<string, unknown> | null>(null)

async function rerun(id: number) {
  try {
    await ElMessageBox.confirm(`将清空当前明细并重跑运行 R${id}，是否继续？`, '重跑', {
      type: 'warning',
      confirmButtonText: '重跑',
      cancelButtonText: '取消'
    })
  } catch {
    return
  }
  try {
    const r = await post<{ run_id: number }>(`/runs/${id}/rerun`)
    ElMessage.success(`已生成新运行 R${r.run_id}`)
    await runs.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function reset() {
  try {
    await ElMessageBox.confirm('清空全部运行记录与明细（先备份整库），是否继续？', '重置运行表', {
      type: 'error',
      confirmButtonText: '清空',
      cancelButtonText: '取消'
    })
  } catch {
    return
  }
  try {
    const r = await post<{ backup: string }>('/runs/reset')
    backupName.value = r.backup
    ElMessage.success(`已备份到 ${r.backup}`)
    await runs.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function generate() {
  generating.value = true
  try {
    genResult.value = await post<Record<string, unknown>>('/data/generate', { ...genForm })
    ElMessage.success('生成完成（独立库）')
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    generating.value = false
  }
}

function statusType(s: number) {
  return s === 2 ? 'success' : s === 1 ? 'warning' : s === 3 ? 'danger' : 'info'
}

function openExport(kind: string) {
  if (latestDone.value) window.open(exportUrl(kind, latestDone.value.run_id), '_blank')
}

onMounted(() => {
  void versions.run()
  void runs.run()
})
</script>

<template>
  <div>
    <div class="section">
      <h3 class="section-title">数据版本</h3>
      <PageState :loading="versions.loading.value" :error="versions.error.value"
        :empty="!versions.data.value?.length">
        <el-table :data="versions.data.value ?? []" size="small">
          <el-table-column prop="year" label="年度" width="80" />
          <el-table-column prop="ver" label="版本" width="70" />
          <el-table-column prop="base_l" label="L" width="70" />
          <el-table-column prop="base_g1" label="G1" width="70" />
          <el-table-column prop="grad_step" label="Δ" width="60" />
          <el-table-column prop="grad_cnt" label="K" width="60" />
          <el-table-column prop="ctrl_b1" label="一批线" width="90" />
          <el-table-column prop="ctrl_b2" label="二批线" width="90" />
          <el-table-column prop="ctrl_b3" label="三批线" width="90" />
          <el-table-column prop="ctrl_b4" label="四批线" width="90" />
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="160" />
        </el-table>
      </PageState>
    </div>

    <div class="section">
      <div class="row-between">
        <h3 class="section-title">运行记录</h3>
        <div>
          <el-button size="small" @click="openExport('summary')">导出汇总</el-button>
          <el-button size="small" @click="openExport('details')">导出明细</el-button>
          <el-button size="small" type="danger" @click="reset">重置运行表</el-button>
        </div>
      </div>
      <el-alert v-if="backupName" type="success" :closable="false" show-icon
        :title="`最近一次备份：${backupName}（data/backup/，保留最近 5 份）`" />
      <PageState :loading="runs.loading.value" :error="runs.error.value" :empty="!runs.data.value?.length">
        <el-table :data="runs.data.value ?? []" size="small">
          <el-table-column prop="run_id" label="ID" width="70" />
          <el-table-column prop="run_code" label="运行号" min-width="170" />
          <el-table-column label="版本" width="100">
            <template #default="{ row }">{{ row.year }}-V{{ row.ver }}</template>
          </el-table-column>
          <el-table-column prop="scope_batch" label="范围" width="70" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="statusType(row.status)">{{ row.status_text }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="admitted" label="录取" width="70" />
          <el-table-column prop="remark" label="备注" min-width="220" />
          <el-table-column label="操作" width="160" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="$router.push(`/runs/${row.run_id}`)">结果</el-button>
              <el-button link :disabled="row.status !== 2" @click="rerun(row.run_id)">重跑</el-button>
            </template>
          </el-table-column>
        </el-table>
      </PageState>
    </div>

    <div class="section">
      <h3 class="section-title">模拟数据生成（独立库，不影响运行库）</h3>
      <div class="toolbar">
        <span class="muted">seed</span>
        <el-input-number v-model="genForm.seed" :min="1" />
        <span class="muted">考生</span>
        <el-input-number v-model="genForm.students" :min="10" :max="20000" :step="1000" />
        <span class="muted">高中</span>
        <el-input-number v-model="genForm.high_schools" :min="1" :max="150" />
        <span class="muted">初中</span>
        <el-input-number v-model="genForm.juniors" :min="1" :max="500" />
        <el-button type="primary" :loading="generating" @click="generate">生成</el-button>
      </div>
      <p class="muted">15 万规模请用命令行：python scripts/gen_bigdata.py --students 150000 --force</p>
      <pre v-if="genResult" class="mono">{{ JSON.stringify(genResult, null, 2) }}</pre>
    </div>
  </div>
</template>