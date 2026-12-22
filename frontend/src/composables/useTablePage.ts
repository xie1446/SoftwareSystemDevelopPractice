import { computed, ref, watch } from 'vue'

// 只把当前页交给表格，切换数据集时回到首页。
export function useTablePage<T>(source: () => readonly T[] | null | undefined) {
  const page = ref(1)
  const all = computed(source)
  watch(all, () => { page.value = 1 }, { flush: 'sync' })
  const rows = computed(() => {
    const start = (page.value - 1) * 50
    return all.value?.slice(start, start + 50) ?? []
  })
  return { page, rows }
}
