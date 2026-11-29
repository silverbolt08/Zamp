import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { EvalLatest } from '../api/types'
import { formatDateTime } from '../lib/runText'

const STATUS_WORD: Record<string, string> = {
  APPROVED: 'Approved',
  PENDING_VENDOR: 'Awaiting vendor',
  PENDING_STAFF: 'Awaiting staff',
  REJECTED: 'Rejected',
  ERROR: 'Error',
}

function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? '—' : `${Math.round(v * 100)}%`
}

/** Evaluation: the 25 ground-truth vendors run through the real workflow (python -m eval.run). */
export function EvalTab() {
  const [data, setData] = useState<EvalLatest | null | undefined>(undefined)
  const [error, setError] = useState(false)

  useEffect(() => {
    const ctl = new AbortController()
    api
      .get<EvalLatest | null>('/api/eval/latest', ctl.signal)
      .then(setData)
      .catch(() => !ctl.signal.aborted && setError(true))
    return () => ctl.abort()
  }, [])

  if (error) return <p className="text-fail">Could not load the evaluation.</p>
  if (data === undefined) return <p className="text-ink-muted">Loading…</p>
  if (data === null)
    return (
      <p className="text-ink-muted">
        No evaluation has been run yet. Run <code className="font-mono">python -m eval.run</code> from{' '}
        <code className="font-mono">api/</code>.
      </p>
    )

  const m = data.metrics
  const mismatches = data.per_vendor.filter((r) => r.expected !== r.got)
  const docs = m.documents
  return (
    <div className="space-y-10">
      <p className="text-ink-muted">
        {m.total} test vendors with known right answers, each run through the real checks to its first decision. Ran{' '}
        {formatDateTime(data.finished_at)},{' '}
        {data.llm_mode === 'cache'
          ? `documents read from recorded AI readings${docs ? ` (${docs.recorded}) and the synthetic answer key (${docs.test_reader})` : ''}`
          : 'documents read live by the AI'}
        .
      </p>

      <dl className="grid gap-px border border-line bg-line sm:grid-cols-3">
        <div className="bg-page px-5 py-4">
          <dt className="font-semibold">Accuracy</dt>
          <dd className="text-4xl font-bold tabular-nums">{pct(m.accuracy)}</dd>
          <dd className="text-sm text-ink-muted">
            {m.total - mismatches.length} of {m.total} decisions match the expected outcome
          </dd>
        </div>
        <div className="border-l-8 border-rejected bg-rejected-soft px-5 py-4">
          <dt className="font-semibold">False rejections</dt>
          <dd className="text-4xl font-bold tabular-nums">{pct(m.false_rejection_rate)}</dd>
          <dd className="text-sm">
            The costly error: a good vendor turned away. Share of vendors that should not be rejected but were.
          </dd>
        </div>
        <div className="bg-page px-5 py-4">
          <dt className="font-semibold">False approvals</dt>
          <dd className="text-4xl font-bold tabular-nums">{pct(m.false_approval_rate)}</dd>
          <dd className="text-sm text-ink-muted">Share of vendors that should not be approved but were.</dd>
        </div>
      </dl>

      <section aria-labelledby="eval-vendors">
        <h3 id="eval-vendors" className="text-lg font-bold">
          Each vendor
        </h3>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[36rem] text-left text-sm">
            <thead className="border-b border-line-strong text-ink-muted">
              <tr>
                <th className="py-2 pr-3 font-semibold">Vendor</th>
                <th className="py-2 pr-3 font-semibold">Expected</th>
                <th className="py-2 pr-3 font-semibold">Got</th>
                <th className="py-2 pr-3 font-semibold">Issues raised</th>
                <th className="py-2 text-right font-semibold">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.per_vendor.map((r) => {
                const ok = r.expected === r.got
                return (
                  <tr key={r.id} className={ok ? '' : 'bg-fail-soft'}>
                    <td className="py-2 pr-3 font-semibold">{r.id}</td>
                    <td className="py-2 pr-3">{STATUS_WORD[r.expected] ?? r.expected}</td>
                    <td className="py-2 pr-3">
                      {ok ? (
                        <span className="text-pass">✓ {STATUS_WORD[r.got] ?? r.got}</span>
                      ) : (
                        <span className="font-semibold text-fail">✕ {STATUS_WORD[r.got] ?? r.got} (mismatch)</span>
                      )}
                    </td>
                    <td className="py-2 pr-3 font-mono text-xs break-words">{r.got_codes.join(', ') || '—'}</td>
                    <td className="py-2 text-right tabular-nums">{r.seconds.toFixed(1)} s</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="eval-codes">
        <h3 id="eval-codes" className="text-lg font-bold">
          Each kind of issue
        </h3>
        <p className="text-sm text-ink-muted">
          Precision: of the times we raised it, how often it was right. Recall: of the vendors that had it, how many we caught.
        </p>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[30rem] text-left text-sm">
            <thead className="border-b border-line-strong text-ink-muted">
              <tr>
                <th className="py-2 pr-3 font-semibold">Issue</th>
                <th className="py-2 pr-3 text-right font-semibold">Vendors with it</th>
                <th className="py-2 pr-3 text-right font-semibold">Raised</th>
                <th className="py-2 pr-3 text-right font-semibold">Precision</th>
                <th className="py-2 text-right font-semibold">Recall</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {Object.entries(m.per_code).map(([code, s]) => (
                <tr key={code}>
                  <td className="py-2 pr-3 font-mono text-xs">{code}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{s.support}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{s.raised}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{pct(s.precision)}</td>
                  <td className="py-2 text-right tabular-nums">{pct(s.recall)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-sm text-ink-muted">Average {m.avg_seconds} s per vendor.</p>
      </section>
    </div>
  )
}
