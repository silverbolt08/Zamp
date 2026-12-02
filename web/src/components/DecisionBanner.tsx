import type { CheckResult, Decision, HumanDecision } from '../api/types'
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
    box: 'border-l-[3px] border-l-approved',
    ink: 'text-approved',
  },
  PENDING_VENDOR: {
    icon: 'clock',
    title: 'Pending: awaiting the vendor',
    lead: 'The vendor needs to fix:',
    box: 'border-l-[3px] border-l-pending',
    ink: 'text-pending',
  },
  PENDING_STAFF: {
    icon: 'clock',
    title: 'Pending: awaiting staff review',
    lead: 'A member of staff needs to look at:',
    box: 'border-l-[3px] border-l-pending',
    ink: 'text-pending',
  },
  REJECTED: {
    icon: 'fail',
    title: 'Rejected',
    lead: 'Rejected because:',
    box: 'border-l-[3px] border-l-rejected',
    ink: 'text-rejected',
  },
}

/** The outcome of the run: the page's one bold element. Reasons are the checks' own summaries.
 * After a staff review, the staff decision leads and the rules' outcome is shown beside it. */
export function DecisionBanner({
  decision,
  checks,
  onOpenCheck,
  staff,
}: {
  decision: Decision
  checks: Record<string, CheckResult>
  onOpenCheck: (c: CheckResult) => void
  staff?: HumanDecision | null
}) {
  const l = staff ? LOOKS[staff.decision] : LOOKS[decision.status]
  const title = staff
    ? `${staff.decision === 'APPROVED' ? 'Approved' : 'Rejected'} by ${staff.actor} after staff review`
    : l.title
  const lead = staff ? 'The rules sent this run to staff review because:' : l.lead
  return (
    <section
      aria-labelledby="decision-title"
      className={`decision-reveal panel px-5 py-5 sm:px-6 ${l.box}`}
    >
      <div className="flex items-start gap-4">
        <span className={`mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-full border-2 border-current bg-page ${l.ink}`}>
          <StatusIcon kind={l.icon} className="size-5" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm text-ink-muted">Decision</p>
          <h2 id="decision-title" className={`text-xl leading-tight font-semibold ${l.ink}`}>
            {title}
          </h2>
          {staff && (
            <blockquote className="mt-3 rounded-lg bg-ground px-4 py-3">
              <p className="text-sm font-semibold text-ink-muted">Staff note</p>
              <p className="whitespace-pre-wrap">{staff.note}</p>
            </blockquote>
          )}
          <p className={staff ? 'mt-4 text-sm text-ink-muted' : 'mt-2 text-sm text-ink-muted'}>{lead}</p>
          {decision.reasons.length > 0 && (
            <ul className="mt-2 space-y-1.5">
              {decision.reasons.map((id) => {
                const c = checks[id]
                return (
                  <li key={id} className="flex items-start gap-2 text-[0.9375rem]">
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
        <p className="hidden shrink-0 text-right sm:block lg:hidden">
          <span className="block text-sm font-semibold text-ink-muted">Risk score</span>
          <span className="block text-3xl font-bold tabular-nums">{decision.risk_score}</span>
        </p>
      </div>
    </section>
  )
}
