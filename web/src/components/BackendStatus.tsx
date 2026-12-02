import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { Health } from '../api/types'

const POLL_MS = 30_000

type State =
  | { kind: 'checking' }
  | { kind: 'reachable'; health: Health }
  | { kind: 'unreachable' }

type Tone = 'ok' | 'warn' | 'fail' | 'idle'

function describe(state: State): { label: string; tone: Tone } {
  if (state.kind === 'checking') return { label: 'Checking services', tone: 'idle' }
  if (state.kind === 'unreachable') return { label: 'Server unreachable', tone: 'fail' }
  const { postgres, neo4j } = state.health
  if (postgres === 'ok' && neo4j === 'ok') return { label: 'Services online', tone: 'ok' }
  if (postgres === 'down' && neo4j === 'down') return { label: 'Databases offline', tone: 'warn' }
  if (postgres === 'down') return { label: 'Records database offline', tone: 'warn' }
  return { label: 'Relationship graph offline', tone: 'warn' }
}

const DOT: Record<Tone, string> = {
  // On the ink top bar: light tints; the label carries the meaning.
  ok: 'bg-[#3ccb9a] shadow-[0_0_0_3px_rgb(60_203_154/0.18)]',
  warn: 'bg-[#f5b546]',
  fail: 'bg-[#f97066]',
  idle: 'bg-line-strong',
}

/**
 * Unobtrusive indicator of GET /api/health, polled every 30 s.
 * The written label carries the meaning; the dot only repeats it.
 */
export function BackendStatus() {
  const [state, setState] = useState<State>({ kind: 'checking' })

  useEffect(() => {
    let controller: AbortController | undefined

    async function check() {
      controller?.abort()
      controller = new AbortController()
      try {
        const health = await api.get<Health>('/api/health', controller.signal)
        setState({ kind: 'reachable', health })
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setState({ kind: 'unreachable' })
      }
    }

    void check()
    const timer = window.setInterval(check, POLL_MS)
    return () => {
      window.clearInterval(timer)
      controller?.abort()
    }
  }, [])

  const { label, tone } = describe(state)
  return (
    <p role="status" aria-live="polite" className="flex items-center gap-2 text-sm text-nav-ink">
      <span aria-hidden="true" className={`size-2 shrink-0 rounded-full ${DOT[tone]}`} />
      {label}
    </p>
  )
}
