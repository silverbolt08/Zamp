import type { Decision, RunDetail } from '../api/types'
import { docTypeLabel, formatDateTime } from '../lib/runText'

/** Risk 0–100 as a meter, with the bands the rules use to colour it. */
function RiskMeter({ score }: { score: number }) {
  const pct = Math.max(0, Math.min(100, score))
  const tone = pct >= 70 ? 'bg-rejected' : pct >= 30 ? 'bg-pending' : 'bg-approved'
  const word = pct >= 70 ? 'High' : pct >= 30 ? 'Medium' : pct > 0 ? 'Low' : 'None'
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <span className="text-5xl leading-none font-bold tabular-nums">{score}</span>
        <span className="text-sm font-semibold text-ink-muted">{word} risk</span>
      </div>
      <div
        role="meter"
        aria-label="Risk score"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={score}
        className="mt-3 h-2 overflow-hidden rounded-full bg-line"
      >
        <div className={`h-full rounded-full ${tone} transition-[width] duration-700`} style={{ width: `${pct}%` }} />
      </div>
      <div className="mt-1 flex justify-between text-xs text-ink-muted tabular-nums" aria-hidden="true">
        <span>0</span>
        <span>100</span>
      </div>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-t border-line py-5 first:border-t-0 first:pt-0">
      <h2 className="mb-3 text-sm font-semibold text-ink-muted">{title}</h2>
      {children}
    </section>
  )
}

/** The case at a glance, beside the story of the run: risk, documents and timing. */
export function CaseRail({ detail, decision }: { detail: RunDetail | null; decision: Decision | null }) {
  if (!detail) return null
  const docs = detail.documents
  return (
    <aside aria-label="Case summary" className="rounded-lg border border-line bg-page p-5 lg:sticky lg:top-6">
      <Section title="Risk score">
        {decision ? <RiskMeter score={decision.risk_score} /> : <p className="text-ink-muted">Scored when the checks finish.</p>}
      </Section>
      <Section title={`Documents received (${docs.length})`}>
        <ul className="space-y-2.5">
          {docs.map((d) => (
            <li key={d.id} className="min-w-0">
              <a
                href={`/api/runs/${encodeURIComponent(detail.id)}/documents/${encodeURIComponent(d.id)}`}
                target="_blank"
                rel="noreferrer"
                className="block truncate font-semibold text-brand hover:underline"
              >
                {d.filename}
              </a>
              <span className="block text-sm text-ink-muted">
                {d.doc_type ? docTypeLabel(d.doc_type) : 'Not identified yet'}
                {d.source === 'vendor_reply' ? ', sent by the vendor later' : ''}
              </span>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Timeline">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
          <dt className="text-ink-muted">Submitted</dt>
          <dd>{formatDateTime(detail.created_at)}</dd>
          {detail.pending_since && (
            <>
              <dt className="text-ink-muted">Waiting since</dt>
              <dd>{formatDateTime(detail.pending_since)}</dd>
            </>
          )}
          {detail.decided_at && (
            <>
              <dt className="text-ink-muted">Decided</dt>
              <dd>{formatDateTime(detail.decided_at)}</dd>
            </>
          )}
        </dl>
      </Section>
    </aside>
  )
}
