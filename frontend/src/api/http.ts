export class ApiError extends Error {
  code: string
  detail: unknown
  status: number

  constructor(status: number, code: string, message: string, detail: unknown = null) {
    super(message)
    this.status = status
    this.code = code
    this.detail = detail
  }
}

type Query = Record<string, string | number | boolean | null | undefined>

export function qs(params: Query = {}): string {
  const p = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') p.append(k, String(v))
  })
  const s = p.toString()
  return s ? `?${s}` : ''
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  // 写入前后都清除缓存，避免写入期间发出的旧查询被继续复用。
  const changesData = init?.method && init.method !== 'GET' && path !== '/precheck'
  if (changesData) reports.clear()
  const res = await fetch(`/api${path}`, init).finally(() => {
    if (changesData) {
      reports.clear()
      reportChannel?.postMessage('invalidate')
    }
  })
  const ct = res.headers.get('content-type') || ''
  if (!res.ok) {
    let code = `HTTP-${res.status}`
    let message = res.statusText || '请求失败'
    let detail: unknown = null
    if (ct.includes('application/json')) {
      const body = await res.json()
      code = body.code || code
      message = body.message || message
      detail = body.detail ?? null
    }
    throw new ApiError(res.status, code, message, detail)
  }
  if (ct.includes('application/json')) return (await res.json()) as T
  return (await res.text()) as T
}

// 仅复用只读报表，完整 URL 区分投档、分页和统计参数。限制条数避免长期占用内存。
const reports = new Map<string, { expires: number; value: Promise<unknown> }>()
let reportChannel: BroadcastChannel | undefined
if (typeof BroadcastChannel !== 'undefined' && typeof window !== 'undefined') {
  const channel = new BroadcastChannel('zk-reports')
  channel.onmessage = () => reports.clear()
  reportChannel = channel
}

export function get<T>(path: string, params?: Query): Promise<T> {
  const url = path + qs(params)
  if (!/^\/stats\/(overview|levels|score-distribution|inversion)$/.test(path)
      && !/^\/runs\/\d+\/result$/.test(path)) return request<T>(url)

  const cached = reports.get(url)
  if (cached && cached.expires > Date.now()) return cached.value as Promise<T>

  // 共享正在进行的请求。失败后允许立即重试，不影响同名新请求。
  const value = request<T>(url)
  reports.delete(url)
  if (reports.size >= 10) reports.delete(reports.keys().next().value!)
  const entry = { expires: Infinity, value }
  reports.set(url, entry)
  value.then(() => { entry.expires = Date.now() + 120_000 }, () => {
    if (reports.get(url) === entry) reports.delete(url)
  })
  return value
}

export const post = <T>(path: string, body?: unknown) =>
  request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  })

export const put = <T>(path: string, body?: unknown) =>
  request<T>(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body ?? {})
  })

export const del = <T>(path: string) => request<T>(path, { method: 'DELETE' })

export const upload = <T>(path: string, file: File) => {
  const fd = new FormData()
  fd.append('file', file)
  return request<T>(path, { method: 'POST', body: fd })
}

export const exportUrl = (kind: string, runId: number, format: 'csv' | 'xlsx' = 'csv') =>
  `/api/exports/${kind}?run_id=${runId}&format=${format}`