import type { NextConfig } from 'next'
import { fileURLToPath } from 'node:url'

// `new URL('../', import.meta.url).pathname` is not a filesystem path: on Windows
// it comes back as `/C:/Users/...` — a leading slash and forward slashes, which
// the tracer cannot open, so `npm run dev`/`build` die in a Windows checkout.
// `fileURLToPath` is the conversion that accounts for the platform. `'..'`
// resolves to the repo root, the parent of `frontend/`.
const repoRoot = fileURLToPath(new URL('..', import.meta.url))

const config: NextConfig = {
  // Follow security upgrades. Set so an agent upgrading this app pulls the
  // patched release for a published advisory rather than the newest feature
  // version — the safe default for a deployment that only wants the fix.
  experimental: {
    agentUpgrade: 'security',
  },
  // Standalone output so the VPS runs `node server.js` rather than a full
  // `next start` with the toolchain in the image.
  output: 'standalone',
  // shared/ is a sibling of frontend/, not a part of it, so the tracer starts at the
  // repo root. Without this the build cannot see the overlay contract the app
  // imports and the server fails to start.
  outputFileTracingRoot: repoRoot,
  // Remove the `X-Powered-By: Next.js` header. It is an information leak that
  // tells an attacker the framework version without them having to guess.
  poweredByHeader: false,

  async headers() {
    const csp = [
      "default-src 'self'",
      "script-src 'self' 'unsafe-inline'",
      "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
      "font-src 'self' https://fonts.gstatic.com data:",
      "img-src 'self' data: https:",
      "connect-src 'self' https://kit-backend.aldifhr.my.id https://streamtools.aldifhr.my.id wss://kit-backend.aldifhr.my.id wss://streamtools.aldifhr.my.id",
      "frame-ancestors 'none'",
      "base-uri 'self'",
      "form-action 'self'",
    ].join('; ')

    // Overlays are embedded by OBS and TikTok LIVE Studio, which load the page
    // inside a frame. The global rules below deny framing, so every overlay
    // address has its own rule: same protections, but no X-Frame-Options and an
    // explicit `frame-ancestors *`. Without that, LIVE Studio refuses the link
    // with "enter correct url" before the page has a chance to load.
    const overlayCsp = [
      "default-src 'self'",
      "script-src 'self' 'unsafe-inline'",
      "style-src 'self' 'unsafe-inline' https://fonts.googleapis",
      "font-src 'self' https://fonts.gstatic.com data:",
      "img-src 'self' data: https:",
      "connect-src 'self' https://kit-backend.aldifhr.my.id https://streamtools.aldifhr.my.id wss://kit-backend.aldifhr.my.id wss://streamtools.aldifhr.my.id",
      "frame-ancestors *",
      "base-uri 'self'",
      "form-action 'self'",
    ].join('; ')

    return [
      {
        source: '/((?!_next/static|_next/image|favicon.ico|overlay/).*)',
        headers: [
          {
            key: 'Content-Security-Policy',
            value: csp,
          },
          {
            key: 'X-Frame-Options',
            value: 'DENY',
          },
          {
            key: 'X-Content-Type-Options',
            value: 'nosniff',
          },
          {
            key: 'Referrer-Policy',
            value: 'strict-origin-when-cross-origin',
          },
          {
            key: 'Permissions-Policy',
            value: 'camera=(), microphone=(), geolocation=()',
          },
        ],
      },
      {
        source: '/overlay/:path*',
        headers: [
          { key: 'Content-Security-Policy', value: overlayCsp },
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
        ],
      },
    ]
  },

  // The overlay addresses, locally.
  //
  // In production these are nginx's job, not Next's: the pages are static files
  // served from disk by `snippets/streamtools-overlays.conf`, which is why OBS
  // keeps working while this service restarts, and why nginx has to rewrite
  // `/overlay/chat-overlay` onto the file behind it. Locally there is no nginx,
  // and the extensionless address the app hands out — the one that goes into a
  // browser source — 404s while the `.html` next to it works. A link that is
  // correct in production and dead in development is worse than either, because
  // the only place it can be tested is the place it does not work.
  //
  // The two older short spellings stay available. The full overlay routes are
  // handled by app route handlers, which inject the backend socket origin while
  // keeping the page itself on this frontend host.
  async rewrites() {
    return [
      { source: '/overlay', destination: '/overlay/chat-overlay' },
      { source: '/topchatter', destination: '/overlay/top-chatter' },
    ]
  },
}

export default config
