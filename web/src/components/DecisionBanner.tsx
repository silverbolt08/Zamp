import type { CheckResult, Decision } from '../api/types'
import { plainText } from '../lib/runText'
import type { IconKind } from './StatusIcon'
import { StatusIcon } from './StatusIcon'

interface Look {
  icon: IconKind
  title: string
  lead: string
  box: string
  ink: string
}

const LOOKS: Record<Decision['status'], Look> = {
  APPROVED: {
    icon: 'pass',
    title: 'Approved',
    lead: 'Every check passed.',
    box: 'border-l-8 border-approved bg-approved-soft',
    ink: 'text-approved',
  },
  PENDING_VENDOR: {
    icon: 'clock',
    title: 'Pending: awaiting the vendor',
    lead: 'The vendor needs to fix:',
    box: 'border-l-8 border-pending bg-pending-soft',
    ink: 'text-pending',
  },
  PENDING_STAFF: {
    icon: 'clock',
    title: 'Pending: awaiting staff review',
    lead: 'A member of staff needs to look at:',
    box: 'border-2 border-l-8 border-pending bg-pending-soft',
    ink: 'text-pending',
  },
  REJECTED: {
    icon: 'fail',
    title: 'Rejected',
    lead: 'Rejected because:',
    box: 'border-l-8 border-rejected bg-rejected-soft',
    ink: 'text-rejected',
  },
}

/** The outcome of the run: the page's one bold element. Reasons are the checks' own summaries. */
export function DecisionBanner({
  decision,
  checks,
  onOpenCheck,
}: {
  decision: Decision
  checks: Record<string, CheckResult>
  onOpenCheck: (c: CheckResult) => void
}) {
  const l = LOOKS[decision.status]
  return (
    <section aria-labelledby="decision-title" className={`px-5 py-5 sm:px-6 ${l.box}`}>
      <div className="flex items-start gap-4">
        <span className={`mt-0.5 flex size-12 shrink-0 items-center justify-center rounded-full border-[3px] border-current bg-page ${l.ink}`}>
          <StatusIcon kind={l.icon} className="size-7" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-ink-muted">Decision</p>
          <h2 id="decision-title" className={`text-3xl font-extrabold ${l.ink}`}>
            {l.title}
          </h2>
          <p className="mt-2 text-lg">{l.lead}</p>
          {decision.reasons.length > 0 && (
            <ul className="mt-2 space-y-1.5">
              {decision.reasons.map((id) => {
                const c = checks[id]
                return (
                  <li key={id} className="flex items-start gap-2 text-lg">
                    <span className={`mt-1 ${l.ink}`}>
                      <StatusIcon kind={c?.status === 'warn' ? 'warn' : 'fail'} className="size-5" />
                    </span>
                    {c ? (
                      <button
                        type="button"
                        aria-haspopup="dialog"
                        onClick={() => onOpenCheck(c)}
                        className="text-left font-semibold underline decoration-line-strong underline-offset-4 hover:decoration-ink"
                      >
                        {plainText(c.summary)}
                      </button>
                    ) : (
                      <span className="font-semibold">{id}</span>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </div>
        <p className="hidden shrink-0 text-right sm:block">
          <span className="block text-sm font-semibold text-ink-muted">Risk score</span>
          <span className="block text-3xl font-bold tabular-nums">{decision.risk_score}</span>
        </p>
      </div>
    </section>
  )
}
