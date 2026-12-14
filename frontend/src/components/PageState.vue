<script setup lang="ts">
import type { ApiError } from '../api/http'

defineProps<{
  loading: boolean
  error: ApiError | null
  empty?: boolean
  emptyText?: string
}>()
</script>

<template>
  <div v-if="loading" class="state-block">
    <el-skeleton :rows="6" animated />
  </div>
  <el-alert v-else-if="error" type="error" :closable="false" show-icon class="state-block">
    <template #title>{{ error.code }} · {{ error.message }}</template>
    <pre v-if="error.detail" class="error-detail">{{ JSON.stringify(error.detail, null, 2) }}</pre>
  </el-alert>
  <el-empty v-else-if="empty" :description="emptyText || '暂无数据'" />
  <slot v-else />
</template>