import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { ApiError, api } from '../api/client'
import type { PortalIssue, PortalRequest } from '../api/types'
import { fileProblem } from '../components/DocumentDrop'
import { PageHeading } from '../components/PageHeading'
import { docTypeLabel } from '../lib/runText'

// Vendor-facing. Everything shown here comes from the portal API, which is built only from the
// plain-language request text: no checks, evidence, scores or other vendors' details, and
// nothing from the staff pages is imported.

const NOTE_MAX = 2000

type Load =
  | { state: 'loading' }
  | { state: 'ready'; req: PortalRequest }
  | { state: 'invalid' }
  | { state: 'closed' }
  | { state: 'unreachable' }

function detailOf(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null
  const b = e.body as { detail?: unknown } | null
  if (typeof b?.detail === 'string') return b.detail
  if (Array.isArray(b?.detail)) {
    return b.detail.map((d) => String((d as { msg?: string }).msg ?? '').replace(/^Value error, /, '')).join(' ')
  }
  return null
}

function groups(issues: PortalIssue[]): { request: number; text: string; issues: PortalIssue[] }[] {
  const out = new Map<number, { request: number; text: string; issues: PortalIssue[] }>()
  for (const i of issues) {
    const g = out.get(i.request) ?? { request: i.request, text: i.text, issues: [] }
    g.issues.push(i)
    out.set(i.request, g)
  }
  return [...out.values()].sort((a, b) => a.request - b.request)
}

function FileSlot({
  issue,
  file,
  onChange,
  disabled,
}: {
  issue: PortalIssue
  file: File | null
  onChange: (f: File | null) => void
  disabled: boolean
}) {
  const id = useId()
  const problem = file ? fileProblem(file) : null
  const what = issue.doc_type ? docTypeLabel(issue.doc_type) : 'document'
  return (
    <div>
      <label htmlFor={id} className="block font-semibold">
        {issue.label || `Upload your ${what}`}
      </label>
      <p className="text-sm text-ink-muted">PDF, PNG or JPEG, up to 10 MB.</p>
      <input
        id={id}
        type="file"
        accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
        disabled={disabled}
        aria-invalid={problem ? true : undefined}
        onChange={(e) => onChange(e.target.files?.[0] ?? null)}
        className="mt-2 block w-full text-sm file:mr-3 file:border file:border-ink file:bg-page file:px-3 file:py-1.5 file:font-semibold"
      />
      {problem && (
        <p className="mt-1 text-sm font-semibold text-fail">
          <span aria-hidden="true">✕ </span>
          {problem}
        </p>
      )}
    </div>
  )
}

function ReplyForm({ token, req }: { token: string; req: PortalRequest }) {
  const [files, setFiles] = useState<Record<number, File | null>>({})
  const [fields, setFields] = useState<Record<string, string>>({})
  const [note, setNote] = useState('')
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const errRef = useRef<HTMLParagraphElement>(null)
  const noteId = useId()

  const chosen = Object.values(files).filter((f): f is File => f !== null)
  const filled = Object.entries(fields).filter(([, v]) => v.trim() !== '')
  const anything = chosen.length > 0 || filled.length > 0 || note.trim() !== ''
  const badFile = chosen.some((f) => fileProblem(f) !== null)

  function fail(message: string) {
    setError(message)
    window.setTimeout(() => errRef.current?.focus(), 0)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!anything) return fail('Add at least one document, a corrected detail or a note.')
    if (badFile) return fail('One of the files can’t be sent. Choose a PDF, PNG or JPEG under 10 MB.')
    const form = new FormData()
    for (const [index, f] of Object.entries(files)) if (f) form.append(`doc_${index}`, f, f.name)
    if (filled.length) form.append('fields', JSON.stringify(Object.fromEntries(filled.map(([k, v]) => [k, v.trim()]))))
    if (note.trim()) form.append('note', note.trim())
    setSending(true)
    setError(null)
    try {
      await api.postForm(`/api/portal/${encodeURIComponent(token)}/reply`, form)
      setSent(true)
    } catch (err) {
      if (err instanceof ApiError && err.status === 410) fail('This request is closed. If you were sent a newer link, please use that one.')
      else if (err instanceof ApiError && err.status === 409) fail('We’re already checking what you sent. Please try again in a minute.')
      else if (err instanceof ApiError && err.status === 422) fail(detailOf(err) ?? 'Something in the form needs fixing.')
      else fail('We couldn’t send this. Check your connection and try again.')
    } finally {
      setSending(false)
    }
  }

  if (sent) {
    return (
      <div role="status" className="border-l-8 border-approved bg-approved-soft px-5 py-5">
        <h2 className="text-2xl font-bold">Thanks — we’re checking your documents now.</h2>
        <p className="mt-2">
          You don’t need to do anything else. If we need anything more, we’ll email you a new link.
        </p>
      </div>
    )
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-8">
      <ol className="space-y-6">
        {groups(req.issues).map((g) => (
          <li key={g.request} className="border-t border-line pt-5">
            <p className="flex gap-3 text-lg">
              <span className="font-bold tabular-nums">{g.request}.</span>
              <span>{g.text}</span>
            </p>
            <div className="mt-4 space-y-4 pl-7">
              {g.issues.map((i) =>
                i.kind === 'document' ? (
                  <FileSlot
                    key={i.index}
                    issue={i}
                    file={files[i.index] ?? null}
                    disabled={sending}
                    onChange={(f) => setFiles((p) => ({ ...p, [i.index]: f }))}
                  />
                ) : (
                  <FieldInput
                    key={i.index}
                    issue={i}
                    value={fields[i.field ?? ''] ?? ''}
                    disabled={sending}
                    onChange={(v) => i.field && setFields((p) => ({ ...p, [i.field as string]: v }))}
                  />
                ),
              )}
            </div>
          </li>
        ))}
      </ol>

      <div className="border-t border-line pt-5">
        <label htmlFor={noteId} className="block font-semibold">
          Anything you’d like to tell us? <span className="font-normal text-ink-muted">(optional)</span>
        </label>
        <textarea
          id={noteId}
          value={note}
          rows={3}
          maxLength={NOTE_MAX}
          disabled={sending}
          onChange={(e) => setNote(e.target.value)}
          className="mt-1 block w-full border border-line-strong bg-page px-3 py-2"
        />
        <p className="mt-1 text-right text-sm text-ink-muted tabular-nums">
          {note.length} / {NOTE_MAX}
        </p>
      </div>

      <p ref={errRef} tabIndex={-1} role="alert" className={error ? 'font-semibold text-fail' : 'sr-only'}>
        {error && (
          <>
            <span aria-hidden="true">✕ </span>
            {error}
          </>
        )}
      </p>

      <button
        type="submit"
        disabled={sending || !anything}
        className="w-full bg-ink px-5 py-3 text-lg font-semibold text-page hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
      >
        {sending ? 'Sending…' : 'Send to us'}
      </button>
    </form>
  )
}

function FieldInput({
  issue,
  value,
  onChange,
  disabled,
}: {
  issue: PortalIssue
  value: string
  onChange: (v: string) => void
  disabled: boolean
}) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="block font-semibold">
        {issue.label}
      </label>
      <input
        id={id}
        value={value}
        disabled={disabled}
        autoComplete="off"
        onChange={(e) => onChange(e.target.value)}
        className="mt-1 block w-full max-w-md border border-line-strong bg-page px-3 py-2"
      />
    </div>
  )
}

/** /portal/:token — the vendor's page for sending what we asked for. */
export function PortalPage() {
  const { token = '' } = useParams<{ token: string }>()
  const [load, setLoad] = useState<Load>({ state: 'loading' })

  useEffect(() => {
    const ctl = new AbortController()
    api
      .get<PortalRequest>(`/api/portal/${encodeURIComponent(token)}`, ctl.signal)
      .then((req) => setLoad({ state: 'ready', req }))
      .catch((e) => {
        if (ctl.signal.aborted) return
        if (e instanceof ApiError && e.status === 410) setLoad({ state: 'closed' })
        else if (e instanceof ApiError && e.status === 404) setLoad({ state: 'invalid' })
        else setLoad({ state: 'unreachable' })
      })
    return () => ctl.abort()
  }, [token])

  if (load.state === 'loading') return <p className="text-ink-muted">Loading…</p>
  if (load.state === 'invalid')
    return (
      <PageHeading title="This link isn’t valid">
        Please check you copied the whole link from our email. If it still doesn’t work, reply to the email and we’ll help.
      </PageHeading>
    )
  if (load.state === 'closed')
    return (
      <PageHeading title="This request is closed">
        There’s nothing more to do here. If we need anything else, we’ll email you a new link.
      </PageHeading>
    )
  if (load.state === 'unreachable')
    return (
      <PageHeading title="We couldn’t load this page">
        Please check your connection and reload the page.
      </PageHeading>
    )

  const { req } = load
  return (
    <div>
      <PageHeading title="A few things to finish your onboarding">
        {req.company_name ? `For ${req.company_name}. ` : ''}Please send us the items below. This link works until{' '}
        {new Date(req.expires_at).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}.
      </PageHeading>
      <div className="mt-8">
        <ReplyForm token={token} req={req} />
      </div>
    </div>
  )
}
