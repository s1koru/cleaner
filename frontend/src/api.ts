export type Profile = {
  id: string
  slot: 1 | 2
  display_name: string
  home_name: string
  partner_name: string | null
  csrf_token: string
}

export type Zone = { id: string, code: string, name: string }

export const isIosApp = location.protocol === 'capacitor:'
const configuredOrigin = import.meta.env.VITE_CLEANER_API_ORIGIN
export const serverOrigin = isIosApp ? configuredOrigin : location.origin
const tokenKey = 'cleaner.ios.session'

export function apiRequest(path: string, options: RequestInit = {}) {
  const headers = new Headers(options.headers)
  if (isIosApp) {
    if (!serverOrigin || new URL(serverOrigin).protocol !== 'https:') {
      return Promise.reject(new Error('Cleaner API HTTPS origin is missing'))
    }
    const token = sessionStorage.getItem(tokenKey)
    if (token) headers.set('Authorization', 'Bearer ' + token)
  }
  return fetch((isIosApp ? serverOrigin : '') + '/api/v1' + path, {
    ...options, headers, credentials: isIosApp ? 'omit' : 'same-origin',
    ...(isIosApp ? { redirect: 'error' as const } : {}),
  })
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string) {
    super(message)
  }
}

export async function api<T>(path: string, options: { method?: string, body?: unknown, csrf?: string, idempotencyKey?: string } = {}) {
  const headers = new Headers()
  if (options.body !== undefined) headers.set('Content-Type', 'application/json')
  if (options.csrf) headers.set('X-CSRF-Token', options.csrf)
  if (options.idempotencyKey) headers.set('Idempotency-Key', options.idempotencyKey)
  const response = await apiRequest(path, {
    method: options.method || 'GET', headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  if (!response.ok) {
    if (isIosApp && response.status === 401) sessionStorage.removeItem(tokenKey)
    const data = await response.json().catch(() => ({}))
    throw new ApiError(response.status, data.message || 'Запрос не удалось выполнить.', data.code)
  }
  if (response.status === 204) {
    if (isIosApp && path === '/logout') sessionStorage.removeItem(tokenKey)
    return undefined as T
  }
  const data = await response.json()
  if (isIosApp && (path === '/login' || path === '/join')) {
    sessionStorage.setItem(tokenKey, data.access_token)
    delete data.access_token
  }
  return data as T
}

