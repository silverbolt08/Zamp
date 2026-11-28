import { useEffect, useId, useState } from 'react'
import type { CheckResult, Stage } from '../api/types'
import type { StageState, StageView } from '../hooks/useRunEvents'
import { STAGES, formatDuration, plainText } from '../lib/runText'
import { CheckRow } from './CheckRow'
import type { IconKind } from './StatusIcon'
import { StatusIcon } from './StatusIcon'

interface Look {
  icon: IconKind
  label: string
  /** Marker circle: border + fill + icon colour. */
  marker: string
  text: string
}

function look(v: StageView): Look {
  const states: Record<StageState, Look> = {
    pending: { icon: 'waiting', label: 'Waiting', marker: 'border-line-strong bg-page text-line-strong', text: 'text-ink-muted' },
    running: { icon: 'running', label: 'In progress', marker: 'border-ink bg-page text-ink', text: 'text-ink' },
    pass: { icon: 'pass', label: 'Passed', marker: 'border-pass bg-pass-soft text-pass', text: 'text-pass' },
    warn: { icon: 'warn', label: 'Needs review', marker: 'border-warn bg-warn-soft text-warn', text: 'text-warn' },
    fail: { icon: 'fail', label: 'Failed', marker: 'border-fail bg-fail-soft text-fail', text: 'text-fail' },
    not_run: {
      icon: 'not_run',
      label: v.notRunReason === 'not_built' ? 'Not in this build yet' : 'Not run',
      marker: 'border-line bg-not-run-soft text-not-run',
      text: 'text-not-run',
    },
  }
  const decided = v.state === 'pass' || v.state === 'warn' || v.state === 'fail'
  if (v.outcome && decided) {
    const outcomes: Record<NonNullable<StageView['outcome']>, Look> = {
      APPROVED: { ...states.pass, label: 'Approved' },
      PENDING_VENDOR: { icon: 'clock', label: 'Pending', marker: 'border-pending bg-pending-soft text-pending', text: 'text-pending' },
      PENDING_STAFF: { icon: 'clock', label: 'Pending', marker: 'border-pending bg-pending-soft text-pending', text: 'text-pending' },
      REJECTED: { ...states.fail, label: 'Rejected' },
    }
    return outcomes[v.outcome]
  }
  return states[v.state]
}

/** Seconds since `since`, ticking once a second; null when not running. */
function useElapsed(since: string | null): number | null {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!since) return
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [since])
  return since ? Math.max(0, now - Date.parse(since)) : null
}

function wholeSeconds(ms: number): string {
  const total = Math.floor(ms / 1000)
  return total < 60 ? `${total} s` : `${Math.floor(total / 60)} min ${total % 60} s`
}

const RANK = { fail: 0, warn: 1, pass: 2 } as const

/** Failed and needs-review checks first, otherwise in the order they reported. */
function problemsFirst(checks: CheckResult[]): CheckResult[] {
  return [...checks].sort((a, b) => RANK[a.status] - RANK[b.status])
}

function StageItem({
  view,
  label,
  last,
  open,
  onToggle,
  onOpenCheck,
}: {
  view: StageView
  label: string
  last: boolean
  open: boolean
  onToggle: () => void
  onOpenCheck: (c: CheckResult) => void
}) {
  const listId = useId()
  const l = look(view)
  const muted = view.state === 'not_run' || view.state === 'pending'
  const count = view.checks.length
  const elapsed = useElapsed(view.state === 'running' ? view.startedAt : null)
  const summary =
    view.state === 'running' && view.rateLimitedSeconds
      ? `Waiting ${view.rateLimitedSeconds} s for the document reader (usage limit), then continuing`
      : view.summary && plainText(view.summary)

  const body = (
    <>
      <span className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
        <span className={`text-lg font-bold ${muted ? 'text-ink-muted' : 'text-ink'}`}>{label}</span>
        <span className={`text-sm font-semibold ${l.text}`}>{l.label}</span>
        {elapsed !== null && (
          <span className="text-sm text-ink-muted tabular-nums">{wholeSeconds(elapsed)} so far</span>
        )}
        {view.durationMs !== null && (
          <span className="text-sm text-ink-muted tabular-nums">{formatDuration(view.durationMs)}</span>
        )}
      </span>
      {summary && <span className="mt-0.5 block text-ink-muted">{summary}</span>}
    </>
  )

  return (
    <li className="relative grid grid-cols-[2rem_minmax(0,1fr)] gap-x-4">
      {!last && <span aria-hidden="true" className="absolute top-9 bottom-0 left-[15px] w-0.5 bg-line" />}
      <span className={`relative mt-1.5 flex size-8 items-center justify-center rounded-full border-2 ${l.marker}`}>
        <StatusIcon kind={l.icon} className="size-[18px]" />
      </span>

      <div className={last ? 'pb-1' : 'pb-6'}>
        {count > 0 ? (
          <button
            type="button"
            aria-expanded={open}
            aria-controls={listId}
            onClick={onToggle}
            className="group grid w-full grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 py-1.5 text-left"
          >
            <span>{body}</span>
            <span className="group-hover:underline mt-1 flex items-center gap-1.5 text-sm font-semibold whitespace-nowrap text-brand">
              {open ? 'Hide' : 'Show'} {count} {count === 1 ? 'check' : 'checks'}
              <svg
                viewBox="0 0 20 20"
                aria-hidden="true"
                className={`size-4 transition-transform ${open ? 'rotate-180' : ''}`}
                fill="none"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M5.5 8l4.5 4.5L14.5 8" />
              </svg>
            </span>
          </button>
        ) : (
          <div className="py-1.5">{body}</div>
        )}

        {count > 0 && open && (
          <ul id={listId} className="mt-2 divide-y divide-line border-y border-line">
            {problemsFirst(view.checks).map((c) => (
              <CheckRow key={c.check_id} check={c} onOpen={onOpenCheck} />
            ))}
          </ul>
        )}
      </div>
    </li>
  )
}

/**
 * The nine stages in order. A stage with checks expands to list them; stages that finished
 * with a problem start expanded so the reason is in view.
 */
export function StageTimeline({
  stages,
  onOpenCheck,
}: {
  stages: Record<Stage, StageView>
  onOpenCheck: (c: CheckResult) => void
}) {
  const [overrides, setOverrides] = useState<Partial<Record<Stage, boolean>>>({})

  return (
    <ol aria-label="Stages" className="mt-4">
      {STAGES.map(({ stage, label }, i) => {
        const view = stages[stage]
        const open = overrides[stage] ?? (view.state === 'warn' || view.state === 'fail')
        return (
          <StageItem
            key={stage}
            view={view}
            label={label}
            last={i === STAGES.length - 1}
            open={open}
            onToggle={() => setOverrides((p) => ({ ...p, [stage]: !open }))}
            onOpenCheck={onOpenCheck}
          />
        )
      })}
    </ol>
  )
}
