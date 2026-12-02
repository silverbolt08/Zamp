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

function sizeText(bytes: number) {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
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
  const [dragging, setDragging] = useState(false)
  const problem = file ? fileProblem(file) : null
  const what = issue.doc_type ? docTypeLabel(issue.doc_type) : 'document'
  return (
    <div>
      <p className="font-semibold">{issue.label || `Upload your ${what}`}</p>
      <label
        htmlFor={id}
        onDragOver={(e) => {
          e.preventDefault()
          if (!disabled) setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          if (!disabled && e.dataTransfer.files[0]) onChange(e.dataTransfer.files[0])
        }}
        className={`mt-2 flex cursor-pointer items-center gap-4 rounded-lg border-2 px-4 py-4 transition-colors has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus ${
          file && !problem
            ? 'border-solid border-brand bg-brand-soft/50'
            : dragging
              ? 'border-dashed border-brand bg-brand-soft/40'
              : 'border-dashed border-line-strong hover:border-brand'
        } ${disabled ? 'cursor-not-allowed opacity-60' : ''}`}
      >
        <span
          aria-hidden="true"
          className={`flex size-10 shrink-0 items-center justify-center rounded-full ${file && !problem ? 'bg-brand text-page' : 'bg-ground text-brand'}`}
        >
          <svg viewBox="0 0 20 20" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.8">
            {file && !problem ? (
              <path d="M5 10.5l3.2 3.2L15 7" strokeLinecap="round" strokeLinejoin="round" />
            ) : (
              <path d="M10 13V4m0 0L6.5 7.5M10 4l3.5 3.5M4 13v2.5h12V13" strokeLinecap="round" strokeLinejoin="round" />
            )}
          </svg>
        </span>
        <span className="min-w-0 flex-1">
          {file ? (
            <>
              <span className="block truncate font-semibold">{file.name}</span>
              <span className="block text-sm text-ink-muted">{sizeText(file.size)}. Choose another file to replace it.</span>
            </>
          ) : (
            <>
              <span className="block font-semibold text-brand">Choose a file or drop it here</span>
              <span className="block text-sm text-ink-muted">PDF, PNG or JPEG, up to 10 MB</span>
            </>
          )}
        </span>
        <input
          id={id}
          type="file"
          accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
          disabled={disabled}
          aria-invalid={problem ? true : undefined}
          aria-label={issue.label || `Upload your ${what}`}
          onChange={(e) => onChange(e.target.files?.[0] ?? null)}
          className="sr-only"
        />
      </label>
      {problem && (
        <p className="mt-1.5 text-sm font-semibold text-fail">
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
  const reqGroups = groups(req.issues)
  const answered = reqGroups.filter((g) =>
    g.issues.some((i) => (i.kind === 'document' ? !!files[i.index] : !!fields[i.field ?? '']?.trim())),
  ).length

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
      <div role="status" className="decision-reveal rounded-lg border border-line border-t-[6px] border-t-approved px-6 py-7">
        <h2 className="text-2xl font-bold">Thanks — we’re checking your documents now.</h2>
        <p className="mt-2">
          You don’t need to do anything else. If we need anything more, we’ll email you a new link.
        </p>
      </div>
    )
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-8">
      <ol className="space-y-5">
        {reqGroups.map((g) => (
          <li key={g.request} className="rounded-lg border border-line p-5 sm:p-6">
            <p className="flex gap-4 text-lg">
              <span
                aria-hidden="true"
                className="flex size-8 shrink-0 items-center justify-center rounded-full bg-ink text-sm font-bold text-page"
              >
                {g.request}
              </span>
              <span className="pt-0.5">
                <span className="sr-only">Request {g.request}: </span>
                {g.text}
              </span>
            </p>
            <div className="mt-5 space-y-5 sm:pl-12">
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

      <div>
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

      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-t-2 border-ink pt-6">
        <button
          type="submit"
          disabled={sending || !anything}
          className="w-full bg-brand px-7 py-3 text-lg font-bold text-page hover:bg-brand-ink disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
        >
          {sending ? 'Sending…' : 'Send to us'}
        </button>
        <p className="text-sm text-ink-muted" aria-live="polite">
          {answered} of {reqGroups.length} {reqGroups.length === 1 ? 'request' : 'requests'} answered
        </p>
      </div>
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
        className="mt-1.5 block w-full border border-line-strong bg-page px-3 py-2.5 focus:border-brand"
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
      <p className="text-lg text-ink-muted">{req.company_name ? `Hello, ${req.company_name}` : 'Hello'}</p>
      <h1 className="mt-1 text-4xl leading-[1.1] font-bold sm:text-5xl">
        {(() => {
          const n = new Set(req.issues.map((i) => i.request)).size
          return n === 1 ? 'One thing to finish your onboarding' : `${n} things to finish your onboarding`
        })()}
      </h1>
      <p className="mt-4 text-lg text-ink-muted">Send us what is listed below. We check it straight away and email you if anything else is needed.</p>
      <p className="mt-5 inline-flex items-center gap-2 rounded-full bg-ground px-3 py-1.5 text-sm">
        <svg viewBox="0 0 20 20" aria-hidden="true" className="size-4 text-brand" fill="none" stroke="currentColor" strokeWidth="1.8">
          <rect x="4.5" y="9" width="11" height="8" rx="1.5" />
          <path d="M7 9V6.5a3 3 0 016 0V9" />
        </svg>
        Secure link, valid until{' '}
        {new Date(req.expires_at).toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}
      </p>
      <div className="mt-8">
        <ReplyForm token={token} req={req} />
      </div>
    </div>
  )
}
