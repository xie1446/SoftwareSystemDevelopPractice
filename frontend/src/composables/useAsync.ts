import { ref, type Ref } from 'vue'
import type { ApiError } from '../api/http'

export function useAsync<T>(fn: () => Promise<T>) {
  const data = ref(null) as Ref<T | null>
  const loading = ref(false)
  const error = ref<ApiError | null>(null)

  async function run(): Promise<T | null> {
    loading.value = true
    error.value = null
    try {
      data.value = await fn()
      return data.value
    } catch (e) {
      error.value = e as ApiError
      return null
    } finally {
      loading.value = false
    }
  }

  return { data, loading, error, run }
}