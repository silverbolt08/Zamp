import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, api } from '../api/client'
import type { CheckResult, HumanDecision, RunDetail } from '../api/types'
import { DecisionBanner } from '../components/DecisionBanner'
import { EvidencePanel } from '../components/EvidencePanel'
import { MessagePanel } from '../components/MessagePanel'
import { RiskBreakdown } from '../components/RiskBreakdown'
import { RunLog } from '../components/RunLog'
import { StageTimeline } from '../components/StageTimeline'
import { StaffReviewPanel } from '../components/StaffReviewPanel'
import { WaitingNotice } from '../components/WaitingNotice'
import type { ConnectionState } from '../hooks/useRunEvents'
import { useRunEvents } from '../hooks/useRunEvents'
import { describeEvent } from '../lib/runEventText'
import { formatDateTime } from '../lib/runText'

function ConnectionBadge({ state }: { state: ConnectionState }) {
  const looks: Record<ConnectionState, { label: string; dot: string }> = {
    connecting: { label: 'Connecting…', dot: 'bg-line-strong' },
    live: { label: 'Live', dot: 'bg-pass animate-pulse' },
    reconnecting: { label: 'Reconnecting…', dot: 'bg-warn' },
    closed: { label: 'Disconnected. Reload the page to try again.', dot: 'bg-fail' },
  }
  const l = looks[state]
  return (
    <p className="flex items-center gap-2 text-sm font-semibold text-ink-muted">
      <span aria-hidden="true" className={`size-2.5 shrink-0 rounded-full ${l.dot}`} />
      {l.label}
    </p>
  )
}

function RunView({ runId }: { runId: string }) {
  const [detail, setDetail] = useState<RunDetail | null>(null)
  const [loadError, setLoadError] = useState<{ notFound: boolean } | null>(null)
  const [refreshFailed, setRefreshFailed] = useState<'retrying' | 'stale' | null>(null)
  const [openCheckId, setOpenCheckId] = useState<string | null>(null)
  const detailLoaded = useRef(false)
  const { events, stages, decision: liveDecision, finished, connection } = useRunEvents(runId)

  // Initial load, then again whenever the run changes hands: a decision, a pause (link and
  // messages are stored by then), a reply or staff decision, and the end of the run.
  const decisionCount = events.filter((e) =>
    ['decision', 'paused', 'vendor_replied', 'staff_decided', 'message_sent'].includes(e.type),
  ).length
  const [reloads, setReloads] = useState(0)
  useEffect(() => {
    const ctl = new AbortController()
    let timer: number | undefined
    const load = (isRetry: boolean) => {
      api
        .get<RunDetail>(`/api/runs/${encodeURIComponent(runId)}`, ctl.signal)
        .then((d) => {
          detailLoaded.current = true
          setDetail(d)
          setLoadError(null)
          setRefreshFailed(null)
        })
        .catch((e) => {
          if (ctl.signal.aborted) return
          // Once the page has loaded, a failed refresh must not replace it: keep the current view
          // and say so. Each refresh gets one retry after 3 s (cancelled if a newer refresh
          // starts); the full-page error is only for "no detail yet".
          if (!detailLoaded.current) {
            setLoadError({ notFound: e instanceof ApiError && e.status === 404 })
          } else if (isRetry) {
            setRefreshFailed('stale')
          } else {
            setRefreshFailed('retrying')
            timer = window.setTimeout(() => load(true), 3000)
          }
        })
    }
    load(false)
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
  }, [runId, decisionCount, finished, reloads])

  // Latest result per check: the stored detail, overlaid by anything newer from the stream.
  const checks = useMemo(() => {
    const out: Record<string, CheckResult> = { ...(detail?.checks ?? {}) }
    for (const v of Object.values(stages)) for (const c of v.checks) out[c.check_id] = c
    return out
  }, [detail, stages])

  const decision = liveDecision ?? detail?.decision ?? null
  const staffDecision =
    detail?.final_decision_by === 'staff' ? ((detail.human_decision as HumanDecision | null) ?? null) : null
  const waitingForStaff = detail?.status === 'PENDING_STAFF' && !events.some((e) => e.type === 'staff_decided')
  const openCheck = openCheckId ? (checks[openCheckId] ?? null) : null
  const onOpenCheck = (c: CheckResult) => setOpenCheckId(c.check_id)

  const announcement = useMemo(() => {
    for (let i = events.length - 1; i >= 0; i--) {
      const ev = events[i]
      const text = ev.type === 'stage_finished' || ev.type === 'decision' ? describeEvent(ev) : null
      if (text) return text
    }
    return ''
  }, [events])

  // The error of the current pass (a re-run starts a new pass).
  const lastStart = events.findLastIndex((e) => e.type === 'run_started')
  const errorEvent = events.slice(Math.max(0, lastStart)).findLast((e) => e.type === 'error')
  const canRerun = (detail?.status === 'ERROR' || detail?.status === 'INTERRUPTED') && finished
  const [rerunState, setRerunState] = useState<'idle' | 'starting' | 'failed'>('idle')
  async function rerun() {
    setRerunState('starting')
    try {
      await api.postJson(`/api/runs/${encodeURIComponent(runId)}/rerun`, {})
      window.location.reload() // reconnect the event stream for the new pass
    } catch {
      setRerunState('failed')
    }
  }

  if (loadError && !detail) {
    return (
      <div className="max-w-prose">
        <h1 className="text-3xl font-bold">{loadError.notFound ? 'Run not found' : 'Could not load this run'}</h1>
        <p className="mt-3 text-lg text-ink-muted">
          {loadError.notFound
            ? 'There is no vendor check with this link. It may have been reset.'
            : 'The server could not be reached. Check that the backend is running, then reload the page.'}
        </p>
        <p className="mt-6">
          <Link to="/" className="font-semibold text-brand underline">
            Back to Submit
          </Link>
        </p>
      </div>
    )
  }

  const sub = detail?.submission ?? {}
  const name = String(sub.company_name || sub.legal_name || 'Vendor check')

  return (
    <div className="max-w-4xl">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ink-muted">Vendor check</p>
          <h1 className="text-3xl font-bold">{detail ? name : 'Loading…'}</h1>
          {detail && (
            <p className="mt-1 text-ink-muted">
              {typeof sub.legal_name === 'string' && sub.legal_name !== name && <>{sub.legal_name} · </>}
              Submitted {formatDateTime(detail.created_at)} · {detail.documents.length}{' '}
              {detail.documents.length === 1 ? 'document' : 'documents'}
              {detail.scenario_id && <> · Demo scenario {detail.scenario_id}</>}
            </p>
          )}
        </div>
        {!finished && <ConnectionBadge state={connection} />}
      </div>

      {refreshFailed && (
        <p role="status" className="mt-4 border-l-4 border-warn bg-warn-soft px-3 py-2 text-sm font-semibold">
          {refreshFailed === 'retrying' ? 'Couldn’t refresh — retrying' : 'Couldn’t refresh — showing the last loaded view'}
        </p>
      )}

      <p className="sr-only" aria-live="polite">
        {announcement}
      </p>

      <div className="mt-8">
        {canRerun || (!decision && errorEvent) ? (
          <section className="border-l-8 border-fail bg-fail-soft px-5 py-4">
            <h2 className="text-xl font-bold text-fail">
              {detail?.status === 'INTERRUPTED' ? 'Interrupted' : 'Stopped by an error'}
            </h2>
            <p className="mt-1">{String(errorEvent?.payload.message ?? 'The run could not finish.')}</p>
            {canRerun && (
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={rerun}
                  disabled={rerunState === 'starting'}
                  className="bg-ink px-4 py-2 font-semibold text-page hover:opacity-90 disabled:opacity-60"
                >
                  {rerunState === 'starting' ? 'Starting…' : 'Re-run this check'}
                </button>
                <span role="status" className="text-sm">
                  {rerunState === 'failed'
                    ? 'Could not re-run. Reload the page and try again.'
                    : 'Runs every check again with the documents already received.'}
                </span>
              </div>
            )}
          </section>
        ) : decision ? (
          <DecisionBanner decision={decision} checks={checks} onOpenCheck={onOpenCheck} staff={staffDecision} />
        ) : (
          <section className="border border-dashed border-line-strong px-5 py-4">
            <h2 className="font-bold">{finished ? 'No decision was made' : 'Checking in progress'}</h2>
            <p className="text-ink-muted">
              {finished
                ? 'The run ended before it reached a decision.'
                : 'Each stage below completes in turn. The decision appears here when the checks are done.'}
            </p>
          </section>
        )}
      </div>

      {detail && (detail.status === 'PENDING_VENDOR' || detail.status === 'PENDING_STAFF') && (
        <div className="mt-6">
          <WaitingNotice detail={detail} />
        </div>
      )}

      {waitingForStaff && (
        <div className="mt-6">
          <StaffReviewPanel runId={runId} onDecided={() => setReloads((n) => n + 1)} />
        </div>
      )}

      <section aria-labelledby="stages-title" className="mt-10">
        <h2 id="stages-title" className="text-xl font-bold">
          {finished ? 'What was checked' : 'What is being checked'}
        </h2>
        <p className="text-ink-muted">Open a stage to see its checks, then open a check to see its evidence.</p>
        <StageTimeline runId={runId} stages={stages} onOpenCheck={onOpenCheck} />
      </section>

      {decision && (
        <div className="mt-10">
          <RiskBreakdown decision={decision} checks={checks} />
        </div>
      )}

      {detail?.messages && detail.messages.length > 0 && (
        <div className="mt-10">
          <MessagePanel messages={detail.messages} />
        </div>
      )}

      <div className="mt-10">
        <RunLog events={events} />
      </div>

      <EvidencePanel
        runId={runId}
        check={openCheck}
        documents={detail?.documents ?? []}
        onClose={() => setOpenCheckId(null)}
      />
    </div>
  )
}

/** /runs/:id — the live view while the run streams, and its record once finished. */
export function RunPage() {
  const { id } = useParams<{ id: string }>()
  if (!id) return null
  return <RunView key={id} runId={id} />
}
