import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { Decision, HumanDecision, RunDetail } from '../api/types'
import { formatDateTime } from '../lib/runText'

function str(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v.trim() : null
}

/** Last four digits only: the full account number never needs to be on screen here. */
function maskAccount(v: string | null): string | null {
  if (!v) return null
  const digits = v.replace(/\s/g, '')
  return digits.length <= 4 ? digits : `•••• ${digits.slice(-4)}`
}

const VERDICT: Record<string, { label: string; pill: string; dot: string }> = {
  APPROVED: { label: 'Approved', pill: 'bg-approved-soft text-approved ring-approved/20', dot: 'bg-approved' },
  REJECTED: { label: 'Rejected', pill: 'bg-rejected-soft text-rejected ring-rejected/20', dot: 'bg-rejected' },
  PENDING_VENDOR: { label: 'Waiting for vendor', pill: 'bg-pending-soft text-pending ring-pending/20', dot: 'bg-pending' },
  PENDING_STAFF: { label: 'Waiting for staff review', pill: 'bg-pending-soft text-pending ring-pending/20', dot: 'bg-pending' },
}

/** A half-ring gauge for the 0–100 risk score, coloured by band. */
function RiskGauge({ score }: { score: number }) {
  const pct = Math.max(0, Math.min(100, score)) / 100
  const color = score >= 70 ? 'var(--rejected)' : score >= 30 ? 'var(--pending)' : 'var(--approved)'
  const band = score >= 70 ? 'High' : score >= 30 ? 'Medium' : score > 0 ? 'Low' : 'No'
  const r = 34
  const len = Math.PI * r
  return (
    <div className="flex items-center gap-3" role="img" aria-label={`Risk score ${score} of 100, ${band.toLowerCase()} risk`}>
      <svg viewBox="0 0 84 48" className="h-12 w-[84px]" aria-hidden="true">
        <path d="M8 44a34 34 0 0168 0" fill="none" stroke="var(--line)" strokeWidth="7" strokeLinecap="round" />
        <path
          d="M8 44a34 34 0 0168 0"
          fill="none"
          stroke={color}
          strokeWidth="7"
          strokeLinecap="round"
          strokeDasharray={`${len * pct} ${len}`}
          className="transition-[stroke-dasharray] duration-700"
        />
      </svg>
      <div>
        <p className="text-3xl leading-none font-semibold tabular-nums">{score}</p>
        <p className="mt-1 text-xs text-ink-muted">{band} risk</p>
      </div>
    </div>
  )
}

/**
 * The run's header: who the vendor is, what the decision is and how risky it looks, with the
 * identifiers every check is about.
 */
export function IdentityStrip({
  detail,
  status,
  decision,
  staff,
}: {
  detail: RunDetail | null
  status?: ReactNode
  decision?: Decision | null
  staff?: HumanDecision | null
}) {
  const sub = detail?.submission ?? {}
  const name = str(sub.company_name) ?? str(sub.legal_name) ?? 'Vendor check'
  const legal = str(sub.legal_name)
  const india = (str(sub.country) ?? 'IN').toUpperCase().startsWith('IN')
  const ids: [string, string | null][] = india
    ? [
        ['GSTIN', str(sub.gstin)],
        ['PAN', str(sub.pan)],
        ['IFSC', str(sub.ifsc)],
        ['Account', maskAccount(str(sub.bank_account))],
      ]
    : [
        ['VAT number', str(sub.vat_number)],
        ['IBAN', maskAccount(str(sub.iban))],
      ]
  const verdictKey = staff ? staff.decision : decision?.status
  const verdict = verdictKey ? VERDICT[verdictKey] : null

  return (
    <header className="panel overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-x-8 gap-y-5 px-5 pt-5 pb-5 sm:px-6">
        <div className="min-w-0">
          <nav aria-label="Breadcrumb" className="text-sm text-ink-muted">
            <Link to="/dashboard" className="hover:text-ink">
              Vendors
            </Link>
            <span aria-hidden="true" className="mx-2 text-line-strong">
              /
            </span>
            <span>{detail?.scenario_id ? `Prepared case ${detail.scenario_id}` : 'Vendor check'}</span>
          </nav>
          {detail ? (
            <h1 className="mt-2 text-[1.75rem] leading-tight font-semibold">{name}</h1>
          ) : (
            <>
              <h1 className="sr-only">Loading the vendor check</h1>
              <span aria-hidden="true" className="mt-2 block h-8 w-64 max-w-full animate-pulse rounded-md bg-ground-strong" />
            </>
          )}
          {detail ? (
            <p className="mt-1.5 text-sm text-ink-muted">
              {legal && legal !== name ? `${legal}. ` : ''}Submitted {formatDateTime(detail.created_at)} with{' '}
              {detail.documents.length} {detail.documents.length === 1 ? 'document' : 'documents'}.
            </p>
          ) : (
            <span aria-hidden="true" className="mt-2 block h-4 w-80 max-w-full animate-pulse rounded bg-ground-strong" />
          )}
          <div className="mt-3 flex flex-wrap items-center gap-3">
            {verdict && (
              <span className={`decision-reveal inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-sm font-medium ring-1 ring-inset ${verdict.pill}`}>
                <span aria-hidden="true" className={`size-1.5 rounded-full ${verdict.dot}`} />
                {verdict.label}
                {staff ? ' by staff' : ''}
              </span>
            )}
            {status}
          </div>
        </div>
        {decision && <RiskGauge score={decision.risk_score} />}
      </div>
      {detail && (
        <dl className="grid grid-cols-2 border-t border-line bg-ground/60 sm:grid-cols-4">
          {ids.map(([label, value], i) => (
            <div key={label} className={`px-5 py-3 sm:px-6 ${i > 0 ? 'sm:border-l sm:border-line' : ''} ${i >= 2 ? 'border-t border-line sm:border-t-0' : ''}`}>
              <dt className="text-xs text-ink-muted">{label}</dt>
              <dd className={`micr mt-0.5 text-sm font-medium ${value ? 'text-ink' : 'text-ink-muted'}`}>{value ?? 'Not given'}</dd>
            </div>
          ))}
        </dl>
      )}
    </header>
  )
}
