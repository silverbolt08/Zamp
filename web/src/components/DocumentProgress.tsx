import type { DocumentProgress as Doc } from '../hooks/useRunEvents'
import { useElapsed } from '../hooks/useElapsed'
import { docTypeLabel, formatDuration, wholeSeconds } from '../lib/runText'
import type { IconKind } from './StatusIcon'
import { StatusIcon } from './StatusIcon'

const NOTE_TEXT = {
  llm_unavailable: 'AI unavailable — staff will check',
  ocr_unavailable: 'Text check unavailable — staff will check',
} as const

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`
}

interface RowLook {
  icon: IconKind
  text: string
  /** Colour of the icon and the label; the written label always carries the meaning. */
  tone: string
  /** Second, warning line (icon + words) for a read that needs a look. */
  warning: string | null
}

function readLook(d: Doc): RowLook {
  const base = `${docTypeLabel(d.docType)} · ${plural(d.fieldsRead, 'field', 'fields')} read${
    d.durationMs !== null ? ` · ${formatDuration(d.durationMs)}` : ''
  }`
  const warning = d.note
    ? NOTE_TEXT[d.note]
    : d.lowConfidence > 0
      ? `${plural(d.lowConfidence, 'field', 'fields')} unclear`
      : d.fieldsRead === 0
        ? 'No fields could be read'
        : null
  return { icon: warning ? 'warn' : 'pass', text: base, tone: warning ? 'text-warn' : 'text-pass', warning }
}

function DocumentRow({ doc, stageRunning }: { doc: Doc; stageRunning: boolean }) {
  const reading = doc.status === 'reading' && stageRunning
  const elapsed = useElapsed(reading ? doc.startedAt : null)

  let look: RowLook
  if (doc.status === 'read') look = readLook(doc)
  else if (reading) look = { icon: 'running', text: 'Reading…', tone: 'text-ink', warning: null }
  else look = { icon: 'not_run', text: 'Not finished', tone: 'text-not-run', warning: null }

  return (
    <li className="flex items-start gap-2.5 py-1.5">
      <span className={`mt-0.5 shrink-0 ${look.tone}`}>
        <StatusIcon kind={look.icon} className="size-[18px]" />
      </span>
      <span className="min-w-0">
        <span className="font-semibold break-words">{doc.filename}</span>
        <span className="text-ink-muted"> · {look.text}</span>
        {elapsed !== null && <span className="text-ink-muted tabular-nums"> · {wholeSeconds(elapsed)} so far</span>}
        {look.warning && <span className={`block text-sm font-semibold ${look.tone}`}>{look.warning}</span>}
        {doc.status === 'read' && doc.replayed && (
          <span className="mt-0.5 flex items-center gap-1 text-sm text-ink-muted">
            <StatusIcon kind="recorded" className="size-4 shrink-0" />
            recorded AI reading
          </span>
        )}
      </span>
    </li>
  )
}

function PendingRow({ index, total, stageRunning }: { index: number; total: number; stageRunning: boolean }) {
  return (
    <li className="flex items-start gap-2.5 py-1.5 text-ink-muted">
      <span className="mt-0.5 shrink-0 text-line-strong">
        <StatusIcon kind={stageRunning ? 'waiting' : 'not_run'} className="size-[18px]" />
      </span>
      <span>
        Document {index} of {total} · {stageRunning ? 'Waiting' : 'Not read'}
      </span>
    </li>
  )
}

/** The documents the intake stage reads, one row each: waiting, reading, or read. */
export function DocumentProgress({
  documents,
  total,
  stageRunning,
}: {
  documents: Doc[]
  total: number
  stageRunning: boolean
}) {
  if (documents.length === 0) return null
  const waiting = Array.from({ length: Math.max(0, total - documents.length) }, (_, i) => documents.length + i + 1)
  return (
    <ul aria-label="Documents" className="mt-2 divide-y divide-line border-y border-line">
      {documents.map((d) => (
        <DocumentRow key={d.documentId} doc={d} stageRunning={stageRunning} />
      ))}
      {waiting.map((n) => (
        <PendingRow key={`pending-${n}`} index={n} total={total} stageRunning={stageRunning} />
      ))}
    </ul>
  )
}
