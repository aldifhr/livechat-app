/**
 * API gateway for the dashboard.
 *
 * The Next server owns browser authentication and forwards the whitelist below
 * to the Python backend: RPC paths go to `POST /rpc`, while connect paths hit
 * the backend's REST endpoints because they touch the long-lived TikTok socket.
 */

import { NextRequest } from 'next/server'
import { BackendError, backendFetch, rpc } from '@/lib/server/backend'

const CONNECT_PATHS = [
  /^\/api\/room-connect-by-username$/,
  /^\/api\/room-connect\/[0-9a-f-]{36}$/,
  /^\/api\/connect$/,
  /^\/api\/disconnect$/,
]

type RpcRoute = {
  module: string
  functionName: string
  args?: (body: any, segments: string[], search: URLSearchParams) => Record<string, unknown>
  map?: (value: any, body: any) => any
}

const roomStatus = (r: any) => ({
  type: 'status',
  connected: !!r?.connected,
  connecting: !!r?.connecting,
  waiting: !!r?.waiting,
  liveEnded: !!r?.liveEnded,
  message: r?.statusMessage || (r?.connected ? 'Connected' : 'Offline'),
  viewers: r?.viewers ?? 0,
})

const RPC_ROUTES: Record<string, RpcRoute> = {
  'GET /api/rooms': { module: 'rooms', functionName: 'list', map: (v) => ({ rooms: v }) },
  'GET /api/rooms/public': { module: 'rooms', functionName: 'publicList', map: (v) => ({ rooms: v }) },
  'GET /api/rooms/{id}': { module: 'rooms', functionName: 'get', args: (_b, s) => ({ roomId: s[1] }) },
  'GET /api/rooms/{id}/status': { module: 'rooms', functionName: 'getByExternal', args: (_b, s) => ({ externalId: s[1] }), map: roomStatus },
  'GET /api/rooms/{id}/session': { module: 'rooms', functionName: 'getSession', args: (_b, s) => ({ roomId: s[1] }) },
  'POST /api/rooms': { module: 'rooms', functionName: 'create', args: (body) => ({ name: body?.name || 'Untitled', username: body?.username, config: body?.config, provider: body?.provider }) },
  'PATCH /api/rooms/{id}': { module: 'rooms', functionName: 'update', args: (body, s) => ({ roomId: s[1], name: body?.name, username: body?.username, provider: body?.provider }) },
  'DELETE /api/rooms/{id}': { module: 'rooms', functionName: 'deleteRoom', args: (_b, s) => ({ roomId: s[1] }) },
  'POST /api/rooms/{id}/config': { module: 'rooms', functionName: 'updateConfig', args: (body, s) => ({ roomId: s[1], config: body?.config ?? {} }) },
  'GET /api/health': { module: 'events', functionName: 'health', args: (_b, _s, search) => ({ withRooms: search.get('rooms') === '1' }) },
  'GET /api/metrics': { module: 'events', functionName: 'metricsSummary' },
  'GET /api/analytics': { module: 'rooms', functionName: 'analytics', args: (_b, _s, search) => ({ provider: search.get('provider') || undefined }) },
  'GET /api/logs': { module: 'events', functionName: 'listLogs', args: (_b, _s, search) => ({ limit: Number(search.get('limit') || 200), level: search.get('level') || undefined, q: search.get('q') || undefined }) },
  'POST /api/rooms/{id}/trigger': { module: 'events', functionName: 'trigger', args: (body, s) => ({ roomId: s[1], kind: body?.kind || 'alert', user: body?.user, userId: body?.user_id || body?.userId, text: body?.text, title: body?.title, icon: body?.icon, count: body?.count, diamonds: body?.diamonds, months: body?.months }) },
  'POST /api/hooks/{id}': { module: 'events', functionName: 'trigger', args: (body, s) => ({ roomId: s[1], kind: body?.kind || 'alert', user: body?.user, userId: body?.user_id || body?.userId, text: body?.text || (body?.amount != null ? String(body.amount) : undefined), title: body?.title, icon: body?.icon, amount: body?.amount }) },
}

function matchKey(method: string, normalizedPath: string, hasRoomId: boolean): string | null {
  if (method === 'GET' && normalizedPath === '/api/rooms') return 'GET /api/rooms'
  if (method === 'GET' && normalizedPath === '/api/rooms/public') return 'GET /api/rooms/public'
  if (method === 'GET' && hasRoomId && normalizedPath.endsWith('/session')) return 'GET /api/rooms/{id}/session'
  if (method === 'GET' && hasRoomId && normalizedPath.endsWith('/status')) return 'GET /api/rooms/{id}/status'
  if (method === 'GET' && hasRoomId) return 'GET /api/rooms/{id}'
  if (method === 'POST' && normalizedPath === '/api/rooms') return 'POST /api/rooms'
  if (method === 'PATCH' && hasRoomId) return 'PATCH /api/rooms/{id}'
  if (method === 'DELETE' && hasRoomId) return 'DELETE /api/rooms/{id}'
  if (method === 'POST' && hasRoomId && normalizedPath.endsWith('/config')) return 'POST /api/rooms/{id}/config'
  if (method === 'POST' && hasRoomId && normalizedPath.endsWith('/trigger')) return 'POST /api/rooms/{id}/trigger'
  if (method === 'POST' && normalizedPath.match(/^\/api\/hooks\/[^/]+$/)) return 'POST /api/hooks/{id}'
  if (method === 'GET' && normalizedPath === '/api/health') return 'GET /api/health'
  if (method === 'GET' && normalizedPath === '/api/metrics') return 'GET /api/metrics'
  if (method === 'GET' && normalizedPath === '/api/analytics') return 'GET /api/analytics'
  if (method === 'GET' && normalizedPath === '/api/logs') return 'GET /api/logs'
  return null
}

function parseBody(text: string | undefined): any {
  if (!text) return {}
  try {
    return JSON.parse(text)
  } catch {
    return {}
  }
}

async function proxy(request: NextRequest): Promise<Response> {
  const segments = request.nextUrl.pathname.split('/').filter(Boolean).slice(2)
  const path = `/api/${segments.join('/')}`
  const normalizedPath = path.replace(/\/[0-9a-f-]{36}(?=\/|$)/, '/{id}')
  const bodyText = ['POST', 'PATCH', 'DELETE'].includes(request.method)
    ? await request.text()
    : undefined
  const body = parseBody(bodyText)
  const hasRoomId = Boolean(path.match(/^\/api\/rooms\/[^/]+/))
  const key = matchKey(request.method, normalizedPath, hasRoomId)

  if (CONNECT_PATHS.some((p) => p.test(path))) {
    try {
      const result = await backendFetch(`${path}${request.nextUrl.search}`, {
        method: request.method,
        body: bodyText === '' ? undefined : bodyText,
        forwardToken: true,
      })
      return Response.json(result ?? null)
    } catch (cause) {
      if (cause instanceof BackendError) {
        return Response.json({ detail: cause.message }, { status: cause.status })
      }
      return Response.json({ detail: 'The backend could not be reached.' }, { status: 502 })
    }
  }

  if (!key || !RPC_ROUTES[key]) {
    return Response.json({ detail: 'Not proxied' }, { status: 404 })
  }

  const call = RPC_ROUTES[key]
  try {
    const fnPath = `${call.module}:${call.functionName}`
    const args = call.args ? call.args(body, segments, request.nextUrl.searchParams) : {}
    const value = await rpc(fnPath, args)
    if ((value as any)?.notFound) return Response.json({ detail: 'Room not found' }, { status: 404 })

    if (key === 'POST /api/rooms' || key === 'PATCH /api/rooms/{id}') {
      const roomId = (value as any)?.id || segments.at(-1)
      const room = await rpc('rooms:get', { roomId })
      return Response.json({ room })
    }
    if (key === 'POST /api/rooms/{id}/config' || key === 'DELETE /api/rooms/{id}') {
      return Response.json({ status: 'ok' })
    }
    return Response.json(call.map ? call.map(value, body) : value ?? null)
  } catch (cause) {
    if (cause instanceof BackendError) {
      return Response.json({ detail: cause.message }, { status: cause.status })
    }
    return Response.json(
      { detail: cause instanceof Error ? cause.message : 'Backend request failed' },
      { status: 500 },
    )
  }
}

export const GET = proxy
export const POST = proxy
export const PATCH = proxy
export const DELETE = proxy
