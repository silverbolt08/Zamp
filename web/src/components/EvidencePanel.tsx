import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import type { CheckResult, CheckStatus, DocumentMeta, Evidence } from '../api/types'
import { CHECK_STATUS_LABEL, docTypeLabel, fieldLabel, plainText } from '../lib/runText'
import { DocumentViewer } from './DocumentViewer'
import { StatusIcon } from './StatusIcon'

const TONE: Record<CheckStatus, string> = { pass: 'text-pass', warn: 'text-warn', fail: 'text-fail' }

/** The run's document an evidence item points at: by id, else the latest one of that type. */
function findDocument(ev: Evidence, documents: DocumentMeta[]): DocumentMeta | undefined {
  if (ev.document_id) {
    const byId = documents.find((d) => d.id === ev.document_id)
    if (byId) return byId
  }
  if (!ev.document_type) return undefined
  return documents.filter((d) => d.doc_type === ev.document_type).sort((a, b) => b.attempt - a.attempt)[0]
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-line pt-4 first:border-t-0 first:pt-0">
      <h3 className="font-bold">{title}</h3>
      <div className="mt-2">{children}</div>
    </section>
  )
}

function Value({ value }: { value: string | null }) {
  return value === null || value === '' ? (
    <span className="text-ink-muted">Not given</span>
  ) : (
    <span className="font-semibold break-words tabular-nums">{value}</span>
  )
}

function EvidenceDetails({ check, documents }: { check: CheckResult; documents: DocumentMeta[] }) {
  const entered = check.evidence.filter((e) => !e.document_type && e.field)
  const read = check.evidence.filter((e) => e.document_type)
  const reference = check.evidence.filter((e) => e.reference_value !== null && e.reference_value !== '')

  return (
    <div className="space-y-5">
      {entered.length > 0 && (
        <Section title="Entered by the vendor">
          <dl className="space-y-2">
            {entered.map((e, i) => (
              <div key={i}>
                <dt className="text-sm text-ink-muted">{fieldLabel(e.field)}</dt>
                <dd>
                  <Value value={e.extracted_value} />
                </dd>
              </div>
            ))}
          </dl>
        </Section>
      )}

      {read.length > 0 && (
        <Section title="Read from the documents">
          <ul className="space-y-3">
            {read.map((e, i) => {
              const doc = findDocument(e, documents)
              return (
                <li key={i}>
                  <p className="text-sm text-ink-muted">
                    {docTypeLabel(e.document_type)}
                    {doc ? <> · {doc.filename}</> : <> · not provided</>}
                  </p>
                  {e.field ? (
                    <dl>
                      <dt className="text-sm text-ink-muted">{fieldLabel(e.field)}</dt>
                      <dd className="flex flex-wrap items-baseline gap-x-3">
                        <Value value={e.extracted_value} />
                        {e.confidence !== null && (
                          <span className="text-sm text-ink-muted tabular-nums">
                            read with {Math.round(e.confidence * 100)}% confidence
                          </span>
                        )}
                      </dd>
                    </dl>
                  ) : (
                    <p className="font-semibold">{doc ? 'Document checked as a whole' : 'No such document was uploaded'}</p>
                  )}
                </li>
              )
            })}
          </ul>
        </Section>
      )}

      <Section title="Rule applied">
        <p>{plainText(check.rule_text)}</p>
      </Section>

      {reference.length > 0 && (
        <section aria-label="Staff only: reference values" className="border-2 border-ink bg-ground p-4">
          <p className="flex items-center gap-2 text-sm font-bold tracking-wide uppercase">
            <svg viewBox="0 0 20 20" aria-hidden="true" className="size-4" fill="none" stroke="currentColor" strokeWidth="2">
              <rect x="4.5" y="9" width="11" height="8" rx="1" />
              <path d="M7 9V6.5a3 3 0 0 1 6 0V9" />
            </svg>
            Staff only
          </p>
          <p className="mt-1 text-sm text-ink-muted">
            Reference record the check compared against. Never shown to the vendor.
          </p>
          <dl className="mt-3 space-y-2">
            {reference.map((e, i) => (
              <div key={i}>
                <dt className="text-sm text-ink-muted">{e.field ? `${fieldLabel(e.field)} on record` : 'Value on record'}</dt>
                <dd>
                  <Value value={e.reference_value} />
                </dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {check.vendor_text && (
        <Section title="What the vendor is asked to do">
          <blockquote className="border-l-4 border-line-strong pl-3">{check.vendor_text}</blockquote>
        </Section>
      )}

      <details className="border-t border-line pt-3 text-sm text-ink-muted">
        <summary className="cursor-pointer font-semibold">Technical details</summary>
        <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1">
          <dt>Check</dt>
          <dd className="break-all">{check.check_id}</dd>
          {check.issue_code && (
            <>
              <dt>Issue code</dt>
              <dd>{check.issue_code}</dd>
            </>
          )}
          <dt>Attempt</dt>
          <dd>{check.attempt}</dd>
        </dl>
      </details>
    </div>
  )
}

/**
 * Modal sheet for one check: what was compared, the rule, staff-only reference values, and the
 * source document beside it. A native <dialog> gives focus containment, Escape to close, and
 * focus return to the check that opened it.
 */
export function EvidencePanel({
  runId,
  check,
  documents,
  onClose,
}: {
  runId: string
  check: CheckResult | null
  documents: DocumentMeta[]
  onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (check && !d.open) d.showModal()
    if (!check && d.open) d.close()
  }, [check])

  const docs: DocumentMeta[] = []
  for (const e of check?.evidence ?? []) {
    const d = findDocument(e, documents)
    if (d && !docs.includes(d)) docs.push(d)
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby="evidence-title"
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) ref.current.close()
      }}
      className="m-auto h-[calc(100dvh-2rem)] max-h-none w-[min(78rem,calc(100vw-2rem))] max-w-none border border-line-strong bg-page p-0 text-ink backdrop:bg-ink/50"
    >
      {check && (
        <div className="flex h-full flex-col">
          <header className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
            <div className="min-w-0">
              <p className="text-sm font-semibold text-ink-muted">Evidence</p>
              <h2 id="evidence-title" className="text-xl font-bold">
                {plainText(check.summary)}
              </h2>
              <p className={`mt-1 flex items-center gap-1.5 font-semibold ${TONE[check.status]}`}>
                <StatusIcon kind={check.status} className="size-4" />
                {CHECK_STATUS_LABEL[check.status]}
              </p>
            </div>
            <button
              type="button"
              onClick={() => ref.current?.close()}
              className="shrink-0 border border-line-strong px-3 py-1.5 font-semibold hover:bg-ground"
            >
              Close <span className="sr-only">evidence</span>
              <span aria-hidden="true" className="ml-1 text-sm text-ink-muted">
                Esc
              </span>
            </button>
          </header>

          <div className="grid min-h-0 flex-1 grid-rows-[auto_minmax(28rem,1fr)] overflow-y-auto lg:grid-cols-[minmax(0,25rem)_minmax(0,1fr)] lg:grid-rows-1 lg:overflow-hidden">
            <div className="p-5 lg:overflow-y-auto">
              <EvidenceDetails check={check} documents={documents} />
            </div>
            <div className="flex min-h-0 flex-col border-t border-line p-5 lg:border-t-0 lg:border-l">
              <h3 className="sr-only">Source document</h3>
              <DocumentViewer key={check.check_id} runId={runId} documents={docs} />
            </div>
          </div>
        </div>
      )}
    </dialog>
  )
}
