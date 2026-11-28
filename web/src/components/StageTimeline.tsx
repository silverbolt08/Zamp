import { useId, useState } from 'react'
import type { CheckResult, Stage } from '../api/types'
import type { StageState, StageView } from '../hooks/useRunEvents'
import { useElapsed } from '../hooks/useElapsed'
import { waitText } from '../lib/runEventText'
import { STAGES, formatDuration, plainText, wholeSeconds } from '../lib/runText'
import { CheckRow } from './CheckRow'
import { DocumentProgress } from './DocumentProgress'
import { GraphPanel, GraphPlaceholder } from './GraphPanel'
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

const RANK = { fail: 0, warn: 1, pass: 2 } as const

/** Failed and needs-review checks first, otherwise in the order they reported. */
function problemsFirst(checks: CheckResult[]): CheckResult[] {
  return [...checks].sort((a, b) => RANK[a.status] - RANK[b.status])
}

function StageItem({
  runId,
  view,
  label,
  last,
  open,
  onToggle,
  onOpenCheck,
}: {
  runId: string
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
  // "Links to other vendors" shows the relationship graph with its checks once it has run.
  const graph = view.stage === 'graph'
  const running = view.state === 'running'
  const hasGraph = graph && view.finishedCount > 0 && !running
  const expandable = count > 0 || hasGraph
  const elapsed = useElapsed(view.state === 'running' ? view.startedAt : null)
  const reading = view.documents.find((d) => d.status === 'reading')
  const summary =
    view.state === 'running' && view.rateLimitedSeconds
      ? waitText(view.rateLimitedSeconds, view.rateLimitedReason)
      : view.state === 'running' && view.documentTotal > 0
        ? `Reading document ${reading ? reading.index : Math.min(view.documents.length + 1, view.documentTotal)} of ${view.documentTotal}…`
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
        {expandable ? (
          <button
            type="button"
            aria-expanded={open}
            aria-controls={listId}
            onClick={onToggle}
            className="group grid w-full grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 py-1.5 text-left"
          >
            <span>{body}</span>
            <span className="group-hover:underline mt-1 flex items-center gap-1.5 text-sm font-semibold whitespace-nowrap text-brand">
              {open ? 'Hide' : 'Show'} {hasGraph ? 'graph' : <>{count} {count === 1 ? 'check' : 'checks'}</>}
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

        <DocumentProgress documents={view.documents} total={view.documentTotal} stageRunning={view.state === 'running'} />

        {graph && running && <GraphPlaceholder />}

        {hasGraph && open && (
          <div id={listId}>
            {/* Remounted each time the stage finishes, so the graph is fetched then and only then. */}
            <GraphPanel key={view.finishedCount} runId={runId} checks={view.checks} onOpenCheck={onOpenCheck} />
          </div>
        )}

        {!hasGraph && count > 0 && open && (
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
  runId,
  stages,
  onOpenCheck,
}: {
  runId: string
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
            runId={runId}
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
