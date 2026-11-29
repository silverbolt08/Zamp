import type { CheckStatus, Decision, RateLimitedPayload, RateLimitReason, RunEvent } from '../api/types'
import { STAGE_LABEL, docTypeLabel, formatDuration, plainText } from './runText'

const STATUS_WORD: Record<CheckStatus, string> = { pass: 'passed', warn: 'needs review', fail: 'failed' }

const DECISION_WORD: Record<Decision['status'], string> = {
  APPROVED: 'Approved',
  PENDING_VENDOR: 'Pending, awaiting the vendor',
  PENDING_STAFF: 'Pending, awaiting staff review',
  REJECTED: 'Rejected',
}

/** Seconds a rate_limited event waits: `seconds`, or `wait_s` on runs recorded before it was renamed. */
export function waitSeconds(p: RateLimitedPayload): number | null {
  const n = Number(p.seconds ?? p.wait_s)
  return Number.isFinite(n) && n > 0 ? n : null
}

/** Why the document reader is waiting, in words. A usage limit reads differently from a slow
 * or busy service; older runs carry no reason and get the general wording. */
export function waitText(seconds: number | null, reason: RateLimitReason | null | undefined): string {
  const retry = seconds !== null ? `retrying in ${seconds} s` : 'retrying shortly'
  return reason === 'rate_limit'
    ? `Usage limit reached at the document reader — ${retry}`
    : `The document reader is slow to respond — ${retry}`
}

/** One human-readable line per event; check results are covered by their stage's line. */
export function describeEvent(ev: RunEvent): string | null {
  const stage = ev.stage ? STAGE_LABEL[ev.stage] : null
  const p = ev.payload
  switch (ev.type) {
    case 'run_started':
      return 'Started'
    case 'stage_started':
      return `${stage} started`
    case 'stage_finished': {
      if (ev.stage === 'decision') return null // the decision event says it in words
      const status = STATUS_WORD[p.status as CheckStatus] ?? String(p.status)
      const extra = typeof p.summary === 'string' ? `: ${plainText(p.summary)}` : ''
      const took = typeof p.duration_ms === 'number' ? ` (${formatDuration(p.duration_ms)})` : ''
      return `${stage} ${status}${extra}${took}`
    }
    case 'decision':
      return `Decision: ${DECISION_WORD[p.status as Decision['status']] ?? String(p.status)}`
    case 'message_sent':
      return p.audience === 'staff' ? 'Staff summary saved' : 'Message sent to the vendor'
    case 'paused':
      return p.waiting_for === 'staff' ? 'Paused, waiting for staff review' : 'Paused, waiting for the vendor to reply'
    case 'vendor_replied':
      return 'The vendor replied'
    case 'resumed':
      return 'Resumed with the new information'
    case 'staff_decided': {
      const word = p.decision === 'REJECTED' ? 'Rejected' : 'Approved'
      return `${word} by ${String(p.actor ?? 'staff')} after staff review`
    }
    case 'rate_limited': {
      const w = p as RateLimitedPayload
      return waitText(waitSeconds(w), w.reason)
    }
    case 'document_read':
      return `Read ${String(p.filename)} — ${docTypeLabel(String(p.doc_type))}${
        p.replayed === true ? ' (recorded AI reading)' : ''
      }`
    case 'error':
      return `Error${stage ? ` in ${stage}` : ''}: ${String(p.message ?? 'unknown')}`
    case 'run_finished':
      return 'Run finished'
    default:
      return null
  }
}
