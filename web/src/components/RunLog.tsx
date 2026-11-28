import type { RunEvent } from '../api/types'
import { describeEvent } from '../lib/runEventText'
import { formatTime } from '../lib/runText'

export function RunLog({ events }: { events: RunEvent[] }) {
  const lines = events.flatMap((ev) => {
    const text = describeEvent(ev)
    return text ? [{ id: ev.id, at: ev.created_at, text }] : []
  })
  return (
    <section aria-labelledby="log-title">
      <h2 id="log-title" className="text-xl font-bold">
        Run log
      </h2>
      {lines.length === 0 ? (
        <p className="mt-2 text-ink-muted">Nothing has happened yet.</p>
      ) : (
        <ol className="mt-3 max-w-3xl border-t border-line text-sm">
          {lines.map((l) => (
            <li key={l.id} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-4 border-b border-line py-1.5">
              <time dateTime={l.at} className="text-ink-muted tabular-nums">
                {formatTime(l.at)}
              </time>
              <span>{l.text}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
