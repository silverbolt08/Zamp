// Thin fetch wrapper. Paths are the full api path, e.g. api.get('/api/health'); in dev the
// Vite server proxies /api to the backend (see vite.config.ts).

export class ApiError extends Error {
  readonly status: number
  /** Parsed JSON error body when there is one (FastAPI sends {detail}), else the raw text. */
  readonly body: unknown

  constructor(status: number, body: unknown) {
    const detail =
      body && typeof body === 'object' && 'detail' in body && typeof body.detail === 'string'
        ? `: ${body.detail}`
        : ''
    super(`Request failed with status ${status}${detail}`)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }
}

function parseErrorBody(text: string): unknown {
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (!headers.has('Accept')) headers.set('Accept', 'application/json')

  const res = await fetch(path, { ...init, headers })
  const text = await res.text()
  if (!res.ok) throw new ApiError(res.status, parseErrorBody(text))
  return (text ? JSON.parse(text) : undefined) as T
}

export const api = {
  get<T>(path: string, signal?: AbortSignal): Promise<T> {
    return request<T>(path, { signal })
  },

  postJson<T>(path: string, body: unknown): Promise<T> {
    return request<T>(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  },

  /** Multipart upload. The browser sets the multipart Content-Type with its boundary. */
  postForm<T>(path: string, form: FormData): Promise<T> {
    return request<T>(path, { method: 'POST', body: form })
  },
}
