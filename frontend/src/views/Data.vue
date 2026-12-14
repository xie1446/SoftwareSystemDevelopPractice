<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { del, get, post, upload } from '../api/http'
import { useAsync } from '../composables/useAsync'
import { useMetaStore } from '../stores/meta'
import PageState from '../components/PageState.vue'
import type { Page, PlanRow, SchoolRow, StudentRow } from '../types'

const meta = useMetaStore()
const tab = ref('schools')

const schoolPage = ref(1)
const schoolKeyword = ref('')
const schools = useAsync(() =>
  get<Page<SchoolRow>>('/schools', { page: schoolPage.value, size: 20, keyword: schoolKeyword.value })
)

const plans = useAsync(async () => {
  await meta.load()
  const d = await get<{ items: PlanRow[] }>('/plans', { year: meta.year, ver: meta.ver })
  return d.items
})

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

const quals = useAsync(async () => {
  await meta.load()
  const d = await get<{ items: Array<Record<string, unknown>> }>('/qualifications', {
    year: meta.year,
    ver: meta.ver
  })
  return d.items
})

const volunteerStudent = ref('K01')
const volunteers = useAsync(async () => {
  const d = await get<{ items: Array<Record<string, unknown>> }>('/volunteers', {
    student_id: volunteerStudent.value
  })
  return d.items
})

const schoolDialog = ref(false)
const schoolForm = reactive({
  school_id: '',
  school_name: '',
  school_type: 'H',
  district: '',
  recv_batch: 3,
  zz_flag: 0,
  total_quota: 10
})

async function saveSchool() {
  try {
    await post('/schools', {
      ...schoolForm,
      recv_batch: schoolForm.school_type === 'H' ? schoolForm.recv_batch : null,
      total_quota: schoolForm.school_type === 'H' ? schoolForm.total_quota : null
    })
    ElMessage.success('学校已新增')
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
    ElMessage.success(`导入完成：${rep.imported} 行，警告 ${rep.warning_count} 条`)
    await Promise.all([schools.run(), plans.run(), students.run(), quals.run()])
  } catch (e) {
    const err = e as { message: string; detail?: { report?: Record<string, unknown> } }
    if (err.detail?.report) importReport.value = err.detail.report
    ElMessage.error(err.message)
  } finally {
    importing.value = false
  }
}

// ---------------- 切分预览 ----------------
const previewDialog = ref(false)
const previewForm = reactive({ school_id: 'H4', total_quota: 6, zz_flag: 0 })
const previewData = ref<{
  split: Record<string, number>
  subplans: Array<{ junior_id: string; quota: number }>
  checks: Record<string, boolean>
} | null>(null)

async function doPreview() {
  try {
    previewData.value = await post('/plans/preview', { ...previewForm })
  } catch (e) {
    ElMessage.error((e as Error).message)
  }
}

async function doGenerate() {
  try {
    const r = await post<{ count: number }>('/plans/generate', {
      year: meta.year,
      ver: meta.ver,
      ...previewForm
    })
    ElMessage.success(`已生成 ${r.count} 条计划`)
    previewDialog.value = false
    await plans.run()
  } catch (e) {
    ElMessage.error((e as Error).message)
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

onMounted(async () => {
  await meta.load()
  await Promise.all([schools.run(), plans.run(), students.run(), quals.run(), volunteers.run()])
})
</script>

<template>
  <div>
    <div class="toolbar">
      <el-button type="primary" @click="importDialog = true">导入向导</el-button>
      <el-button @click="previewDialog = true">计划切分预览</el-button>
      <span class="muted">数据版本 {{ meta.year }}-V{{ meta.ver }}</span>
    </div>

    <el-tabs v-model="tab" type="border-card">
      <el-tab-pane label="学校" name="schools">
        <div class="toolbar">
          <el-input v-model="schoolKeyword" placeholder="按编号/名称搜索" style="width: 220px" clearable
            @keyup.enter="schools.run()" />
          <el-button @click="schools.run()">查询</el-button>
          <el-button type="primary" @click="schoolDialog = true">新增学校</el-button>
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
            <el-table-column label="操作" width="90">
              <template #default="{ row }">
                <el-button link type="danger" @click="softDelete(row.school_id)">软删</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination style="margin-top: 12px" layout="total, prev, pager, next"
            :total="schools.data.value?.total ?? 0" :page-size="20" :current-page="schoolPage"
            @current-change="paging" />
        </PageState>
      </el-tab-pane>

      <el-tab-pane label="计划" name="plans">
        <PageState :loading="plans.loading.value" :error="plans.error.value" :empty="!plans.data.value?.length">
          <el-table :data="plans.data.value ?? []" size="small" max-height="520">
            <el-table-column prop="plan_id" label="ID" width="70" />
            <el-table-column prop="school_id" label="学校" width="80" />
            <el-table-column prop="batch" label="批次" width="70" />
            <el-table-column prop="category" label="类别" width="70" />
            <el-table-column prop="junior_name" label="初中" min-width="120" />
            <el-table-column prop="init_quota" label="初始" width="80" />
            <el-table-column prop="transfer_in" label="转入" width="80" />
            <el-table-column prop="eff_quota" label="有效" width="80" />
            <el-table-column prop="admitted" label="录取" width="80" />
            <el-table-column prop="remain" label="余额" width="80" />
          </el-table>
        </PageState>
      </el-tab-pane>

      <el-tab-pane label="考生" name="students">
        <div class="toolbar">
          <el-input v-model="studentKeyword" placeholder="按编号/姓名搜索" style="width: 220px" clearable
            @keyup.enter="students.run()" />
          <el-button @click="students.run()">查询</el-button>
        </div>
        <PageState :loading="students.loading.value" :error="students.error.value"
          :empty="!students.data.value?.items.length">
          <el-table :data="students.data.value?.items ?? []" size="small">
            <el-table-column prop="student_id" label="编号" width="100" />
            <el-table-column prop="name" label="姓名" width="120" />
            <el-table-column prop="junior_name" label="初中" min-width="140" />
            <el-table-column prop="total_score" label="总分" width="90" />
            <el-table-column prop="tie_no" label="同分序号" width="100" />
            <el-table-column label="操作" width="140">
              <template #default="{ row }">
                <el-button link type="primary" @click="$router.push(`/students/${row.student_id}/track`)">
                  轨迹
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-pagination style="margin-top: 12px" layout="total, prev, pager, next"
            :total="students.data.value?.total ?? 0" :page-size="20" :current-page="studentPage"
            @current-change="pagingStudent" />
        </PageState>
      </el-tab-pane>

      <el-tab-pane label="自招资格" name="quals">
        <PageState :loading="quals.loading.value" :error="quals.error.value" :empty="!quals.data.value?.length">
          <el-table :data="quals.data.value ?? []" size="small">
            <el-table-column prop="school_id" label="高中" width="100" />
            <el-table-column prop="school_name" label="学校" min-width="140" />
            <el-table-column prop="rank_no" label="校内排名" width="100" />
            <el-table-column prop="student_id" label="考生" width="100" />
            <el-table-column prop="student_name" label="姓名" width="120" />
            <el-table-column prop="total_score" label="总分" width="90" />
            <el-table-column prop="qual_status" label="状态" width="80" />
          </el-table>
        </PageState>
      </el-tab-pane>

      <el-tab-pane label="志愿" name="volunteers">
        <div class="toolbar">
          <el-input v-model="volunteerStudent" style="width: 180px" placeholder="考生编号" />
          <el-button @click="volunteers.run()">查询</el-button>
        </div>
        <PageState :loading="volunteers.loading.value" :error="volunteers.error.value"
          :empty="!volunteers.data.value?.length">
          <el-table :data="volunteers.data.value ?? []" size="small">
            <el-table-column prop="batch" label="批次" width="80" />
            <el-table-column prop="vol_no" label="志愿序号" width="100" />
            <el-table-column prop="school_id" label="学校" width="100" />
            <el-table-column prop="school_name" label="名称" min-width="150" />
            <el-table-column prop="valid_flag" label="有效" width="80" />
            <el-table-column prop="invalid_reason" label="无效原因" min-width="160" />
          </el-table>
        </PageState>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="schoolDialog" title="新增学校" width="480px">
      <el-form label-width="90px">
        <el-form-item label="编号"><el-input v-model="schoolForm.school_id" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="schoolForm.school_name" /></el-form-item>
        <el-form-item label="类型">
          <el-radio-group v-model="schoolForm.school_type">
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
            <el-switch v-model="schoolForm.zz_flag" :active-value="1" :inactive-value="0" />
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="schoolDialog = false">取消</el-button>
        <el-button type="primary" @click="saveSchool">保存</el-button>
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
        title="阻塞级错误整份回滚并返回行号、字段、当前值；警告级照常导入并记录在报告中。" />
      <div v-if="importReport" style="margin-top: 12px">
        <p>
          总行数 {{ importReport.total }} · 导入 {{ importReport.imported }} ·
          阻塞 {{ importReport.blocking_count }} · 警告 {{ importReport.warning_count }} ·
          job {{ importReport.job_id }}
        </p>
        <el-table :data="(importReport.blocking as unknown[]) || []" size="small" max-height="220">
          <el-table-column prop="row" label="行号" width="80" />
          <el-table-column prop="field" label="字段" width="160" />
          <el-table-column prop="value" label="当前值" width="140" />
          <el-table-column prop="message" label="说明" min-width="220" />
        </el-table>
      </div>
    </el-dialog>

    <el-dialog v-model="previewDialog" title="计划切分预览（不落库）" width="640px">
      <div class="toolbar">
        <el-input v-model="previewForm.school_id" style="width: 120px" placeholder="高中编号" />
        <el-input-number v-model="previewForm.total_quota" :min="0" />
        <el-switch v-model="previewForm.zz_flag" :active-value="1" :inactive-value="0" active-text="有自招" />
        <el-button @click="doPreview">预览</el-button>
      </div>
      <template v-if="previewData">
        <el-table :data="[
          { k: '一批 ZZ', v: previewData.split.zz },
          { k: '二批 MB', v: previewData.split.mb },
          { k: '三/四批 TK', v: previewData.split.tk },
          { k: '合计', v: previewData.split.total }
        ]" size="small">
          <el-table-column prop="k" label="批次" />
          <el-table-column prop="v" label="名额" />
        </el-table>
        <p class="muted">二批按初中平均分配，余数给靠前的初中；向下取整。</p>
        <el-table :data="previewData.subplans" size="small" max-height="200">
          <el-table-column prop="junior_id" label="初中" />
          <el-table-column prop="quota" label="名额" />
        </el-table>
        <p>
          <el-tag :type="previewData.checks.sum_eq_total ? 'success' : 'danger'">三批合计 = 总计划</el-tag>
          <el-tag :type="previewData.checks.subplan_sum ? 'success' : 'danger'" style="margin-left: 8px">
            子计划合计 = 二批
          </el-tag>
        </p>
      </template>
      <template #footer>
        <el-button @click="previewDialog = false">关闭</el-button>
        <el-button type="primary" @click="doGenerate">按预览生成计划</el-button>
      </template>
    </el-dialog>
  </div>
</template>