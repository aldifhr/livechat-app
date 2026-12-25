/**
 * Synthesizes short pleasant sound alerts using Web Audio API.
 * Completely zero-asset, requires no external sound files.
 */

'use client'

export type ChimeType = 'gift' | 'follow' | 'comment'

/**
 * One AudioContext for the whole page.
 *
 * A new context per chime leaked one audio graph per message and, worse, hit
 * the browser's cap on how many contexts a page may create: after a handful of
 * comments every later chime threw and the dock went silent. Contexts are
 * expensive and meant to be reused; the oscillators are the throwaway part.
 */
let sharedContext: AudioContext | null = null

function audioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null
  const Context =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  if (!Context) return null
  if (!sharedContext || sharedContext.state === 'closed') sharedContext = new Context()
  // Autoplay policy: a context created outside a gesture starts suspended.
  // Resuming is best-effort; a browser that refuses simply plays nothing.
  if (sharedContext.state === 'suspended') void sharedContext.resume().catch(() => {})
  return sharedContext
}

export function playChime(type: ChimeType) {
  const ctx = audioContext()
  if (!ctx) return
  try {
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.connect(gain)
    gain.connect(ctx.destination)
    const now = ctx.currentTime

    if (type === 'gift') {
      // Cheerful 2-tone chime (G5 -> C6)
      osc.frequency.setValueAtTime(783.99, now)
      osc.frequency.setValueAtTime(1046.5, now + 0.1)
      gain.gain.setValueAtTime(0.15, now)
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.35)
      osc.start(now)
      osc.stop(now + 0.35)
    } else if (type === 'follow') {
      // Warm chime tone (E5)
      osc.frequency.setValueAtTime(659.25, now)
      gain.gain.setValueAtTime(0.1, now)
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.25)
      osc.start(now)
      osc.stop(now + 0.25)
    } else {
      // Soft gentle 'pop' for incoming chat comments
      osc.frequency.setValueAtTime(520, now)
      gain.gain.setValueAtTime(0.05, now)
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.1)
      osc.start(now)
      osc.stop(now + 0.1)
    }

    // The nodes outlive this call only until the scheduled stop; release them
    // then rather than leaving a detached graph per message.
    osc.onended = () => {
      osc.disconnect()
      gain.disconnect()
    }
  } catch {
    // A chime is decoration: a browser that refuses audio must not break chat.
  }
}
