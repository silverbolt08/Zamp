import type { CheckStatus, Decision, RunEvent } from '../api/types'
import { STAGE_LABEL, docTypeLabel, formatDuration, plainText } from './runText'

const STATUS_WORD: Record<CheckStatus, string> = { pass: 'passed', warn: 'needs review', fail: 'failed' }

const DECISION_WORD: Record<Decision['status'], string> = {
  APPROVED: 'Approved',
  PENDING_VENDOR: 'Pending, awaiting the vendor',
  PENDING_STAFF: 'Pending, awaiting staff review',
  REJECTED: 'Rejected',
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
      return 'Message sent to the vendor'
    case 'paused':
      return 'Paused, waiting for a reply'
    case 'vendor_replied':
      return 'The vendor replied'
    case 'resumed':
      return 'Resumed with the new information'
    case 'staff_decided':
      return 'Staff recorded a decision'
    case 'rate_limited':
      return `Waited ${String(p.seconds ?? '')} s for the document reader (usage limit)`
    case 'document_read':
      return `Read ${String(p.filename)} — ${docTypeLabel(String(p.doc_type))}`
    case 'error':
      return `Error${stage ? ` in ${stage}` : ''}: ${String(p.message ?? 'unknown')}`
    case 'run_finished':
      return 'Run finished'
    default:
      return null
  }
}
