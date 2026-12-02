import { type FormEvent, useId, useRef, useState } from 'react'
import { ApiError, api } from '../api/client'

const NOTE_MAX = 2000
const ACTOR_KEY = 'vte.staffName'

function rememberedName(): string {
  try {
    return localStorage.getItem(ACTOR_KEY) ?? ''
  } catch {
    return ''
  }
}

function serverMessage(e: unknown): string {
  if (e instanceof ApiError) {
    const b = e.body as { detail?: unknown } | null
    if (Array.isArray(b?.detail)) {
      return b.detail
        .map((d) => String((d as { msg?: string }).msg ?? '').replace(/^Value error, /, ''))
        .filter(Boolean)
        .join(' ')
    }
    if (typeof b?.detail === 'string') return b.detail
  }
  return 'Could not reach the server. Try again.'
}

/** Approve or reject a run waiting for staff review. A note is required; the vendor never sees it. */
export function StaffReviewPanel({ runId, onDecided }: { runId: string; onDecided: () => void }) {
  const [decision, setDecision] = useState<'APPROVED' | 'REJECTED' | null>(null)
  const [note, setNote] = useState('')
  const [actor, setActor] = useState(rememberedName)
  const [error, setError] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const [done, setDone] = useState(false)
  const noteId = useId()
  const actorId = useId()
  const errId = useId()
  const noteRef = useRef<HTMLTextAreaElement>(null)
  const actorRef = useRef<HTMLInputElement>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!decision) return setError('Choose Approve or Reject.')
    if (!note.trim()) {
      setError('A note is required: say why.')
      return noteRef.current?.focus()
    }
    if (!actor.trim()) {
      setError('Your name is required.')
      return actorRef.current?.focus()
    }
    setSending(true)
    setError(null)
    try {
      await api.postJson(`/api/runs/${encodeURIComponent(runId)}/staff-decision`, { decision, note, actor })
      try {
        localStorage.setItem(ACTOR_KEY, actor.trim())
      } catch {
        /* per-browser convenience only */
      }
      setDone(true)
      onDecided()
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409 ? 'This run has already moved on.' : serverMessage(err))
      if (err instanceof ApiError && err.status === 409) onDecided()
    } finally {
      setSending(false)
    }
  }

  if (done) {
    return (
      <p role="status" className="panel px-5 py-4 font-medium">
        Decision recorded — finishing the run…
      </p>
    )
  }

  const action = decision === 'REJECTED' ? 'Reject vendor' : decision === 'APPROVED' ? 'Approve vendor' : 'Record decision'
  return (
    <section aria-labelledby="staff-title" className="panel border-t-[3px] border-t-brand px-5 py-5 sm:px-6">
      <h2 id="staff-title" className="font-semibold">
        Staff decision
      </h2>
      <p className="text-ink-muted">
        The rules could not decide this one. Your decision is final and is recorded beside the rules’ outcome.
      </p>
      <form onSubmit={submit} noValidate className="mt-4 space-y-4">
        <fieldset>
          <legend className="font-semibold">Decision</legend>
          <div className="mt-2 flex flex-wrap gap-3">
            {(['APPROVED', 'REJECTED'] as const).map((d) => (
              <label
                key={d}
                className={`flex cursor-pointer items-center gap-2 border px-4 py-2 font-semibold has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-focus ${
                  decision === d ? (d === 'APPROVED' ? 'border-approved bg-approved-soft' : 'border-rejected bg-rejected-soft') : 'border-line-strong'
                }`}
              >
                <input
                  type="radio"
                  name="staff-decision"
                  value={d}
                  checked={decision === d}
                  onChange={() => setDecision(d)}
                  disabled={sending}
                  className="size-4 accent-brand"
                />
                {d === 'APPROVED' ? 'Approve' : 'Reject'}
              </label>
            ))}
          </div>
        </fieldset>
        <div>
          <label htmlFor={noteId} className="block font-semibold">
            Note <span className="font-normal text-ink-muted">(required; staff only, never sent to the vendor)</span>
          </label>
          <textarea
            id={noteId}
            ref={noteRef}
            value={note}
            maxLength={NOTE_MAX}
            rows={4}
            disabled={sending}
            onChange={(e) => setNote(e.target.value)}
            aria-describedby={errId}
            className="mt-1 block w-full border border-line-strong bg-page px-3 py-2"
          />
          <p className="mt-1 text-right text-sm text-ink-muted tabular-nums">
            {note.length} / {NOTE_MAX}
          </p>
        </div>
        <div>
          <label htmlFor={actorId} className="block font-semibold">
            Your name
          </label>
          <input
            id={actorId}
            ref={actorRef}
            value={actor}
            maxLength={100}
            disabled={sending}
            onChange={(e) => setActor(e.target.value)}
            aria-describedby={errId}
            className="mt-1 block w-full max-w-sm border border-line-strong bg-page px-3 py-2"
          />
        </div>
        <p id={errId} role="alert" className={error ? 'font-semibold text-fail' : 'sr-only'}>
          {error && (
            <>
              <span aria-hidden="true">✕ </span>
              {error}
            </>
          )}
        </p>
        <button
          type="submit"
          disabled={sending}
          className="bg-ink px-5 py-2 font-semibold text-page hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {sending ? 'Recording…' : action}
        </button>
      </form>
    </section>
  )
}
