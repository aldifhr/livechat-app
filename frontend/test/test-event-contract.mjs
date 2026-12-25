/**
 * The overlay frame contract, in the two places the dashboard reads it.
 *
 * `shared/events.ts` declares the union, and `frontend/src/hooks/useRoomEvents.ts`
 * holds the runtime `FRAME_KINDS` guard. A TypeScript type is erased at runtime,
 * so nothing else compares the two: a kind the socket accepts but the union lacks
 * is invisible to `tsc`, and a kind in the union that the guard drops disappears
 * silently on a page that looks fine.
 *
 * Text rather than import, for the same reason `test-proxy-allowlist.mjs` does
 * it: the literal in the file is the thing worth pinning.
 */

import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const REPO = join(HERE, '..', '..')

let passed = 0

function check(label, cond, detail = '') {
  if (cond) {
    passed += 1
    console.log(`  ok   ${label}`)
  } else {
    console.log(`  FAIL ${label}   ${detail}`)
    process.exit(1)
  }
}

const eventsSource = readFileSync(join(REPO, 'shared', 'events.ts'), 'utf8')
const hookSource = readFileSync(
  join(REPO, 'frontend', 'src', 'hooks', 'useRoomEvents.ts'),
  'utf8',
)
const backendSource = readFileSync(join(REPO, 'backend', 'frames.py'), 'utf8')

// Every member's discriminator. A member is `  | NameFrame` and the literal
// lives in the interface above it, so names are resolved to their `type` field.
const unionStart = eventsSource.indexOf('export type OverlayEventFrame =')
check('the OverlayEventFrame union was found', unionStart !== -1)
const unionBody = eventsSource.slice(unionStart)
const unionTypes = [
  ...new Set([...unionBody.matchAll(/^\s{2}\|\s*(\w+)\s*$/gm)].map((m) => m[1])),
]
check('the union has members', unionTypes.length > 0, `got ${unionTypes.length}`)

const unionKinds = unionTypes
  .map((name) => {
    const at = eventsSource.indexOf(`export interface ${name} `)
    if (at === -1) return null
    const body = eventsSource.slice(at, eventsSource.indexOf('\n}', at))
    const literal = body.match(/^\s*type:\s*'([^']+)'/m)
    return literal ? literal[1] : null
  })
  .filter(Boolean)

check(
  'every union member declares a type literal',
  unionKinds.length === unionTypes.length,
  `${unionKinds.length} of ${unionTypes.length}`,
)

const kindsStart = hookSource.indexOf('const FRAME_KINDS = [')
check('the FRAME_KINDS array was found', kindsStart !== -1)
const kindsBody = hookSource.slice(
  kindsStart + 'const FRAME_KINDS = ['.length,
  hookSource.indexOf('] as const', kindsStart),
)
const frameKinds = [...kindsBody.matchAll(/'([^']+)'/g)].map((m) => m[1])

check('the FRAME_KINDS array is not empty', frameKinds.length > 0, `got ${frameKinds.length}`)
check(
  'and it has no duplicates',
  new Set(frameKinds).size === frameKinds.length,
  `${frameKinds.length} entries, ${new Set(frameKinds).size} distinct`,
)
check('the isOverlayFrame guard is exported', /export function isOverlayFrame\(/.test(hookSource))
check(
  'and the socket handler filters through it',
  /if \(isOverlayFrame\(frame\)\)/.test(hookSource),
)
check(
  'and the blind cast is gone',
  !/JSON\.parse\(event\.data\) as OverlayEventFrame/.test(hookSource),
  'the old cast is still there',
)

const sorted = (list) => [...list].sort()
const show = (list) => list.join(', ')

check(
  'the union and FRAME_KINDS list the same kinds',
  JSON.stringify(sorted(unionKinds)) === JSON.stringify(sorted(frameKinds)),
  `union: ${show(sorted(unionKinds))} | hook: ${show(sorted(frameKinds))}`,
)

for (const kind of ['share', 'alert', 'error', 'config']) {
  check(
    `the '${kind}' kind is in both lists`,
    unionKinds.includes(kind) && frameKinds.includes(kind),
  )
}

// These two status fields are carried only when true, so a client that predates
// them reads nothing new — which is exactly why they went unnoticed.
for (const field of ['liveEnded', 'waiting']) {
  check(
    `StatusFrame declares '${field}'`,
    new RegExp(`\\b${field}\\?:`).test(
      eventsSource.slice(
        eventsSource.indexOf('export interface StatusFrame'),
        eventsSource.indexOf('export interface ShareFrame'),
      ),
    ),
  )
  check(`the backend status frame includes '${field}'`, backendSource.includes(`"${field}"`))
}

console.log(`\nall checks passed (${passed})`)
