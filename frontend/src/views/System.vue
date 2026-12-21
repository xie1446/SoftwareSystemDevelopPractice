<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, exportUrl, get, post, put } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import { useMetaStore } from '../stores/meta'
import type { Page, RunRow, Version } from '../types'

interface GeneratedItem {
  file: string
  size: number
  modified_at: string
  year?: number | null
  ver?: number | null
  seed?: number | null
  students?: number | null
  scale_cfg?: { students?: number; high?: number; juniors?: number } | null
  base_l?: number | null
  base_g1?: number | null
  grad_step?: number | null
  grad_cnt?: number | null
}

interface SwitchResult {
  ok: boolean
  file: string
  backup: string
  snapshots_archived?: string | null
  hash_filled?: boolean
  tip: string
}

const meta = useMetaStore()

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

const generated = useAsync(async () => {
  const d = await get<{ items: GeneratedItem[] }>('/data/generated')
  return d.items
})
const usingFile = ref<string | null>(null)
const deletingFile = ref<string | null>(null)
const switchInfo = ref<SwitchResult | null>(null)

function sizeText(n: number) {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  return `${Math.max(1, Math.round(n / 1024))} KB`
}

function scaleText(row: GeneratedItem) {
  const s = row.scale_cfg
  const students = s?.students ?? row.students
  const parts: string[] = []
  if (students != null) parts.push(`${students} 考生`)
  if (s?.high != null) parts.push(`${s.high} 高中`)
  if (s?.juniors != null) parts.push(`${s.juniors} 初中`)
  if (row.seed != null) parts.push(`seed ${row.seed}`)
  return parts.join(' / ') || '—'
}

async function useGenerated(file: string) {
  try {
    await ElMessageBox.confirm(
      `将先把当前运行库整库备份到 data/backup/（zk_sim_switch_*.db，保留最近 5 份），再用 ${file} 覆盖运行库 data/zk_sim.db；当前运行记录与历史快照会归档到备份目录。是否继续？`,
      '设为当前运行库',
      { type: 'warning', confirmButtonText: '切换', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  usingFile.value = file
  try {
    const r = await post<SwitchResult>('/data/use', { file })
    switchInfo.value = r
    ElMessage.success(`已切换运行库为 ${file}，原运行库已备份：${r.backup}`)
    await meta.reload()
    await Promise.all([versions.run(), runs.run(), generated.run()])
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    usingFile.value = null
  }
}

async function deleteGenerated(row: GeneratedItem) {
  try {
    await ElMessageBox.confirm(
      `将永久删除生成库文件 ${row.file}（${sizeText(row.size)}），删除后无法恢复；只删除 data/ 下的生成库文件，不影响当前运行库 data/zk_sim.db。是否继续？`,
      '删除生成库',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  deletingFile.value = row.file
  try {
    await del<{ ok: boolean; file: string }>(`/data/generated?file=${encodeURIComponent(row.file)}`)
    ElMessage.success(`已删除 ${row.file}`)
    if (switchInfo.value?.file === row.file) switchInfo.value = null
    await generated.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    deletingFile.value = null
  }
}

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
    ElMessage.success('生成完成（独立库，可在下方“生成库”列表里设为运行库）')
    await generated.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    generating.value = false
  }
}

function statusType(s: number) {
  return s === 2 ? 'success' : s === 1 ? 'warning' : s === 3 ? 'danger' : 'info'
}

function openExport(kind: string, format: 'csv' | 'xlsx' = 'csv') {
  if (latestDone.value) window.open(exportUrl(kind, latestDone.value.run_id, format), '_blank')
}

// ---------------- 版本参数配置 ----------------
const versionDialog = ref(false)
const versionSaving = ref(false)
const versionForm = reactive({
  year: 2027,
  ver: 1,
  base_l: 500,
  base_g1: 620,
  grad_step: 40,
  grad_cnt: 3,
  default_ctrl: 500,
  zz_rate: 10,
  p2_rate: 50,
  remark: ''
})
const calcK = computed(() => {
  if (!versionForm.base_l || !versionForm.base_g1 || !versionForm.grad_step) return 0
  if (versionForm.base_g1 <= versionForm.base_l || versionForm.grad_step <= 0) return 0
  return Math.ceil((versionForm.base_g1 - versionForm.base_l) / versionForm.grad_step)
})

function defaultCtrlText(v: Version) {
  const vals = [v.ctrl_b1, v.ctrl_b2, v.ctrl_b3, v.ctrl_b4]
  if (vals.every((x) => x === vals[0])) return String(vals[0] ?? '—')
  return `一${vals[0]} / 二${vals[1]} / 三${vals[2]} / 四${vals[3]}`
}

const calculatingG1 = ref(false)
const gradientHint = ref('')

async function calculateG1() {
  const { year, ver } = versionForm
  calculatingG1.value = true
  try {
    const data = await get<{ base_g1: number; students: number; target: number; included: number }>(
      `/meta/versions/${year}/${ver}/first-gradient`
    )
    if (!versionDialog.value || year !== versionForm.year || ver !== versionForm.ver) return
    if (data.base_g1 <= versionForm.base_l || !versionForm.grad_step) {
      ElMessage.warning(`计算得到 G1 为 ${data.base_g1} 分。请确保 G1 高于最低控制线且步长为正，原参数已保留。`)
      return
    }
    versionForm.base_g1 = data.base_g1
    versionForm.grad_cnt = calcK.value
    gradientHint.value = `共 ${data.students} 人，取第 ${data.target} 名的分数 ${data.base_g1} 分，含同分共 ${data.included} 人。保存后生效。`
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    calculatingG1.value = false
  }
}

function editVersion(v: Version) {
  gradientHint.value = ''
  versionForm.year = v.year
  versionForm.ver = v.ver
  versionForm.base_l = v.base_l
  versionForm.base_g1 = v.base_g1
  versionForm.grad_step = v.grad_step
  versionForm.grad_cnt = v.grad_cnt
  versionForm.default_ctrl = v.ctrl_b1
  versionForm.zz_rate = v.zz_rate
  versionForm.p2_rate = v.p2_rate
  versionForm.remark = v.remark ?? ''
  versionDialog.value = true
}

function useLAsDefaultCtrl() {
  versionForm.default_ctrl = versionForm.base_l
}

async function saveVersion() {
  versionSaving.value = true
  try {
    const defaultCtrl = versionForm.default_ctrl
    await put(`/meta/versions/${versionForm.year}/${versionForm.ver}`, {
      base_l: versionForm.base_l,
      base_g1: versionForm.base_g1,
      grad_step: versionForm.grad_step,
      grad_cnt: versionForm.grad_cnt,
      ctrl_b1: defaultCtrl,
      ctrl_b2: defaultCtrl,
      ctrl_b3: defaultCtrl,
      ctrl_b4: defaultCtrl,
      zz_rate: versionForm.zz_rate,
      p2_rate: versionForm.p2_rate,
      remark: versionForm.remark
    })
    ElMessage.success('版本参数已更新并记录到版本备注')
    versionDialog.value = false
    await meta.reload()
    await versions.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  } finally {
    versionSaving.value = false
  }
}

onMounted(() => {
  void versions.run()
  void runs.run()
  void generated.run()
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
          <el-table-column label="默认计划控制线" width="150">
            <template #default="{ row }">{{ defaultCtrlText(row) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="160" />
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button link type="primary" @click="editVersion(row)">编辑</el-button>
            </template>
          </el-table-column>
        </el-table>
        <p class="muted" style="margin-top: 8px">
          说明：默认计划控制线仅用于生成计划，默认等于 L，四批一致时只显示一个值，<b>不是各批次录取分数线</b>。
          实际投档门槛：一批、二批取 max(L, 各计划 ctrl_line)，三、四批取 L；最低录取分请到「统计」或「结果查询」页查看。
        </p>
      </PageState>
    </div>

    <div class="section">
      <div class="row-between">
        <h3 class="section-title">运行记录</h3>
        <div>
          <el-button size="small" @click="openExport('summary', 'csv')">导出汇总 CSV</el-button>
          <el-button size="small" @click="openExport('details', 'csv')">导出明细 CSV</el-button>
          <el-button size="small" @click="openExport('plans', 'xlsx')">导出计划 XLSX</el-button>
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

    <div class="section">
      <h3 class="section-title">生成库：设为当前运行库</h3>
      <p class="muted">
        生成器产出的是独立库（data/zk_gen_*.db、data/zk_big.db），不会自动影响运行库。
        点「设为运行库」会先把当前运行库整库备份到 data/backup/（zk_sim_switch_*.db，保留最近 5 份），
        再原位覆盖 data/zk_sim.db，并把旧运行快照归档到备份目录，避免新旧库的 run_id 串号。
      </p>
      <el-alert v-if="switchInfo" type="success" :closable="false" show-icon
        :title="`已切换为 ${switchInfo.file}；原运行库备份 ${switchInfo.backup}${switchInfo.snapshots_archived ? '；旧快照归档 ' + switchInfo.snapshots_archived : ''}。${switchInfo.tip}`" />
      <PageState :loading="generated.loading.value" :error="generated.error.value"
        :empty="!generated.data.value?.length">
        <el-table :data="generated.data.value ?? []" size="small">
          <el-table-column prop="file" label="文件" min-width="220" />
          <el-table-column label="版本" width="105">
            <template #default="{ row }">{{ row.year ? `${row.year}-V${row.ver}` : '—' }}</template>
          </el-table-column>
          <el-table-column label="参数" width="205">
            <template #default="{ row }">
              {{ row.base_l != null ? `L${row.base_l} / G1 ${row.base_g1} / Δ${row.grad_step} / K${row.grad_cnt}` : '—' }}
            </template>
          </el-table-column>
          <el-table-column label="规模" min-width="200">
            <template #default="{ row }">{{ scaleText(row) }}</template>
          </el-table-column>
          <el-table-column label="大小" width="90">
            <template #default="{ row }">{{ sizeText(row.size) }}</template>
          </el-table-column>
          <el-table-column prop="modified_at" label="修改时间" width="165" />
          <el-table-column label="操作" width="190" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" :loading="usingFile === row.file"
                :disabled="!!deletingFile || (!!usingFile && usingFile !== row.file)" @click="useGenerated(row.file)">
                设为运行库
              </el-button>
              <el-button link type="danger" :loading="deletingFile === row.file"
                :disabled="!!usingFile || (!!deletingFile && deletingFile !== row.file)" @click="deleteGenerated(row)">
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </PageState>
    </div>

    <el-dialog v-model="versionDialog" title="编辑版本参数" width="640px">
      <el-form label-width="130px">
        <el-form-item label="数据版本">
          <el-tag>{{ versionForm.year }}-V{{ versionForm.ver }}</el-tag>
        </el-form-item>
        <el-form-item label="最低控制线 L">
          <el-input-number v-model="versionForm.base_l" :min="1" />
        </el-form-item>
        <el-form-item label="第一梯度线 G1">
          <el-input-number v-model="versionForm.base_g1" :min="1" @change="gradientHint = ''" />
          <el-button style="margin-left: 8px" :loading="calculatingG1" @click="calculateG1">
            按前 10% 计算
          </el-button>
          <div v-if="gradientHint" class="muted">{{ gradientHint }}</div>
        </el-form-item>
        <el-form-item label="梯度步长 Δ">
          <el-input-number v-model="versionForm.grad_step" :min="1" />
        </el-form-item>
        <el-form-item label="梯度档数 K">
          <el-input-number v-model="versionForm.grad_cnt" :min="1" />
          <span class="muted" style="margin-left: 8px">
            按公式 K = ceil((G1 − L) / Δ) = {{ calcK }}；保存时若不一致会被拒绝
          </span>
        </el-form-item>
        <el-form-item label="默认计划控制线">
          <el-button size="small" style="margin-right: 8px" @click="useLAsDefaultCtrl">设为 L</el-button>
          <el-input-number v-model="versionForm.default_ctrl" :min="1" style="width: 130px" />
          <span class="muted" style="margin-left: 8px">仅生成计划用，默认等于 L，不抬高投档门槛</span>
        </el-form-item>
        <el-form-item label="自招比例 / 二批比例">
          <el-input-number v-model="versionForm.zz_rate" :min="0" :max="100" /> %
          <el-input-number v-model="versionForm.p2_rate" :min="0" :max="100" style="margin-left: 8px" /> %
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="versionForm.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="versionDialog = false">取消</el-button>
        <el-button type="primary" :loading="versionSaving" :disabled="calculatingG1" @click="saveVersion">保存并校验</el-button>
      </template>
    </el-dialog>
  </div>
</template>