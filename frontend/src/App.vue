<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useMetaStore } from './stores/meta'

const route = useRoute()
const meta = useMetaStore()
onMounted(() => {
  void meta.load()
})
const active = computed(() => {
  if (route.path.startsWith('/runs') || route.path.startsWith('/plans') || route.path.startsWith('/students')) return '/runs'
  if (route.path === '/results' || route.path.startsWith('/schools') || route.path.startsWith('/juniors')) return '/results'
  return route.path
})

const menus = [
  { path: '/console', label: '投档控制台' },
  { path: '/runs', label: '运行记录' },
  { path: '/results', label: '结果查询' },
  { path: '/data', label: '数据管理' },
  { path: '/stats', label: '统计' },
  { path: '/experiment', label: '滑档对照' },
  { path: '/system', label: '系统' }
]
</script>

<template>
  <el-container class="layout">
    <el-aside width="208px" class="aside">
      <div class="brand">
        <div class="brand-title">广州中考</div>
        <div class="brand-sub">公办高中录取模拟</div>
      </div>
      <el-menu :default-active="active" router class="menu">
        <el-menu-item v-for="m in menus" :key="m.path" :index="m.path">{{ m.label }}</el-menu-item>
      </el-menu>
      <div class="version-tip">
        <template v-if="meta.current">数据版本 {{ meta.current.year }}-V{{ meta.current.ver }}</template>
        <template v-else>数据版本加载中</template>
      </div>
    </el-aside>
    <el-container>
      <el-header class="header">
        <span class="header-title">{{ route.meta.title || '投档控制台' }}</span>
        <span class="header-right">阶段三 · 实现与集成</span>
      </el-header>
      <el-main class="main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>