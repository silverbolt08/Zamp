import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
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

const STATUS: Partial<Record<RunStatus, { label: string; dot: string; pill: string }>> = {
  APPROVED: { label: 'Approved', dot: 'bg-approved', pill: 'bg-approved-soft text-approved' },
  PENDING_VENDOR: { label: 'Awaiting vendor', dot: 'bg-pending', pill: 'bg-pending-soft text-pending' },
  PENDING_STAFF: { label: 'Awaiting staff', dot: 'bg-pending', pill: 'bg-pending-soft text-pending' },
  REJECTED: { label: 'Rejected', dot: 'bg-rejected', pill: 'bg-rejected-soft text-rejected' },
  RUNNING: { label: 'Checking', dot: 'bg-brand', pill: 'bg-brand-soft text-brand-ink' },
  QUEUED: { label: 'Queued', dot: 'bg-line-strong', pill: 'bg-ground text-ink' },
  ERROR: { label: 'Error', dot: 'bg-fail', pill: 'bg-fail-soft text-fail' },
  INTERRUPTED: { label: 'Interrupted', dot: 'bg-fail', pill: 'bg-fail-soft text-fail' },
}

function waitText(hours: number): string {
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min`
  if (hours < 48) return `${hours.toFixed(1)} h`
  return `${Math.round(hours / 24)} days`
}

function ago(iso: string): string {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins} min ago`
  if (mins < 48 * 60) return `${Math.round(mins / 60)} h ago`
  return `${Math.round(mins / 1440)} days ago`
}

function StatusPill({ status }: { status: RunStatus }) {
  const s = STATUS[status] ?? { label: status, dot: 'bg-line-strong', pill: 'bg-ground text-ink' }
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-sm font-semibold whitespace-nowrap ${s.pill}`}>
      <span aria-hidden="true" className={`size-1.5 rounded-full ${s.dot}`} />
      {s.label}
    </span>
  )
}

function RiskCell({ score }: { score: number | null }) {
  if (score === null) return <span className="text-ink-muted">–</span>
  const tone = score >= 70 ? 'bg-rejected' : score >= 30 ? 'bg-pending' : 'bg-approved'
  return (
    <span className="inline-flex items-center justify-end gap-2.5">
      <span aria-hidden="true" className="h-1.5 w-14 overflow-hidden rounded-full bg-line">
        <span className={`block h-full rounded-full ${tone}`} style={{ width: `${Math.max(4, score)}%` }} />
      </span>
      <span className="w-7 text-right font-semibold tabular-nums">{score}</span>
    </span>
  )
}

/** The counts, then the same numbers as one proportion bar: the shape of the pipeline. */
function Counts({ summary }: { summary: DashboardSummary }) {
  const c = summary.counts
  const items: [string, number, string][] = [
    ['Approved', c.APPROVED, 'bg-approved'],
    ['Awaiting vendor', c.PENDING_VENDOR, 'bg-pending'],
    ['Awaiting staff', c.PENDING_STAFF, 'bg-warn'],
    ['Rejected', c.REJECTED, 'bg-rejected'],
    ['Checking now', c.RUNNING, 'bg-brand'],
    ['Errors', c.ERROR, 'bg-fail'],
  ]
  const total = items.reduce((n, [, v]) => n + v, 0)
  return (
    <section aria-label="Vendor checks by status" className="rounded-lg border border-line p-5 sm:p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-lg font-bold">
          {total} vendor {total === 1 ? 'check' : 'checks'}
        </p>
        <p className="text-sm text-ink-muted">Demo data only; evaluation runs are kept apart.</p>
      </div>
      {total > 0 && (
        <div aria-hidden="true" className="mt-4 flex h-3 gap-0.5 overflow-hidden rounded-full">
          {items
            .filter(([, v]) => v > 0)
            .map(([label, v, tone]) => (
              <span key={label} className={tone} style={{ flexGrow: v }} />
            ))}
        </div>
      )}
      <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-3 lg:grid-cols-6">
        {items.map(([label, n, tone]) => (
          <div key={label} className="flex flex-col-reverse">
            <dt className="mt-1 flex items-center gap-1.5 text-sm text-ink-muted">
              <span aria-hidden="true" className={`size-2 rounded-full ${tone}`} />
              {label}
            </dt>
            <dd className="text-3xl leading-none font-bold tabular-nums">{n}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

const FILTERS: { value: string; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'APPROVED', label: 'Approved' },
  { value: 'PENDING_VENDOR', label: 'Awaiting vendor' },
  { value: 'PENDING_STAFF', label: 'Awaiting staff' },
  { value: 'REJECTED', label: 'Rejected' },
]

function VendorsTab({ summary }: { summary: DashboardSummary }) {
  const navigate = useNavigate()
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
    }, 150)
    return () => {
      window.clearTimeout(t)
      ctl.abort()
    }
  }, [status, q])

  return (
    <div className="space-y-6">
      <Counts summary={summary} />
      <div className="flex flex-wrap items-center justify-between gap-4">
        <fieldset>
          <legend className="sr-only">Show</legend>
          <div className="flex flex-wrap gap-1 rounded-lg bg-ground p-1">
            {FILTERS.map((f) => (
              <label
                key={f.value}
                className={`cursor-pointer rounded-md px-3 py-1.5 text-sm font-semibold has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-focus ${
                  status === f.value ? 'bg-page text-ink shadow-[0_0_0_1px_var(--line)]' : 'text-ink-muted hover:text-ink'
                }`}
              >
                <input
                  type="radio"
                  name="status-filter"
                  value={f.value}
                  checked={status === f.value}
                  onChange={() => setStatus(f.value)}
                  className="sr-only"
                />
                {f.label}
              </label>
            ))}
          </div>
        </fieldset>
        <label className="relative block w-full sm:w-72">
          <span className="sr-only">Search by company</span>
          <svg viewBox="0 0 20 20" aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-muted" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="9" cy="9" r="5.5" />
            <path d="M13.5 13.5L17 17" strokeLinecap="round" />
          </svg>
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search by company"
            className="block w-full border border-line-strong bg-page py-2 pr-3 pl-9"
          />
        </label>
      </div>
      <div className="overflow-hidden rounded-lg border border-line">
        {rows === null ? (
          <p className="px-5 py-8 text-ink-muted">Loading the vendor checks…</p>
        ) : rows.length === 0 ? (
          <p className="px-5 py-8 text-ink-muted">No vendor checks match. Clear the search or pick another status.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[40rem] text-left">
              <thead className="bg-ground text-sm text-ink-muted">
                <tr>
                  <th scope="col" className="px-5 py-3 font-semibold">Company</th>
                  <th scope="col" className="px-3 py-3 font-semibold">Status</th>
                  <th scope="col" className="px-3 py-3 text-right font-semibold">Risk</th>
                  <th scope="col" className="px-5 py-3 text-right font-semibold">Submitted</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.map((r) => (
                  <tr
                    key={r.id}
                    onClick={() => navigate(`/runs/${r.id}`)}
                    className="cursor-pointer transition-colors hover:bg-brand-soft/40"
                  >
                    <td className="px-5 py-3.5">
                      <Link to={`/runs/${r.id}`} className="font-semibold text-ink hover:text-brand" onClick={(e) => e.stopPropagation()}>
                        {r.company_name ?? 'Unnamed vendor'}
                      </Link>
                      {r.scenario_id && <span className="micr ml-3 text-xs text-brand-ink">Demo {r.scenario_id}</span>}
                    </td>
                    <td className="px-3 py-3.5">
                      <StatusPill status={r.status} />
                    </td>
                    <td className="px-3 py-3.5 text-right">
                      <RiskCell score={r.risk_score} />
                    </td>
                    <td className="px-5 py-3.5 text-right text-sm whitespace-nowrap text-ink-muted" title={formatDateTime(r.created_at)}>
                      {ago(r.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

function PendingTab({ summary }: { summary: DashboardSummary }) {
  if (summary.pending.length === 0)
    return (
      <div className="rounded-lg border border-dashed border-line-strong px-6 py-10 text-center">
        <p className="text-lg font-bold">Nothing is waiting</p>
        <p className="mt-1 text-ink-muted">Every vendor check has a final decision.</p>
      </div>
    )
  return (
    <div>
      <p className="text-ink-muted">Longest wait first. Open a row to chase the vendor or decide.</p>
      <ol className="mt-4 divide-y divide-line overflow-hidden rounded-lg border border-line">
        {summary.pending.map((p) => (
          <li key={p.run_id}>
            <Link
              to={`/runs/${p.run_id}`}
              className="grid grid-cols-[5.5rem_minmax(0,1fr)] items-center gap-x-5 px-5 py-4 transition-colors hover:bg-brand-soft/40 sm:grid-cols-[6.5rem_minmax(0,1fr)_auto]"
            >
              <span>
                <span className="block text-2xl leading-none font-bold tabular-nums">{waitText(p.waiting_hours)}</span>
                <span className="mt-1 block text-xs text-ink-muted">waiting</span>
              </span>
              <span className="min-w-0">
                <span className="block truncate font-semibold">{p.company ?? 'Unnamed vendor'}</span>
                <span className="block text-sm text-ink-muted">since {formatDateTime(p.waiting_since)}</span>
              </span>
              <span className="col-start-2 mt-2 sm:col-start-3 sm:mt-0">
                <StatusPill status={p.status} />
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </div>
  )
}

function InsightsTab({ summary }: { summary: DashboardSummary }) {
  const max = Math.max(1, ...summary.top_stuck_reasons.map((r) => r.count))
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <section aria-labelledby="stuck-title" className="rounded-lg border border-line p-5 sm:p-6">
        <h3 id="stuck-title" className="text-lg font-bold">
          Why vendors are stuck
        </h3>
        <p className="text-sm text-ink-muted">The issues behind the checks still waiting on a vendor or on staff.</p>
        {summary.top_stuck_reasons.length === 0 ? (
          <p className="mt-4 text-ink-muted">Nothing is stuck right now.</p>
        ) : (
          <ul className="mt-5 space-y-4">
            {summary.top_stuck_reasons.map((r) => (
              <li key={r.issue_code}>
                <div className="flex justify-between gap-4">
                  <span>{r.label}</span>
                  <span className="font-semibold tabular-nums">{r.count}</span>
                </div>
                <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-ground" aria-hidden="true">
                  <div className="h-full rounded-full bg-brand" style={{ width: `${(r.count / max) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="time-title" className="security-print rounded-lg border border-line p-5 sm:p-6">
        <h3 id="time-title" className="text-lg font-bold">
          Average time to approval
        </h3>
        <p className="mt-4 text-5xl leading-none font-bold tabular-nums">
          {summary.avg_hours_to_approval === null ? '–' : waitText(summary.avg_hours_to_approval)}
        </p>
        <p className="mt-3 text-sm text-ink-muted">From submission to the final approval, whether the rules or a person approved it.</p>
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
