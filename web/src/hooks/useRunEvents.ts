import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api/client'
import type {
  CheckResult,
  CheckStatus,
  Decision,
  DocumentReadPayload,
  DocumentReadStartedPayload,
  RateLimitedPayload,
  RateLimitReason,
  RunDetail,
  RunEvent,
  RunEventType,
  Stage,
  StageFinishedPayload,
} from '../api/types'
import { waitSeconds } from '../lib/runEventText'
import { STAGES } from '../lib/runText'

export type ConnectionState = 'connecting' | 'live' | 'reconnecting' | 'closed'

export type StageState = 'pending' | 'running' | CheckStatus | 'not_run'

/** One document the intake stage reads: 'reading' until its document_read event arrives. */
export interface DocumentProgress {
  documentId: string
  filename: string
  index: number
  total: number
  status: 'reading' | 'read'
  /** When reading began (ISO time), for the elapsed counter. */
  startedAt: string
  docType: string | null
  fieldsRead: number
  lowConfidence: number
  durationMs: number | null
  note: DocumentReadPayload['note']
  /** Replayed from the recorded demo cache rather than read live (staff-facing only). */
  replayed: boolean
}

export interface StageView {
  stage: Stage
  state: StageState
  /** Why a stage is 'not_run': the pipeline skipped it (not built yet) or the run stopped first. */
  notRunReason: 'skipped' | 'stopped' | null
  durationMs: number | null
  /** When the stage last started (ISO time), for the elapsed time while it runs. */
  startedAt: string | null
  /** One-line result from stage_finished, or the error message. */
  summary: string | null
  /** Latest result per check, in the order the checks first reported. */
  checks: CheckResult[]
  /** Seconds the stage is waiting out a rate limit, while it is still running. */
  rateLimitedSeconds: number | null
  /** Why it is waiting; null on older runs that did not say. */
  rateLimitedReason: RateLimitReason | null
  /** Intake only: the documents seen so far this attempt, in reading order. */
  documents: DocumentProgress[]
  /** Intake only: how many documents this attempt reads (0 until the first one starts). */
  documentTotal: number
  /** Decision stage only: the outcome, so it reads "Approved" rather than "Passed". */
  outcome: Decision['status'] | null
  /** How many times the stage has finished (a re-check after a vendor reply counts again). */
  finishedCount: number
}

const EVENT_TYPES: RunEventType[] = [
  'run_started',
  'stage_started',
  'check_result',
  'stage_finished',
  'decision',
  'message_sent',
  'paused',
  'vendor_replied',
  'resumed',
  'staff_decided',
  'rate_limited',
  'document_read_started',
  'document_read',
  'error',
  'run_finished',
]

const TERMINAL = new Set(['APPROVED', 'REJECTED', 'ERROR', 'INTERRUPTED'])

/** Fold the event history into one view per stage. Pure, so replay and live give the same result. */
export function deriveStages(events: RunEvent[], finished: boolean): Record<Stage, StageView> {
  const views = {} as Record<Stage, StageView>
  for (const { stage } of STAGES) {
    views[stage] = {
      stage,
      state: 'pending',
      notRunReason: null,
      durationMs: null,
      startedAt: null,
      summary: null,
      checks: [],
      rateLimitedSeconds: null,
      rateLimitedReason: null,
      documents: [],
      documentTotal: 0,
      outcome: null,
      finishedCount: 0,
    }
  }

  let stopped = false
  let paused = false // waiting for the vendor or staff: stages that did not run are settled
  for (const ev of events) {
    if (ev.type === 'run_started') stopped = false // a re-run starts over
    if (ev.type === 'paused') paused = true
    else if (ev.type === 'vendor_replied' || ev.type === 'resumed' || ev.type === 'staff_decided') paused = false
    const v = ev.stage ? views[ev.stage] : undefined
    switch (ev.type) {
      case 'stage_started':
        if (v) {
          Object.assign(v, {
            state: 'running',
            durationMs: null,
            summary: null,
            rateLimitedSeconds: null,
            rateLimitedReason: null,
            documents: [],
            documentTotal: 0,
          })
          v.startedAt = ev.created_at
        }
        break
      case 'check_result': {
        const check = ev.payload as unknown as CheckResult
        const target = views[check.stage] ?? v
        if (!target) break
        const at = target.checks.findIndex((c) => c.check_id === check.check_id)
        target.checks = at < 0 ? [...target.checks, check] : target.checks.map((c, i) => (i === at ? check : c))
        break
      }
      case 'stage_finished': {
        const p = ev.payload as unknown as StageFinishedPayload
        if (v) {
          Object.assign(v, { state: p.status, durationMs: p.duration_ms, summary: p.summary, rateLimitedSeconds: null, rateLimitedReason: null })
          v.finishedCount += 1
        }
        break
      }
      case 'decision':
        views.decision.outcome = (ev.payload as unknown as Decision).status
        break
      case 'rate_limited':
        if (v) {
          const w = ev.payload as RateLimitedPayload
          v.rateLimitedSeconds = waitSeconds(w)
          v.rateLimitedReason = w.reason ?? null
        }
        break
      case 'document_read_started': {
        if (!v) break
        const p = ev.payload as unknown as DocumentReadStartedPayload
        v.documentTotal = p.total
        v.documents = [
          ...v.documents.filter((d) => d.documentId !== p.document_id),
          {
            documentId: p.document_id,
            filename: p.filename,
            index: p.index,
            total: p.total,
            status: 'reading',
            startedAt: ev.created_at,
            docType: null,
            fieldsRead: 0,
            lowConfidence: 0,
            durationMs: null,
            note: null,
            replayed: false,
          },
        ]
        break
      }
      case 'document_read': {
        if (!v) break
        const p = ev.payload as unknown as DocumentReadPayload
        const done = {
          status: 'read' as const,
          docType: p.doc_type,
          fieldsRead: p.fields_read,
          lowConfidence: p.low_confidence,
          durationMs: p.duration_ms,
          note: p.note,
          replayed: p.replayed === true,
        }
        // A finished read ends any wait announced before it.
        Object.assign(v, { rateLimitedSeconds: null, rateLimitedReason: null })
        v.documentTotal = p.total
        v.documents = v.documents.some((d) => d.documentId === p.document_id)
          ? v.documents.map((d) => (d.documentId === p.document_id ? { ...d, ...done } : d))
          : [...v.documents, { documentId: p.document_id, filename: p.filename, index: p.index, total: p.total, startedAt: ev.created_at, ...done }]
        break
      }
      case 'error':
        stopped = true
        if (v) Object.assign(v, { state: 'fail', summary: String(ev.payload.message ?? 'An error stopped this stage') })
        break
      case 'run_finished':
        if (ev.payload.status === 'ERROR' || ev.payload.status === 'INTERRUPTED') stopped = true
        break
    }
  }

  if (finished || paused) {
    for (const v of Object.values(views)) {
      if (v.state === 'pending') {
        v.state = 'not_run'
        v.notRunReason = stopped ? 'stopped' : 'skipped'
      } else if (v.state === 'running' && finished) {
        v.state = 'not_run'
        v.notRunReason = 'stopped'
        v.summary = 'Stopped before finishing'
      }
    }
  }
  return views
}

/**
 * Follow a run's event stream. The server replays the full history on connect, then streams
 * live; EventSource reconnects by itself and sends Last-Event-ID, so nothing is lost or doubled
 * (ids are de-duplicated here as well). The stream is closed on run_finished.
 */
export function useRunEvents(runId: string) {
  const [events, setEvents] = useState<RunEvent[]>([])
  const [connection, setConnection] = useState<ConnectionState>('connecting')
  const [endedWithoutFinish, setEndedWithoutFinish] = useState(false)
  const seen = useRef(new Set<number>())

  useEffect(() => {
    let disposed = false
    let opened = false
    let gotSinceOpen = false
    const es = new EventSource(`/api/runs/${encodeURIComponent(runId)}/events`)

    const onEvent = (msg: MessageEvent<string>) => {
      let ev: RunEvent
      try {
        ev = JSON.parse(msg.data) as RunEvent
      } catch {
        return
      }
      gotSinceOpen = true
      if (seen.current.has(ev.id)) return
      seen.current.add(ev.id)
      setEvents((prev) => [...prev, ev])
      // No close on run_finished: a re-run run has several in its history. The server ends the
      // stream of a finished run, and the error handler below then stops reconnecting.
    }
    for (const t of EVENT_TYPES) es.addEventListener(t, onEvent)

    es.onopen = () => {
      opened = true
      gotSinceOpen = false
      setConnection('live')
    }
    es.onerror = () => {
      if (disposed) return
      if (es.readyState === EventSource.CLOSED) {
        // The browser gave up (the server answered with an error status).
        setConnection('closed')
        return
      }
      setConnection('reconnecting')
      // The server ends the stream of a finished run straight after the replay. If that
      // happens with nothing new (a run that ended without run_finished), stop reconnecting.
      if (opened && !gotSinceOpen) {
        api
          .get<RunDetail>(`/api/runs/${encodeURIComponent(runId)}`)
          .then((run) => {
            if (disposed || !TERMINAL.has(run.status)) return
            es.close()
            setConnection('closed')
            setEndedWithoutFinish(true)
          })
          .catch(() => {})
      }
    }

    return () => {
      disposed = true
      es.close()
    }
  }, [runId])

  // Finished = the last lifecycle event is run_finished (a re-run starts a new pass).
  const finished = useMemo(() => {
    for (let i = events.length - 1; i >= 0; i--) {
      if (events[i].type === 'run_finished') return true
      if (events[i].type === 'run_started') return false
    }
    return endedWithoutFinish
  }, [events, endedWithoutFinish])
  const stages = useMemo(() => deriveStages(events, finished), [events, finished])
  const decision = useMemo(() => {
    for (let i = events.length - 1; i >= 0; i--) {
      if (events[i].type === 'decision') return events[i].payload as unknown as Decision
      if (events[i].type === 'run_started') break // the current pass has not decided yet
    }
    return null
  }, [events])

  return { events, stages, decision, finished, connection, connected: connection === 'live' }
}
