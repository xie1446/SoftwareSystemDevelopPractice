<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { get } from '../api/http'
import { useAsync } from '../composables/useAsync'
import PageState from '../components/PageState.vue'
import type { Page, RunRow } from '../types'

const page = ref(1)
const size = ref(20)
const list = useAsync(() => get<Page<RunRow>>('/runs', { page: page.value, size: size.value }))

function statusType(s: number) {
  return s === 2 ? 'success' : s === 1 ? 'warning' : s === 3 ? 'danger' : 'info'
}

function scopeLabel(row: RunRow) {
  if (row.scope_text) return row.scope_text
  return row.scope_batch === 0 ? '完整投档（1—4批）' : `第${row.scope_batch}批`
}

function batchProgress(row: RunRow) {
  const arr = row.completed_batches
  if (!arr || !arr.length) return '-'
  return arr.map((b) => `B${b}`).join('→')
}

function change(p: number) {
  page.value = p
  void list.run()
}

onMounted(list.run)
</script>

<template>
  <div class="section">
    <div class="row-between" style="margin-bottom: 10px">
      <h3 class="section-title" style="margin: 0">运行记录（支持历史快照独立回看）</h3>
      <el-button size="small" @click="list.run()">刷新</el-button>
    </div>
    <PageState :loading="list.loading.value" :error="list.error.value" :empty="!list.data.value?.items.length">
      <el-table :data="list.data.value?.items ?? []" size="small">
        <el-table-column prop="run_id" label="ID" width="65" />
        <el-table-column prop="run_code" label="运行号" min-width="150" />
        <el-table-column label="版本" width="90">
          <template #default="{ row }">{{ row.year }}-V{{ row.ver }}</template>
        </el-table-column>
        <el-table-column label="执行范围" min-width="150">
          <template #default="{ row }">
            <span>{{ scopeLabel(row) }}</span>
            <el-tag v-if="row.continue_from" size="small" type="info" style="margin-left: 6px">
              接 R{{ row.continue_from }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="覆盖批次" width="110">
          <template #default="{ row }">
            <span class="mono">{{ batchProgress(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)">{{ row.status_text }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="admitted" label="录取" width="65" />
        <el-table-column prop="transfer_cnt" label="结转笔数" width="80" />
        <el-table-column label="回看状态" width="95">
          <template #default="{ row }">
            <el-tag v-if="row.is_active && row.status === 2" size="small" type="success">当前最新</el-tag>
            <el-tag v-else-if="row.has_snapshot" size="small" type="primary">快照可查</el-tag>
            <el-tag v-else size="small" type="info">无快照</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="started_at" label="开始" min-width="155" />
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" :disabled="!row.viewable" @click="$router.push(`/runs/${row.run_id}`)">
              结果
            </el-button>
            <el-button link type="primary" :disabled="!row.viewable" @click="$router.push(`/stats?run_id=${row.run_id}`)">
              统计
            </el-button>
            <el-button link @click="$router.push('/console')">控制台</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        style="margin-top: 12px"
        layout="total, prev, pager, next"
        :total="list.data.value?.total ?? 0"
        :page-size="size"
        :current-page="page"
        @current-change="change"
      />
    </PageState>
  </div>
</template>
