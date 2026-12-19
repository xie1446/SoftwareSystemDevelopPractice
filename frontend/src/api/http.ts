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
  const res = await fetch(`/api${path}`, init)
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

export const get = <T>(path: string, params?: Query) => request<T>(`${path}${qs(params)}`)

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