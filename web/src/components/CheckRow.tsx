import type { CheckResult, CheckStatus } from '../api/types'
import { CHECK_STATUS_LABEL, plainText } from '../lib/runText'
import { StatusIcon } from './StatusIcon'

const TONE: Record<CheckStatus, string> = {
  pass: 'text-pass',
  warn: 'text-warn',
  fail: 'text-fail',
}

/** One check inside an expanded stage: status, plain summary, and the way into its evidence. */
export function CheckRow({ check, onOpen }: { check: CheckResult; onOpen: (check: CheckResult) => void }) {
  // A passing check that could not be compared (e.g. a field unread) says so instead of "Passed".
  const skipped = check.status === 'pass' && /^Skipped/.test(check.summary)
  const label = skipped ? 'Skipped' : CHECK_STATUS_LABEL[check.status]
  return (
    <li>
      <button
        type="button"
        onClick={() => onOpen(check)}
        aria-haspopup="dialog"
        className="group grid w-full grid-cols-[1.25rem_minmax(0,1fr)_auto] items-start gap-x-3 px-3 py-2.5 text-left hover:bg-ground"
      >
        <span className={`mt-0.5 ${skipped ? 'text-not-run' : TONE[check.status]}`}>
          <StatusIcon kind={skipped ? 'not_run' : check.status} />
        </span>
        <span>
          <span className="block">{plainText(check.summary)}</span>
          <span className="flex flex-wrap gap-x-3 text-sm font-semibold">
            <span className={skipped ? 'text-not-run' : TONE[check.status]}>{label}</span>
            {check.attempt > 1 && (
              <span className="inline-flex items-center gap-1 text-ink-muted">
                <span aria-hidden="true">↻</span> Re-checked after the vendor replied
              </span>
            )}
          </span>
        </span>
        <span className="mt-0.5 text-sm font-semibold whitespace-nowrap text-brand group-hover:underline">
          Evidence <span aria-hidden="true">›</span>
        </span>
      </button>
    </li>
  )
}
