import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { DashboardSummary, RunStatus, RunSummary } from '../api/types'
import { EvalTab } from '../components/EvalTab'
import { PageHeading } from '../components/PageHeading'
import { formatDateTime } from '../lib/runText'

const TABS = [
  { id: 'vendors', label: 'Vendors' },
  { id: 'pending', label: 'Pending' },
  { id: 'insights', label: 'Insights' },
  { id: 'evaluation', label: 'Evaluation' },
] as const
type TabId = (typeof TABS)[number]['id']

const STATUS: Partial<Record<RunStatus, { label: string; tone: string }>> = {
  APPROVED: { label: 'Approved', tone: 'text-approved' },
  PENDING_VENDOR: { label: 'Awaiting vendor', tone: 'text-pending' },
  PENDING_STAFF: { label: 'Awaiting staff', tone: 'text-pending' },
  REJECTED: { label: 'Rejected', tone: 'text-rejected' },
  RUNNING: { label: 'Checking', tone: 'text-ink' },
  QUEUED: { label: 'Queued', tone: 'text-ink' },
  ERROR: { label: 'Error', tone: 'text-fail' },
  INTERRUPTED: { label: 'Interrupted', tone: 'text-fail' },
}

function waitText(hours: number): string {
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min`
  if (hours < 48) return `${hours.toFixed(1)} h`
  return `${Math.round(hours / 24)} days`
}

function StatusLabel({ status }: { status: RunStatus }) {
  const s = STATUS[status] ?? { label: status, tone: '' }
  return <span className={`font-semibold ${s.tone}`}>{s.label}</span>
}

function Counts({ summary }: { summary: DashboardSummary }) {
  const c = summary.counts
  const items: [string, number, string][] = [
    ['Approved', c.APPROVED, 'border-approved'],
    ['Awaiting vendor', c.PENDING_VENDOR, 'border-pending'],
    ['Awaiting staff', c.PENDING_STAFF, 'border-pending'],
    ['Rejected', c.REJECTED, 'border-rejected'],
    ['Checking now', c.RUNNING, 'border-line-strong'],
    ['Errors', c.ERROR, 'border-fail'],
  ]
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-6 border-y-2 border-ink py-6 sm:grid-cols-3 lg:grid-cols-6">
      {items.map(([label, n, tone]) => (
        <div key={label} className={`flex flex-col-reverse border-l-4 pl-3 ${tone}`}>
          <dt className="mt-2 text-sm text-ink-muted">{label}</dt>
          <dd className="text-4xl leading-none font-bold tabular-nums">{n}</dd>
        </div>
      ))}
    </dl>
  )
}

function VendorsTab({ summary }: { summary: DashboardSummary }) {
  const [status, setStatus] = useState<string>('')
  const [q, setQ] = useState('')
  const [rows, setRows] = useState<RunSummary[] | null>(null)

  useEffect(() => {
    const ctl = new AbortController()
    const params = new URLSearchParams({ dataset: 'demo' })
    if (status) params.set('status', status)
    if (q.trim()) params.set('q', q.trim())
    const t = window.setTimeout(() => {
      api
        .get<RunSummary[]>(`/api/runs?${params}`, ctl.signal)
        .then(setRows)
        .catch(() => {})
    }, 200)
    return () => {
      window.clearTimeout(t)
      ctl.abort()
    }
  }, [status, q])

  return (
    <div className="space-y-6">
      <Counts summary={summary} />
      <div className="flex flex-wrap items-end gap-4">
        <label className="block">
          <span className="block text-sm font-semibold">Status</span>
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="mt-1 border border-line-strong bg-page px-3 py-2"
          >
            <option value="">All</option>
            {(['APPROVED', 'PENDING_VENDOR', 'PENDING_STAFF', 'REJECTED', 'RUNNING', 'ERROR'] as RunStatus[]).map((s) => (
              <option key={s} value={s}>
                {STATUS[s]?.label}
              </option>
            ))}
          </select>
        </label>
        <label className="block min-w-0 flex-1 sm:max-w-xs">
          <span className="block text-sm font-semibold">Search by company</span>
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="mt-1 block w-full border border-line-strong bg-page px-3 py-2"
          />
        </label>
      </div>
      {rows === null ? (
        <p className="text-ink-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="text-ink-muted">No vendor checks match.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[36rem] text-left">
            <thead className="border-b border-line-strong text-sm text-ink-muted">
              <tr>
                <th className="py-2 pr-3 font-semibold">Company</th>
                <th className="py-2 pr-3 font-semibold">Status</th>
                <th className="py-2 pr-3 text-right font-semibold">Risk</th>
                <th className="py-2 font-semibold">Submitted</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((r) => (
                <tr key={r.id} className="hover:bg-ground">
                  <td className="py-2 pr-3">
                    <Link to={`/runs/${r.id}`} className="font-semibold text-brand underline underline-offset-2">
                      {r.company_name ?? 'Unnamed vendor'}
                    </Link>
                    {r.scenario_id && <span className="ml-2 text-sm text-ink-muted">Demo {r.scenario_id}</span>}
                  </td>
                  <td className="py-2 pr-3">
                    <StatusLabel status={r.status} />
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums">{r.risk_score ?? '—'}</td>
                  <td className="py-2 text-sm text-ink-muted">{formatDateTime(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function PendingTab({ summary }: { summary: DashboardSummary }) {
  if (summary.pending.length === 0) return <p className="text-ink-muted">Nothing is waiting. Every check has a final decision.</p>
  return (
    <div>
      <p className="text-ink-muted">Oldest first: these vendors are waiting on someone.</p>
      <ol className="mt-4 divide-y divide-line border-y border-line">
        {summary.pending.map((p) => (
          <li key={p.run_id} className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 py-3">
            <span>
              <Link to={`/runs/${p.run_id}`} className="font-semibold text-brand underline underline-offset-2">
                {p.company ?? 'Unnamed vendor'}
              </Link>
              <span className="ml-3">
                <StatusLabel status={p.status} />
              </span>
            </span>
            <span className="text-sm text-ink-muted">
              waiting {waitText(p.waiting_hours)} · since {formatDateTime(p.waiting_since)}
            </span>
          </li>
        ))}
      </ol>
    </div>
  )
}

function InsightsTab({ summary }: { summary: DashboardSummary }) {
  const max = Math.max(1, ...summary.top_stuck_reasons.map((r) => r.count))
  return (
    <div className="space-y-10">
      <section aria-labelledby="stuck-title">
        <h3 id="stuck-title" className="text-lg font-bold">
          Why vendors are stuck
        </h3>
        <p className="text-sm text-ink-muted">The issues behind the checks still waiting on a vendor or staff (top 5).</p>
        {summary.top_stuck_reasons.length === 0 ? (
          <p className="mt-3 text-ink-muted">Nothing is stuck right now.</p>
        ) : (
          <ul className="mt-4 space-y-3">
            {summary.top_stuck_reasons.map((r) => (
              <li key={r.issue_code}>
                <div className="flex justify-between gap-4 text-sm">
                  <span>{r.label}</span>
                  <span className="font-semibold tabular-nums">{r.count}</span>
                </div>
                <div className="mt-1 h-3 bg-ground" aria-hidden="true">
                  <div className="h-3 bg-pending" style={{ width: `${(r.count / max) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="time-title">
        <h3 id="time-title" className="text-lg font-bold">
          Average time to approval
        </h3>
        <p className="mt-1 text-3xl font-bold tabular-nums">
          {summary.avg_hours_to_approval === null ? '—' : waitText(summary.avg_hours_to_approval)}
        </p>
        <p className="text-sm text-ink-muted">From submission to the final approval, by the rules or by staff.</p>
      </section>
    </div>
  )
}

/** /dashboard — every vendor check in the demo dataset, what is waiting, and the evaluation. */
export function DashboardPage() {
  const [params, setParams] = useSearchParams()
  const tab = (TABS.find((t) => t.id === params.get('tab'))?.id ?? 'vendors') as TabId
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [error, setError] = useState(false)
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({})

  useEffect(() => {
    const ctl = new AbortController()
    api
      .get<DashboardSummary>('/api/dashboard/summary', ctl.signal)
      .then(setSummary)
      .catch(() => !ctl.signal.aborted && setError(true))
    return () => ctl.abort()
  }, [])

  const select = (id: TabId) => setParams(id === 'vendors' ? {} : { tab: id }, { replace: true })
  const onKey = (e: KeyboardEvent) => {
    const i = TABS.findIndex((t) => t.id === tab)
    const next = e.key === 'ArrowRight' ? (i + 1) % TABS.length : e.key === 'ArrowLeft' ? (i + TABS.length - 1) % TABS.length : -1
    if (next < 0) return
    e.preventDefault()
    select(TABS[next].id)
    tabRefs.current[TABS[next].id]?.focus()
  }
  const pendingCount = useMemo(() => summary?.pending.length ?? 0, [summary])

  return (
    <div className="max-w-5xl">
      <PageHeading title="Dashboard">Every vendor check, what is waiting on whom, and how well the checks do on known cases.</PageHeading>
      <div role="tablist" aria-label="Dashboard sections" onKeyDown={onKey} className="mt-10 flex flex-wrap gap-x-1 border-b border-line-strong">
        {TABS.map((t) => (
          <button
            key={t.id}
            ref={(el) => {
              tabRefs.current[t.id] = el
            }}
            role="tab"
            id={`tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={`panel-${t.id}`}
            tabIndex={tab === t.id ? 0 : -1}
            onClick={() => select(t.id)}
            className={`-mb-px border-b-4 px-4 py-2 font-semibold whitespace-nowrap ${
              tab === t.id ? 'border-ink text-ink' : 'border-transparent text-ink-muted hover:text-ink'
            }`}
          >
            {t.label}
            {t.id === 'pending' && pendingCount > 0 && <span className="ml-1 tabular-nums">({pendingCount})</span>}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="mt-6">
        {tab === 'evaluation' ? (
          <EvalTab />
        ) : error ? (
          <p className="text-fail">Could not load the dashboard. Check that the backend is running.</p>
        ) : !summary ? (
          <p className="text-ink-muted">Loading…</p>
        ) : tab === 'vendors' ? (
          <VendorsTab summary={summary} />
        ) : tab === 'pending' ? (
          <PendingTab summary={summary} />
        ) : (
          <InsightsTab summary={summary} />
        )}
      </div>
    </div>
  )
}
