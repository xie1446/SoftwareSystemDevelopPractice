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

function change(p: number) {
  page.value = p
  void list.run()
}

onMounted(list.run)
</script>

<template>
  <div class="section">
    <h3 class="section-title">运行记录</h3>
    <PageState :loading="list.loading.value" :error="list.error.value" :empty="!list.data.value?.items.length">
      <el-table :data="list.data.value?.items ?? []" size="small">
        <el-table-column prop="run_id" label="ID" width="70" />
        <el-table-column prop="run_code" label="运行号" min-width="160" />
        <el-table-column label="版本" width="100">
          <template #default="{ row }">{{ row.year }}-V{{ row.ver }}</template>
        </el-table-column>
        <el-table-column prop="scope_batch" label="范围" width="70" />
        <el-table-column prop="mode" label="模式" width="70" />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)">{{ row.status_text }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="admitted" label="录取" width="70" />
        <el-table-column prop="transfer_cnt" label="结转笔数" width="90" />
        <el-table-column prop="started_at" label="开始" min-width="160" />
        <el-table-column prop="finished_at" label="结束" min-width="160" />
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="$router.push(`/runs/${row.run_id}`)">结果</el-button>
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