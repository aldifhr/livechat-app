/**
 * Transport to the Python backend.
 *
 * The Next server reaches the backend on loopback for RPC calls and the
 * connect/disconnect routes. Browsers reach the same process on its public
 * origin for overlay WebSockets, which is why the two origins are separate
 * values: a page in somebody else's browser cannot use `127.0.0.1`.
 */

import 'server-only'

const DEFAULT_API_URL = 'http://127.0.0.1:8004'
const DEFAULT_PUBLIC_ORIGIN = 'https://kit-backend.aldifhr.my.id'

/** Backend origin used by the Next server. */
export const API_URL = (process.env.STREAMKIT_API_URL || DEFAULT_API_URL).replace(/\/+$/, '')

/** Backend origin baked into overlay pages for browser WebSockets. */
export const BACKEND_ORIGIN = (process.env.BACKEND_ORIGIN || DEFAULT_PUBLIC_ORIGIN).replace(
  /\/+$/,
  '',
)

/** A backend call that failed, carrying the HTTP status. */
export class BackendError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message)
    this.name = 'BackendError'
  }
}

async function describeFailure(response: Response): Promise<string> {
  const body = await response.text().catch(() => '')
  if (body) {
    try {
      const parsed: unknown = JSON.parse(body)
      if (parsed && typeof parsed === 'object' && 'detail' in parsed) {
        const detail = (parsed as { detail: unknown }).detail
        if (typeof detail === 'string' && detail) return detail
      }
    } catch {
      // Not JSON: fall through to the status text.
    }
  }
  return `The backend answered ${response.status}.`
}

/** One REST call to the backend, optionally attaching the shared token. */
export async function backendFetch<T>(
  path: string,
  init: RequestInit & { forwardToken?: boolean } = {},
): Promise<T> {
  const { forwardToken, ...request } = init

  const headers = new Headers(request.headers)
  if (request.body && !headers.has('content-type')) {
    headers.set('content-type', 'application/json')
  }
  if (forwardToken) {
    const token = (process.env.STREAMKIT_TOKEN || '').trim()
    if (token) headers.set('x-streamkit-token', token)
  }

  let response: Response
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...request,
      headers,
      cache: 'no-store',
      signal: AbortSignal.timeout(30_000),
    })
  } catch (cause) {
    throw new BackendError(
      502,
      `The backend could not be reached: ${cause instanceof Error ? cause.message : cause}`,
    )
  }

  if (!response.ok) {
    throw new BackendError(response.status, await describeFailure(response))
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

/**
 * RPC call to `POST /rpc`.
 *
 * Function paths include their module prefix, e.g. `rooms:get`. The backend
 * owns the whole dispatch table, so this helper has no per-function code.
 */
export async function rpc<T>(path: string, args: Record<string, unknown> = {}): Promise<T> {
  const token = (process.env.STREAMKIT_TOKEN || '').trim()
  const headers: Record<string, string> = { 'content-type': 'application/json' }
  if (token) headers['x-streamkit-token'] = token

  let response: Response
  try {
    response = await fetch(`${API_URL}/rpc`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ path, args: { ...args, ...(token ? { token } : {}) } }),
      cache: 'no-store',
      signal: AbortSignal.timeout(30_000),
    })
  } catch (cause) {
    throw new BackendError(
      502,
      `The backend could not be reached: ${cause instanceof Error ? cause.message : cause}`,
    )
  }

  const text = await response.text()
  let value: unknown = null
  if (text) {
    try {
      value = JSON.parse(text)
    } catch {
      value = null
    }
  }
  if (!response.ok) {
    const detail =
      (value as { detail?: string } | null)?.detail || `The backend answered ${response.status}.`
    throw new BackendError(response.status, detail)
  }
  return value as T
}
