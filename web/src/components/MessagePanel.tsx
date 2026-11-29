import type { Delivery, MessageOut } from '../api/types'
import { formatDateTime } from '../lib/runText'

const DELIVERY: Record<Delivery, { icon: string; label: string; tone: string }> = {
  sent: { icon: '✓', label: 'Sent by email', tone: 'text-pass' },
  console: { icon: '–', label: 'Shown in the server console (email not configured)', tone: 'text-ink-muted' },
  failed: { icon: '✕', label: 'Email failed', tone: 'text-fail' },
  blocked: { icon: '✕', label: 'Blocked', tone: 'text-fail' },
}

/** Everything the run said to the vendor, and the staff-only summaries, in time order. */
export function MessagePanel({ messages }: { messages: MessageOut[] }) {
  if (messages.length === 0) return null
  return (
    <section aria-labelledby="messages-title">
      <h2 id="messages-title" className="text-xl font-bold">
        Messages
      </h2>
      <p className="text-ink-muted">What the vendor was told, and the summaries kept for staff.</p>
      <ol className="mt-4 space-y-4">
        {messages.map((m) => {
          const d = DELIVERY[m.delivery] ?? DELIVERY.console
          const vendor = m.audience === 'vendor'
          return (
            <li key={m.id} className={`border-l-4 px-4 py-3 ${vendor ? 'border-brand' : 'border-line-strong bg-ground'}`}>
              <p className="flex flex-wrap gap-x-3 text-sm font-semibold text-ink-muted">
                <span>{vendor ? `To the vendor (${m.recipient || 'no address'})` : 'Staff only'}</span>
                <span>{formatDateTime(m.created_at)}</span>
                {vendor && (
                  <span className={d.tone}>
                    <span aria-hidden="true">{d.icon} </span>
                    {d.label}
                  </span>
                )}
                {vendor && m.source && (
                  <span>{m.source === 'llm' ? 'Written by AI, checked for leaks' : 'Fixed wording'}</span>
                )}
              </p>
              <p className="mt-1 font-bold">{m.subject}</p>
              <p className="mt-1 break-words whitespace-pre-wrap">{m.body}</p>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
