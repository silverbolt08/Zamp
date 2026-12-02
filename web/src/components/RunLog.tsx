import type { RunEvent } from '../api/types'
import { describeEvent } from '../lib/runEventText'
import { formatTime } from '../lib/runText'

/** Every step of the run in order, folded away until someone wants the full record. */
export function RunLog({ events }: { events: RunEvent[] }) {
  const lines = events.flatMap((ev) => {
    const text = describeEvent(ev)
    return text ? [{ id: ev.id, at: ev.created_at, text }] : []
  })
  return (
    <section aria-labelledby="log-title">
      <details className="group rounded-lg border border-line">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-4 px-5 py-4 [&::-webkit-details-marker]:hidden">
          <span>
            <h2 id="log-title" className="inline text-lg font-bold">
              Run log
            </h2>
            <span className="ml-3 text-sm text-ink-muted">
              {lines.length === 0 ? 'nothing yet' : `${lines.length} steps, with times`}
            </span>
          </span>
          <svg viewBox="0 0 20 20" aria-hidden="true" className="size-4 text-brand transition-transform group-open:rotate-180" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M5 8l5 5 5-5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </summary>
        {lines.length > 0 && (
          <ol className="border-t border-line px-5 pb-3 text-sm">
            {lines.map((l) => (
              <li key={l.id} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-4 border-b border-line py-1.5 last:border-b-0">
                <time dateTime={l.at} className="text-ink-muted">
                  {formatTime(l.at)}
                </time>
                <span>{l.text}</span>
              </li>
            ))}
          </ol>
        )}
      </details>
    </section>
  )
}
