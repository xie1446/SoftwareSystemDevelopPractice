<script setup lang="ts">
import { markRaw, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, post, put, upload } from '../api/http'
import { useTablePage } from '../composables/useTablePage'
import { useAsync } from '../composables/useAsync'
import { useMetaStore } from '../stores/meta'
import PageState from '../components/PageState.vue'
import type { Page, PlanRow, SchoolRow, StudentRow } from '../types'

const meta = useMetaStore()
const tab = ref('schools')

// ---------------- 学校 ----------------
const schoolPage = ref(1)
const schoolKeyword = ref('')
const schools = useAsync(() =>
  get<Page<SchoolRow>>('/schools', { page: schoolPage.value, size: 20, keyword: schoolKeyword.value })
)
const schoolDialog = ref(false)
const schoolEditing = ref<string | null>(null)
const schoolForm = reactive({
  school_id: '',
  school_name: '',
  school_type: 'H',
  district: '',
  recv_batch: 3,
  zz_flag: 0,
  total_quota: 10
})

watch(() => schoolForm.recv_batch, (batch) => {
  if (batch === 4) schoolForm.zz_flag = 0
})

function openSchool(row?: SchoolRow) {
  schoolEditing.value = row?.school_id ?? null
  schoolForm.school_id = row?.school_id ?? ''
  schoolForm.school_name = row?.school_name ?? ''
  schoolForm.school_type = row?.school_type ?? 'H'
  schoolForm.district = row?.district ?? ''
  schoolForm.recv_batch = row?.recv_batch ?? 3
  schoolForm.zz_flag = row?.zz_flag ?? 0
  schoolForm.total_quota = row?.total_quota ?? 10
  schoolDialog.value = true
}

async function saveSchool() {
  try {
    const payload = {
      school_name: schoolForm.school_name,
      district: schoolForm.district,
      recv_batch: schoolForm.school_type === 'H' ? schoolForm.recv_batch : null,
      zz_flag: schoolForm.school_type === 'H' && schoolForm.recv_batch !== 4 ? schoolForm.zz_flag : 0,
      total_quota: schoolForm.school_type === 'H' ? schoolForm.total_quota : null
    }
    if (schoolEditing.value) {
      await put(`/schools/${schoolEditing.value}`, payload)
      ElMessage.success('学校已修改')
    } else {
      await post('/schools', { ...payload, school_id: schoolForm.school_id, school_type: schoolForm.school_type })
      ElMessage.success('学校已新增')
    }
    schoolDialog.value = false
    await schools.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function softDelete(id: string) {
  try {
    await del(`/schools/${id}`)
    ElMessage.success(`已软删 ${id}（status=0）`)
    await schools.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

// ---------------- 计划 ----------------
const planYear = ref(meta.year)
const plans = useAsync(async () => {
  await meta.load()
  const d = await get<{ items: PlanRow[] }>('/plans', { year: meta.year, ver: meta.ver, school_id: schoolFilter.value || undefined })
  return markRaw(d.items)
})
const schoolFilter = ref('')
const planDialog = ref(false)
const planEditing = ref<number | null>(null)
const planForm = reactive({
  school_id: '',
  batch: 3,
  category: 'TK',
  junior_id: '',
  init_quota: 1,
  ctrl_line: meta.current?.base_l ?? 500,
  status: 1
})

function openPlan(row?: PlanRow) {
  planEditing.value = row?.plan_id ?? null
  planForm.school_id = row?.school_id ?? ''
  planForm.batch = row?.batch ?? 3
  planForm.category = row?.category ?? 'TK'
  planForm.junior_id = row?.junior_id ?? ''
  planForm.init_quota = row?.init_quota ?? 1
  planForm.ctrl_line = row?.ctrl_line ?? meta.current?.base_l ?? 500
  planForm.status = row?.status ?? 1
  planDialog.value = true
}

async function savePlan() {
  try {
    const payload: Record<string, unknown> = {
      init_quota: planForm.init_quota,
      ctrl_line: planForm.ctrl_line,
      status: planForm.status,
      junior_id: planForm.category === 'MB' ? (planForm.junior_id || null) : null
    }
    if (planEditing.value) {
      await put(`/plans/${planEditing.value}`, payload)
      ElMessage.success('计划已修改')
    } else {
      await post('/plans', {
        year: meta.year,
        ver: meta.ver,
        school_id: planForm.school_id,
        batch: planForm.batch,
        category: planForm.category,
        ...payload
      })
      ElMessage.success('计划已新增')
    }
    planDialog.value = false
    await plans.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function deletePlan(row: PlanRow) {
  try {
    await ElMessageBox.confirm(`删除计划 ${row.plan_id}（${row.school_id} 第${row.batch}批 ${row.category}）？如已有历史运行引用，系统会拒绝并提示改为停用。`,
      '删除/停用计划', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
  } catch { return }
  try {
    await del(`/plans/${row.plan_id}`)
    ElMessage.success('计划已删除')
    await plans.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function disablePlan(row: PlanRow) {
  try {
    await put(`/plans/${row.plan_id}`, { status: 0 })
    ElMessage.success(`计划 ${row.plan_id} 已停用`)
    await plans.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

// ---------------- 切分预览与可修订生成 ----------------
const previewDialog = ref(false)
const previewForm = reactive({ school_id: 'H4', zz_flag: 0, replace: false })
const previewData = ref<{
  split: Record<string, number>
  subplans: Array<{ junior_id: string; quota: number }>
  checks: Record<string, boolean>
} | null>(null)
const previewSubplans = ref<Array<{ junior_id: string; quota: number }>>([])

async function doPreview() {
  try {
    const d = await post<{
      split: Record<string, number>
      subplans: Array<{ junior_id: string; quota: number }>
      checks: Record<string, boolean>
    }>('/plans/preview', { school_id: previewForm.school_id, zz_flag: previewForm.zz_flag })
    previewData.value = d
    previewSubplans.value = d.subplans.map((x) => ({ ...x }))
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

const revisedSubplanSum = () => previewSubplans.value.reduce((s, x) => s + Number(x.quota || 0), 0)

async function doGenerate() {
  if (!previewData.value) {
    ElMessage.warning('请先预览切分结果')
    return
  }
  if (previewSubplans.value.length && revisedSubplanSum() !== Number(previewData.value.split.mb || 0)) {
    ElMessage.error(`二批子计划合计 ${revisedSubplanSum()} 不等于应切分二批名额 ${previewData.value.split.mb}，请先修订`)
    return
  }
  try {
    const r = await post<{ count: number }>('/plans/generate', {
      year: meta.year,
      ver: meta.ver,
      school_id: previewForm.school_id,
      zz_flag: previewForm.zz_flag,
      replace: previewForm.replace,
      junior_alloc: previewSubplans.value.length ? previewSubplans.value : undefined
    })
    ElMessage.success(`已按预览修订生成 ${r.count} 条计划`)
    previewDialog.value = false
    await plans.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

// ---------------- 考生 ----------------
const studentPage = ref(1)
const studentKeyword = ref('')
const students = useAsync(() =>
  get<Page<StudentRow>>('/students', {
    year: meta.year,
    ver: meta.ver,
    page: studentPage.value,
    size: 20,
    keyword: studentKeyword.value
  })
)
const studentDialog = ref(false)
const studentEditing = ref<string | null>(null)
const studentForm = reactive({
  student_id: '',
  name: '',
  junior_id: '',
  total_score: 600,
  tie_no: 1,
  status: 1
})

function openStudent(row?: StudentRow) {
  studentEditing.value = row?.student_id ?? null
  studentForm.student_id = row?.student_id ?? ''
  studentForm.name = row?.name ?? ''
  studentForm.junior_id = row?.junior_id ?? ''
  studentForm.total_score = row?.total_score ?? 600
  studentForm.tie_no = row?.tie_no ?? 1
  studentForm.status = row?.status ?? 1
  studentDialog.value = true
}

async function saveStudent() {
  try {
    const payload: Record<string, unknown> = {
      name: studentForm.name,
      junior_id: studentForm.junior_id,
      total_score: studentForm.total_score,
      tie_no: studentForm.tie_no,
      status: studentForm.status
    }
    if (studentEditing.value) {
      await put(`/students/${studentEditing.value}`, payload)
      ElMessage.success('考生已修改')
    } else {
      await post('/students', { ...payload, student_id: studentForm.student_id, year: meta.year, ver: meta.ver })
      ElMessage.success('考生已新增')
    }
    studentDialog.value = false
    await students.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function deleteStudent(row: StudentRow) {
  try {
    await ElMessageBox.confirm(`删除考生 ${row.student_id}（${row.name}）及其资格/志愿关联？`, '删除考生',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
  } catch { return }
  try {
    await del(`/students/${row.student_id}`)
    ElMessage.success('考生已删除')
    await students.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

// ---------------- 自招资格 ----------------
const quals = useAsync(async () => {
  await meta.load()
  const d = await get<{ items: Array<Record<string, unknown>> }>('/qualifications', {
    year: meta.year,
    ver: meta.ver
  })
  return d.items
})
const qualDialog = ref(false)
const qualEditing = ref<{ student_id: string; school_id: string } | null>(null)
const qualForm = reactive({ student_id: '', school_id: '', qual_status: 1, rank_no: 1, score_snapshot: 0 })

function openQual(row?: Record<string, unknown>) {
  qualEditing.value = row ? { student_id: String(row.student_id), school_id: String(row.school_id) } : null
  qualForm.student_id = row ? String(row.student_id) : ''
  qualForm.school_id = row ? String(row.school_id) : ''
  qualForm.qual_status = row ? Number(row.qual_status ?? 1) : 1
  qualForm.rank_no = row ? Number(row.rank_no ?? 1) : 1
  qualForm.score_snapshot = row ? Number(row.score_snapshot ?? 0) : 0
  qualDialog.value = true
}

async function saveQual() {
  try {
    if (qualEditing.value) {
      await put(`/qualifications/${qualEditing.value.student_id}/${qualEditing.value.school_id}`, {
        qual_status: qualForm.qual_status,
        rank_no: qualForm.rank_no,
        score_snapshot: qualForm.score_snapshot
      })
      ElMessage.success('自招资格已修改')
    } else {
      await post('/qualifications', { ...qualForm })
      ElMessage.success('自招资格已新增')
    }
    qualDialog.value = false
    await quals.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function deleteQual(row: Record<string, unknown>) {
  try {
    await del(`/qualifications/${row.student_id}/${row.school_id}`)
    ElMessage.success('自招资格已删除')
    await quals.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

// ---------------- 志愿 ----------------
const volunteerStudent = ref('')
const volunteers = useAsync(async () => {
  if (!volunteerStudent.value.trim()) return []
  const d = await get<{ items: Array<Record<string, unknown>> }>('/volunteers', {
    student_id: volunteerStudent.value
  })
  return d.items
})
const volDialog = ref(false)
const volEditing = ref<{ student_id: string; batch: number; vol_no: number } | null>(null)
const volForm = reactive({ student_id: 'K01', batch: 3, vol_no: 1, school_id: '' })

function openVol(row?: Record<string, unknown>) {
  volEditing.value = row ? {
    student_id: String(row.student_id ?? volunteerStudent.value),
    batch: Number(row.batch),
    vol_no: Number(row.vol_no)
  } : null
  volForm.student_id = row ? String(row.student_id ?? volunteerStudent.value) : volunteerStudent.value
  volForm.batch = row ? Number(row.batch) : 3
  volForm.vol_no = row ? Number(row.vol_no) : 1
  volForm.school_id = row ? String(row.school_id) : ''
  volDialog.value = true
}

async function saveVol() {
  try {
    if (volEditing.value) {
      await put(`/volunteers/${volEditing.value.student_id}/${volEditing.value.batch}/${volEditing.value.vol_no}`, {
        school_id: volForm.school_id
      })
      ElMessage.success('志愿已修改')
    } else {
      const r = await post<{ warnings?: string[] }>('/volunteers', { ...volForm })
      ElMessage.success(`志愿已新增${r.warnings?.length ? '（' + r.warnings.join('；') + '）' : ''}`)
    }
    volDialog.value = false
    volunteerStudent.value = volForm.student_id
    await volunteers.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function deleteVol(row: Record<string, unknown>) {
  try {
    await ElMessageBox.confirm(`删除第 ${row.batch} 批志愿 ${row.vol_no}（${row.school_id}）？同批后续志愿序号会自动前移。`,
      '删除志愿', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
  } catch { return }
  try {
    await del(`/volunteers/${row.student_id ?? volunteerStudent.value}/${row.batch}/${row.vol_no}`)
    ElMessage.success('志愿已删除，同批序号已自动前移')
    await volunteers.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

// ---------------- 导入向导 ----------------
const importDialog = ref(false)
const importKind = ref('school')
const importFile = ref<File | null>(null)
const importReport = ref<Record<string, unknown> | null>(null)
const importing = ref(false)

function onFileChange(file: { raw?: File }) {
  importFile.value = file.raw ?? null
  importReport.value = null
}

function pickFile(e: Event) {
  const input = e.target as HTMLInputElement
  onFileChange({ raw: input.files?.[0] })
}

async function doImport() {
  if (!importFile.value) {
    ElMessage.warning('先选择 CSV 文件')
    return
  }
  importing.value = true
  try {
    const rep = await upload<Record<string, unknown>>(`/imports/${importKind.value}`, importFile.value)
    importReport.value = rep
    ElMessage.success(`导入完成：${rep.imported} 行，警告 ${rep.warning_count} 条（重复策略：${rep.duplicate_policy ?? 'reject'}）`)
    await loadTab()
  } catch (e) {
    const err = e as { message: string; detail?: { report?: Record<string, unknown> } }
    if (err.detail?.report) importReport.value = err.detail.report
    ElMessage.error(err.message)
  } finally {
    importing.value = false
  }
}

function paging(p: number) {
  schoolPage.value = p
  void schools.run()
}

function pagingStudent(p: number) {
  studentPage.value = p
  void students.run()
}

// 打开哪个标签就查询哪一类数据，避免隐藏的计划表阻塞学校列表。
function loadTab() {
  switch (tab.value) {
    case 'plans': return plans.run()
    case 'students': return students.run()
    case 'quals': return quals.run()
    case 'volunteers': return volunteers.run()
    default: return schools.run()
  }
}
watch(tab, loadTab)

onMounted(async () => {
  await meta.load()
  planYear.value = meta.year
  await loadTab()
})
const { page: planPage, rows: planRowsPage } = useTablePage(() => plans.data.value)
const { page: qualPage, rows: qualRowsPage } = useTablePage(() => quals.data.value)
</script>

<template>
  <div>
    <div class="toolbar">
      <el-button type="primary" @click="importDialog = true">导入向导</el-button>
      <el-button @click="previewDialog = true">计划切分预览与修订生成</el-button>
      <span class="muted">数据版本 {{ meta.year }}-V{{ meta.ver }}（已有运行在运行时禁止修改，可新建数据版本或重建版本库）</span>
    </div>

    <el-tabs v-model="tab" type="border-card">
      <el-tab-pane lazy label="学校" name="schools">
        <div class="toolbar">
          <el-input v-model="schoolKeyword" placeholder="按编号/名称搜索" style="width: 220px" clearable
            @keyup.enter="schools.run()" />
          <el-button @click="schools.run()">查询</el-button>
          <el-button type="primary" @click="openSchool()">新增学校</el-button>
        </div>
        <PageState :loading="schools.loading.value" :error="schools.error.value"
          :empty="!schools.data.value?.items.length">
          <el-table :data="schools.data.value?.items ?? []" size="small">
            <el-table-column prop="school_id" label="编号" width="90" />
            <el-table-column prop="school_name" label="名称" min-width="150" />
            <el-table-column prop="school_type" label="类型" width="70" />
            <el-table-column prop="district" label="区" width="90" />
            <el-table-column prop="recv_batch" label="接收批次" width="90" />
            <el-table-column prop="zz_flag" label="自招" width="70" />
            <el-table-column prop="total_quota" label="总计划" width="90" />
            <el-table-column prop="plan_cnt" label="计划条数" width="90" />
            <el-table-column label="状态" width="80">
              <template #default="{ row }">
                <el-tag :type="row.status === 1 ? 'success' : 'info'">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="130">
              <template #default="{ row }">
                <el-button link type="primary" @click="openSchool(row)">编辑</el-button>
                <el-button link type="danger" @click="softDelete(row.school_id)">软删</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination style="margin-top: 12px" layout="total, prev, pager, next"
            :total="schools.data.value?.total ?? 0" :page-size="20" :current-page="schoolPage"
            @current-change="paging" />
        </PageState>
      </el-tab-pane>

      <el-tab-pane lazy label="计划" name="plans">
        <div class="toolbar">
          <el-input v-model="schoolFilter" placeholder="按高中编号筛选" style="width: 160px" clearable
            @keyup.enter="plans.run()" />
          <el-button @click="plans.run()">查询</el-button>
          <el-button type="primary" @click="openPlan()">新增计划</el-button>
        </div>
        <PageState :loading="plans.loading.value" :error="plans.error.value" :empty="!plans.data.value?.length">
          <el-table :data="planRowsPage" size="small" max-height="520">
            <el-table-column prop="plan_id" label="ID" width="65" />
            <el-table-column prop="school_id" label="学校" width="75" />
            <el-table-column prop="batch" label="批次" width="60" />
            <el-table-column prop="category" label="类别" width="60" />
            <el-table-column prop="junior_name" label="初中" min-width="110" />
            <el-table-column prop="init_quota" label="初始" width="65" />
            <el-table-column prop="ctrl_line" label="控制线" width="75" />
            <el-table-column prop="transfer_in" label="转入" width="65" />
            <el-table-column prop="eff_quota" label="有效" width="65" />
            <el-table-column prop="admitted" label="录取" width="65" />
            <el-table-column prop="remain" label="余额" width="65" />
            <el-table-column label="操作" width="210" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openPlan(row)">修订</el-button>
                <el-button link type="warning" @click="disablePlan(row)">停用</el-button>
                <el-button link type="danger" @click="deletePlan(row)">删除</el-button>
                <router-link :to="`/plans/${row.plan_id}`" style="margin-left: 6px">名单</router-link>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination v-if="(plans.data.value?.length ?? 0) > 50" v-model:current-page="planPage"
            :total="plans.data.value?.length ?? 0" :page-size="50" layout="total, prev, pager, next" />
        </PageState>
      </el-tab-pane>

      <el-tab-pane lazy label="考生" name="students">
        <div class="toolbar">
          <el-input v-model="studentKeyword" placeholder="按编号/姓名搜索" style="width: 220px" clearable
            @keyup.enter="students.run()" />
          <el-button @click="students.run()">查询</el-button>
          <el-button type="primary" @click="openStudent()">新增考生</el-button>
        </div>
        <PageState :loading="students.loading.value" :error="students.error.value"
          :empty="!students.data.value?.items.length">
          <el-table :data="students.data.value?.items ?? []" size="small">
            <el-table-column prop="student_id" label="编号" width="100" />
            <el-table-column prop="name" label="姓名" width="110" />
            <el-table-column prop="junior_name" label="初中" min-width="130" />
            <el-table-column prop="total_score" label="总分" width="80" />
            <el-table-column prop="tie_no" label="同分序号" width="90" />
            <el-table-column label="操作" width="180">
              <template #default="{ row }">
                <el-button link type="primary" @click="openStudent(row)">编辑</el-button>
                <el-button link type="danger" @click="deleteStudent(row)">删除</el-button>
                <router-link :to="`/students/${row.student_id}/track`" style="margin-left: 6px">轨迹</router-link>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination style="margin-top: 12px" layout="total, prev, pager, next"
            :total="students.data.value?.total ?? 0" :page-size="20" :current-page="studentPage"
            @current-change="pagingStudent" />
        </PageState>
      </el-tab-pane>

      <el-tab-pane lazy label="自招资格" name="quals">
        <div class="toolbar">
          <el-button type="primary" @click="openQual()">新增自招资格</el-button>
        </div>
        <PageState :loading="quals.loading.value" :error="quals.error.value" :empty="!quals.data.value?.length">
          <el-table :data="qualRowsPage" size="small">
            <el-table-column prop="school_id" label="高中" width="90" />
            <el-table-column prop="school_name" label="学校" min-width="130" />
            <el-table-column prop="rank_no" label="校内排名" width="90" />
            <el-table-column prop="student_id" label="考生" width="95" />
            <el-table-column prop="student_name" label="姓名" width="110" />
            <el-table-column prop="total_score" label="总分" width="80" />
            <el-table-column prop="qual_status" label="状态" width="70" />
            <el-table-column label="操作" width="140">
              <template #default="{ row }">
                <el-button link type="primary" @click="openQual(row)">编辑</el-button>
                <el-button link type="danger" @click="deleteQual(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination v-if="(quals.data.value?.length ?? 0) > 50" v-model:current-page="qualPage"
            :total="quals.data.value?.length ?? 0" :page-size="50" layout="total, prev, pager, next" />
        </PageState>
      </el-tab-pane>

      <el-tab-pane lazy label="志愿" name="volunteers">
        <div class="toolbar">
          <el-input v-model="volunteerStudent" style="width: 180px" placeholder="考生编号" />
          <el-button @click="volunteers.run()">查询</el-button>
          <el-button type="primary" @click="openVol()">新增志愿</el-button>
          <span class="muted">一批 1 个、二批 3 个、三批 6 个、四批 6 个；同批次序号必须连续</span>
        </div>
        <PageState :loading="volunteers.loading.value" :error="volunteers.error.value"
          :empty="!volunteers.data.value?.length">
          <el-table :data="volunteers.data.value ?? []" size="small">
            <el-table-column prop="batch" label="批次" width="70" />
            <el-table-column prop="vol_no" label="志愿序号" width="90" />
            <el-table-column prop="school_id" label="学校" width="90" />
            <el-table-column prop="school_name" label="名称" min-width="140" />
            <el-table-column prop="valid_flag" label="有效" width="70" />
            <el-table-column prop="invalid_reason" label="无效原因" min-width="140" />
            <el-table-column label="操作" width="130">
              <template #default="{ row }">
                <el-button link type="primary" @click="openVol(row)">编辑</el-button>
                <el-button link type="danger" @click="deleteVol(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </PageState>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="schoolDialog" :title="schoolEditing ? `编辑学校 ${schoolEditing}` : '新增学校'" width="480px">
      <el-form label-width="90px">
        <el-form-item label="编号">
          <el-input v-model="schoolForm.school_id" :disabled="!!schoolEditing" />
        </el-form-item>
        <el-form-item label="名称"><el-input v-model="schoolForm.school_name" /></el-form-item>
        <el-form-item label="类型">
          <el-radio-group v-model="schoolForm.school_type" :disabled="!!schoolEditing">
            <el-radio value="H">高中</el-radio>
            <el-radio value="J">初中</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="区"><el-input v-model="schoolForm.district" /></el-form-item>
        <template v-if="schoolForm.school_type === 'H'">
          <el-form-item label="接收批次">
            <el-select v-model="schoolForm.recv_batch" style="width: 120px">
              <el-option :value="3" label="第三批" />
              <el-option :value="4" label="第四批" />
            </el-select>
          </el-form-item>
          <el-form-item label="总计划">
            <el-input-number v-model="schoolForm.total_quota" :min="0" />
          </el-form-item>
          <el-form-item label="自主招生">
            <el-switch v-model="schoolForm.zz_flag" :active-value="1" :inactive-value="0"
              :disabled="schoolForm.recv_batch === 4" />
            <span v-if="schoolForm.recv_batch === 4" class="muted" style="margin-left: 8px">第四批高中不得自招</span>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="schoolDialog = false">取消</el-button>
        <el-button type="primary" @click="saveSchool">保存并校验</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="planDialog" :title="planEditing ? `修订计划 ${planEditing}` : '新增招生计划'" width="480px">
      <el-form label-width="90px">
        <el-form-item label="高中">
          <el-input v-model="planForm.school_id" :disabled="!!planEditing" />
        </el-form-item>
        <el-form-item label="批次 / 类别">
          <el-select v-model="planForm.batch" :disabled="!!planEditing" style="width: 100px">
            <el-option :value="1" label="第1批" /><el-option :value="2" label="第2批" />
            <el-option :value="3" label="第3批" /><el-option :value="4" label="第4批" />
          </el-select>
          <el-select v-model="planForm.category" :disabled="!!planEditing" style="width: 100px; margin-left: 8px">
            <el-option value="ZZ" label="ZZ 自招" /><el-option value="MB" label="MB 名额" /><el-option value="TK" label="TK 统招" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="planForm.category === 'MB'" label="初中">
          <el-input v-model="planForm.junior_id" placeholder="初中编号，如 C1" />
        </el-form-item>
        <el-form-item label="计划名额"><el-input-number v-model="planForm.init_quota" :min="0" /></el-form-item>
        <el-form-item label="控制线"><el-input-number v-model="planForm.ctrl_line" :min="1" /></el-form-item>
        <el-form-item label="状态">
          <el-select v-model="planForm.status" style="width: 120px">
            <el-option :value="1" label="启用" /><el-option :value="0" label="停用" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="planDialog = false">取消</el-button>
        <el-button type="primary" @click="savePlan">保存并校验</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="studentDialog" :title="studentEditing ? `编辑考生 ${studentEditing}` : '新增考生'" width="480px">
      <el-form label-width="90px">
        <el-form-item label="编号"><el-input v-model="studentForm.student_id" :disabled="!!studentEditing" /></el-form-item>
        <el-form-item label="姓名"><el-input v-model="studentForm.name" /></el-form-item>
        <el-form-item label="初中编号"><el-input v-model="studentForm.junior_id" placeholder="必须是已有初中，如 C1" /></el-form-item>
        <el-form-item label="总分"><el-input-number v-model="studentForm.total_score" :min="0" :max="810" /></el-form-item>
        <el-form-item label="同分序号"><el-input-number v-model="studentForm.tie_no" :min="1" /></el-form-item>
        <el-form-item label="状态">
          <el-select v-model="studentForm.status" style="width: 120px">
            <el-option :value="1" label="启用" /><el-option :value="0" label="停用" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="studentDialog = false">取消</el-button>
        <el-button type="primary" @click="saveStudent">保存并校验</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="qualDialog" :title="qualEditing ? '编辑自招资格' : '新增自招资格'" width="480px">
      <el-form label-width="90px">
        <el-form-item label="考生编号"><el-input v-model="qualForm.student_id" :disabled="!!qualEditing" /></el-form-item>
        <el-form-item label="高中编号"><el-input v-model="qualForm.school_id" :disabled="!!qualEditing" /></el-form-item>
        <el-form-item label="校内排名"><el-input-number v-model="qualForm.rank_no" :min="1" /></el-form-item>
        <el-form-item label="考核成绩"><el-input-number v-model="qualForm.score_snapshot" :min="0" /></el-form-item>
        <el-form-item label="状态">
          <el-select v-model="qualForm.qual_status" style="width: 120px">
            <el-option :value="1" label="有效" /><el-option :value="0" label="无效" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="qualDialog = false">取消</el-button>
        <el-button type="primary" @click="saveQual">保存并校验</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="volDialog" :title="volEditing ? '编辑志愿' : '新增志愿'" width="460px">
      <el-form label-width="90px">
        <el-form-item label="考生编号"><el-input v-model="volForm.student_id" :disabled="!!volEditing" /></el-form-item>
        <el-form-item label="批次">
          <el-select v-model="volForm.batch" :disabled="!!volEditing" style="width: 120px">
            <el-option :value="1" label="第1批" /><el-option :value="2" label="第2批" />
            <el-option :value="3" label="第3批" /><el-option :value="4" label="第4批" />
          </el-select>
        </el-form-item>
        <el-form-item label="志愿序号">
          <el-input-number v-model="volForm.vol_no" :min="1" :max="6" :disabled="!!volEditing" />
          <span class="muted" style="margin-left: 8px">一批上限1，其余批次上限见提示且必须连续</span>
        </el-form-item>
        <el-form-item label="高中编号"><el-input v-model="volForm.school_id" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="volDialog = false">取消</el-button>
        <el-button type="primary" @click="saveVol">保存并校验</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="importDialog" title="导入向导（CSV）" width="720px">
      <div class="toolbar">
        <el-select v-model="importKind" style="width: 160px">
          <el-option value="school" label="学校" />
          <el-option value="student" label="考生" />
          <el-option value="plan" label="计划" />
          <el-option value="volunteer" label="志愿" />
          <el-option value="zz" label="自招资格" />
        </el-select>
        <input type="file" accept=".csv,text/csv" @change="pickFile" />
        <el-button type="primary" :loading="importing" @click="doImport">上传并校验</el-button>
      </div>
      <el-alert type="info" :closable="false" show-icon
        title="重复导入策略为拒绝（reject）；阻塞级错误整份回滚并返回行号、字段、当前值；警告级照常导入并记录在报告中。" />
      <div v-if="importReport" style="margin-top: 12px">
        <p>
          总行数 {{ importReport.total }} · 导入 {{ importReport.imported }} ·
          阻塞 {{ importReport.blocking_count }} · 警告 {{ importReport.warning_count }} ·
          重复策略 {{ importReport.duplicate_policy ?? 'reject' }} · job {{ importReport.job_id }}
        </p>
        <el-table :data="(importReport.blocking as unknown[]) || []" size="small" max-height="220">
          <el-table-column prop="row" label="行号" width="80" />
          <el-table-column prop="field" label="字段" width="160" />
          <el-table-column prop="value" label="当前值" width="140" />
          <el-table-column prop="message" label="说明" min-width="220" />
        </el-table>
      </div>
    </el-dialog>

    <el-dialog v-model="previewDialog" title="计划切分预览与修订（不落库，确认后才生成）" width="680px">
      <div class="toolbar">
        <el-input v-model="previewForm.school_id" style="width: 120px" placeholder="高中编号" />
        <el-switch v-model="previewForm.zz_flag" :active-value="1" :inactive-value="0" active-text="有自招" />
        <el-checkbox v-model="previewForm.replace">覆盖已有计划（被历史引用时会拒绝）</el-checkbox>
        <el-button @click="doPreview">预览</el-button>
      </div>
      <p class="muted">生成计划严格使用学校档案的 total_quota 与 zz_flag；预览后可在下表修订二批各初中子计划名额（合计必须等于二批应切分名额）。</p>
      <template v-if="previewData">
        <el-table :data="[
          { k: '一批 ZZ', v: previewData.split.zz },
          { k: '二批 MB', v: previewData.split.mb },
          { k: '三批 TK', v: previewData.split.tk },
          { k: '合计', v: previewData.split.total }
        ]" size="small">
          <el-table-column prop="k" label="批次" />
          <el-table-column prop="v" label="名额" />
        </el-table>
        <el-table :data="previewSubplans" size="small" max-height="220" style="margin-top: 10px">
          <el-table-column prop="junior_id" label="初中" />
          <el-table-column label="名额（可修订）">
            <template #default="{ row }">
              <el-input-number v-model="row.quota" :min="1" size="small" />
            </template>
          </el-table-column>
        </el-table>
        <p style="margin-top: 8px">
          <el-tag :type="previewData.checks.sum_eq_total ? 'success' : 'danger'">切分合计 = 总计划</el-tag>
          <el-tag :type="revisedSubplanSum() === Number(previewData.split.mb) ? 'success' : 'danger'" style="margin-left: 8px">
            修订后子计划合计 {{ revisedSubplanSum() }} / 二批 {{ previewData.split.mb }}
          </el-tag>
        </p>
      </template>
      <template #footer>
        <el-button @click="previewDialog = false">关闭</el-button>
        <el-button type="primary" @click="doGenerate">按预览修订生成计划</el-button>
      </template>
    </el-dialog>
  </div>
</template>