/**
 * Signing in.
 *
 * One field: the password. The account is `dashboardUser` from the config, not
 * something the visitor types — this is a single deployment's console, so the
 * name is a fact of the deployment and asking for it would only be asking them
 * to guess it. The password is the one thing not known in advance.
 *
 * The password is the one the deployment set in `STREAMKIT_DASHBOARD_PASSWORD_HASH`,
 * and it is checked here in-process — the password never leaves this server, and it
 * is not compared anywhere a shell or nginx can see it.
 *
 * What comes back is a cookie, not a browser credential: nginx no longer holds
 * the password, it asks this app whether the cookie is a session it signed. That
 * is what makes the login a page instead of the browser's own dialog.
 */

import 'server-only'

import { NextRequest, NextResponse } from 'next/server'
import { passwordHash, verifyPassword } from '@/lib/server/credentials'
import { dashboardUser, sessionSecret } from '@/lib/server/config'
import { sessionCookie, sessionKey, signSession } from '@/lib/server/session'
import { isSameOrigin } from '@/lib/server/auth'

// ---------------------------------------------------------------------------
// In-memory rate limiter for the login endpoint.
//
// A production deploy on Vercel should swap this for Vercel KV / Upstash
// so the limit survives across instances. The in-memory map is bounded by
// sweeping expired entries on every call, and it keys on the real client
// address (X-Forwarded-For first hop, falling back to the socket).
// ---------------------------------------------------------------------------

const WINDOW_MS = 15 * 60 * 1000 // 15 minutes
const MAX_ATTEMPTS = 5

type Entry = { count: number; firstAttempt: number }
const attempts = new Map<string, Entry>()

function clientKey(request: NextRequest): string {
  // X-Real-IP is set by nginx from the socket address, so it is the one value a
  // caller cannot write. X-Forwarded-For is client-supplied and nginx appends to
  // it: the first hop is whatever the caller claimed, the last is what nginx
  // actually saw. Keying on the first hop let a script rotate a fake header and
  // dodge the limiter entirely.
  const real = request.headers.get('x-real-ip')?.trim()
  if (real) return real
  const fwd = request.headers.get('x-forwarded-for')
  if (fwd) {
    const hops = fwd.split(',').map((hop) => hop.trim()).filter(Boolean)
    if (hops.length) return hops[hops.length - 1]
  }
  return 'unknown'
}

function recordFailure(key: string): void {
  const now = Date.now()
  const entry = attempts.get(key)
  if (!entry || now - entry.firstAttempt > WINDOW_MS) {
    attempts.set(key, { count: 1, firstAttempt: now })
    return
  }
  entry.count += 1
}

function clearFailures(key: string): void {
  attempts.delete(key)
}

function isRateLimited(key: string): { limited: boolean; retryAfter?: number } {
  const entry = attempts.get(key)
  if (!entry) return { limited: false }
  const elapsed = Date.now() - entry.firstAttempt
  if (elapsed > WINDOW_MS) {
    attempts.delete(key)
    return { limited: false }
  }
  if (entry.count >= MAX_ATTEMPTS) {
    const retryAfter = Math.ceil((WINDOW_MS - elapsed) / 1000)
    return { limited: true, retryAfter }
  }
  return { limited: false }
}

// Sweep expired entries so the map does not grow without bound.
function sweep(): void {
  const now = Date.now()
  for (const [key, entry] of attempts) {
    if (now - entry.firstAttempt > WINDOW_MS) attempts.delete(key)
  }
}

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

function refuse(detail: string, status: number): NextResponse {
  return NextResponse.json({ detail }, { status })
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  // Same-origin only. A sign-in posted from another site would be handing this
  // server a password the visitor did not mean to give it. `isSameOrigin` for
  // what counts as another site.
  if (!isSameOrigin(request)) return refuse('Cross-site requests are not accepted.', 403)

  const secret = sessionSecret()
  if (!secret) {
    return refuse('This server has no session secret, so nobody can sign in.', 500)
  }

  let body: unknown
  try {
    body = await request.json()
  } catch {
    return refuse('Expected a JSON body.', 400)
  }

  // A `user` is still accepted if something sends one — an older page, a script
  // — but it is not required and it is not trusted: the account is the
  // configured one either way. Accepting it and ignoring it means a stale client
  // cannot be used to sign in as a different account by naming it.
  const { password } = (body ?? {}) as { user?: unknown; password?: unknown }
  if (typeof password !== 'string') {
    return refuse('A password is required.', 400)
  }

  const key = clientKey(request)

  // Rate-limit failed attempts. A successful login clears the counter so one
  // mistyped password does not cost the operator a cooldown.
  const { limited, retryAfter } = isRateLimited(key)
  if (limited) {
    return NextResponse.json(
      { detail: 'Too many attempts. Try again later.' },
      {
        status: 429,
        headers: {
          'Retry-After': String(retryAfter),
        },
      },
    )
  }

  const user = dashboardUser

  let check: Awaited<ReturnType<typeof verifyPassword>>
  try {
    check = await verifyPassword(password)
  } catch {
    return refuse('The dashboard password is not configured correctly.', 500)
  }

  // One message for both a missing account and a wrong password: which names
  // exist is not something a login form should be willing to tell anyone.
  if (check !== 'ok') {
    recordFailure(key)
    sweep()
    return refuse('That password is not correct.', 401)
  }

  const hash = passwordHash()
  if (!hash) return refuse('The dashboard password is not configured.', 500)

  // The session is signed with a key derived from the password hash in force, so
  // changing the password invalidates every cookie signed with the old one — the
  // property a password change exists to have, with no session table to keep.
  const token = signSession(sessionKey(secret, hash), user)

  clearFailures(key)
  sweep()

  const response = NextResponse.json({ ok: true })
  response.headers.append('Set-Cookie', sessionCookie(token))
  return response
}
