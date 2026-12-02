import type { Decision, RunDetail } from '../api/types'
import { docTypeLabel, formatDateTime } from '../lib/runText'

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-t border-line py-5 first:border-t-0 first:pt-0">
      <h2 className="mb-3 text-sm font-semibold">{title}</h2>
      {children}
    </section>
  )
}

/** The case at a glance, beside the story of the run: documents and timing. */
export function CaseRail({ detail }: { detail: RunDetail | null; decision?: Decision | null }) {
  if (!detail) return null
  const docs = detail.documents
  return (
    <aside aria-label="Case summary" className="panel p-5 lg:sticky lg:top-10">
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
