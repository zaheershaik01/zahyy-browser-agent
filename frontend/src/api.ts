import type { DocSummary, Health } from './types'

const KEY_STORAGE = 'scout.accessKey'
const UNREACHABLE = 'Couldn’t reach the Zahyy server. Make sure the backend is running, then try again.'

export function getAccessKey(): string {
  try {
    return localStorage.getItem(KEY_STORAGE) ?? ''
  } catch {
    return ''
  }
}

export function setAccessKey(key: string) {
  try {
    localStorage.setItem(KEY_STORAGE, key)
  } catch {
    /* storage unavailable: key lasts for this page only */
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const key = getAccessKey()
  if (key) headers.set('X-Access-Key', key)
  let response: Response
  try {
    response = await fetch(path, { ...init, headers })
  } catch {
    throw new Error(UNREACHABLE)
  }
  if (!response.ok) {
    // The dev server answers a bare 5xx (no JSON) when the backend is down or restarting.
    let message = response.status >= 500 ? UNREACHABLE : `${response.status} ${response.statusText}`
    try {
      const body = await response.json()
      if (body.detail) message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* not JSON */
    }
    throw new Error(message)
  }
  return response.json() as Promise<T>
}

export const api = {
  health: async () => {
    const health = await request<Health>('/api/health')
    // Another local app on the same port can answer /api/health too; make sure it is Zahyy.
    if (health?.app !== 'zahyy') throw new Error('The server that answered is not the Zahyy backend.')
    return health
  },
  checkKey: () => request<{ ok: boolean }>('/api/auth/check', { method: 'POST' }),
  uploadDocument: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<DocSummary>('/api/documents', { method: 'POST', body: form })
  },
}

/** The access key is sent as the first message (see useAgent), never in the URL, so it stays out of server logs. */
export function agentSocketUrl(): string {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${location.host}/ws/agent`
}
