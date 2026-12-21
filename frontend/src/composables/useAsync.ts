import { ref, type Ref } from 'vue'
import type { ApiError } from '../api/http'

export function useAsync<T>(fn: (isCurrent: () => boolean) => Promise<T>) {
  const data = ref(null) as Ref<T | null>
  const loading = ref(false)
  const error = ref<ApiError | null>(null)

  // 每个请求实例独立计数，旧请求不能覆盖新数据、错误或加载状态。
  let sequence = 0

  function reset() {
    sequence++
    data.value = null
    error.value = null
    loading.value = false
  }

  async function run(): Promise<T | null> {
    const id = ++sequence
    const isCurrent = () => id === sequence
    loading.value = true
    error.value = null
    try {
      const value = await fn(isCurrent)
      if (!isCurrent()) return null
      data.value = value
      return data.value
    } catch (e) {
      if (isCurrent()) error.value = e as ApiError
      return null
    } finally {
      if (isCurrent()) loading.value = false
    }
  }

  return { data, loading, error, run, reset }
}