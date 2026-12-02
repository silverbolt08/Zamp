import { useEffect, useId, useMemo, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError, api } from '../api/client'
import { DocumentDrop, MAX_FILES, fileProblem } from '../components/DocumentDrop'
import { PageHeading } from '../components/PageHeading'

interface Scenario {
  id: string
  title: string
  description: string
}

// What each prepared case should come to, so the outcome can be checked at a glance.
const PILL = {
  approved: 'bg-approved-soft text-approved',
  pending: 'bg-pending-soft text-pending',
  rejected: 'bg-rejected-soft text-rejected',
}
const DOT = { approved: 'bg-approved', pending: 'bg-pending', rejected: 'bg-rejected' }
const EXPECTED: Record<string, { label: string; tone: keyof typeof PILL }> = {
  HP: { label: 'Approved', tone: 'approved' },
  E1: { label: 'Rejected', tone: 'rejected' },
  E2A: { label: 'Approved', tone: 'approved' },
  E2B: { label: 'Waits for vendor', tone: 'pending' },
  E3: { label: 'Waits for vendor', tone: 'pending' },
  E4: { label: 'Rejected', tone: 'rejected' },
}

type Country = 'IN' | 'DE' | 'FR' | 'NL'
const COUNTRIES: { code: Country; label: string }[] = [
  { code: 'IN', label: 'India' },
  { code: 'DE', label: 'Germany' },
  { code: 'FR', label: 'France' },
  { code: 'NL', label: 'Netherlands' },
]

interface FieldDef {
  name: string
  label: string
  hint?: string
  required?: boolean
  type?: string
  inputMode?: 'numeric' | 'tel' | 'email' | 'text'
  /** Short field: shares a row with its neighbour on wide screens. */
  half?: boolean
}
interface SectionDef {
  title: string
  fields: FieldDef[]
}

function sectionsFor(country: Country): SectionDef[] {
  const india = country === 'IN'
  return [
    {
      title: 'Company',
      fields: [
        { name: 'company_name', label: 'Company name', required: true },
        {
          name: 'legal_name',
          label: 'Registered legal name',
          hint: 'As written on the registration certificate.',
          required: true,
        },
        { name: 'trade_name', label: 'Trade name (if different)', hint: 'Optional.' },
      ],
    },
    {
      title: 'Tax registration',
      fields: india
        ? [
            {
              name: 'pan', half: true,
              label: 'PAN (Permanent Account Number)',
              hint: '10 characters, for example ABCDE1234F.',
              required: true,
            },
            { name: 'gstin', half: true, label: 'GSTIN (GST registration number)', hint: '15 characters.', required: true },
          ]
        : [
            {
              name: 'vat_number',
              label: 'VAT number',
              hint: 'Starts with the country code, for example DE123456789.',
              required: true,
            },
          ],
    },
    {
      title: 'Bank details',
      fields: india
        ? [
            {
              name: 'account_holder_name',
              label: 'Bank account holder name',
              hint: 'Exactly as printed on the cancelled cheque.',
              required: true,
            },
            { name: 'bank_account', half: true, label: 'Bank account number', hint: 'Digits only.', required: true, inputMode: 'numeric' },
            { name: 'ifsc', half: true, label: 'IFSC (bank branch code)', hint: '11 characters.', required: true },
          ]
        : [
            {
              name: 'account_holder_name',
              label: 'Bank account holder name',
              hint: 'Exactly as on the bank statement or letter.',
              required: true,
            },
            { name: 'iban', label: 'IBAN (international bank account number)', required: true },
          ],
    },
    {
      title: 'Contact & address',
      fields: [
        { name: 'address', label: 'Registered address', required: true },
        { name: 'pincode', half: true, label: india ? 'PIN code' : 'Postal code', required: true },
        { name: 'phone', half: true, label: 'Phone number', required: true, type: 'tel', inputMode: 'tel' },
        { name: 'email', label: 'Email address', required: true, type: 'email', inputMode: 'email' },
        {
          name: 'signatory_name',
          label: 'Authorised signatory name',
          hint: 'The person who signs for the company.',
          required: true,
        },
      ],
    },
  ]
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const b = err.body
    if (b && typeof b === 'object' && 'detail' in b) {
      const d = (b as { detail: unknown }).detail
      if (typeof d === 'string') return d
      if (Array.isArray(d)) {
        return d
          .map((x) => (x && typeof x === 'object' && 'msg' in x ? String((x as { msg: unknown }).msg) : String(x)))
          .join(' ')
      }
    }
    if (err.status === 413) return 'The upload is too large. Keep each file under 10 MB.'
    return `The server could not accept this request (status ${err.status}).`
  }
  return 'Could not reach the server. Check that the backend is running and try again.'
}

/** A form section: its title in a left column on wide screens, its fields on the right. */
function FormSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="border-t border-line px-5 py-6 sm:px-6 md:grid md:grid-cols-[11rem_minmax(0,1fr)] md:gap-x-8">
      <legend className="float-left mb-4 w-full font-semibold md:mb-0 md:w-44">{title}</legend>
      <div className="clear-both grid gap-x-4 gap-y-4 sm:grid-cols-2 md:clear-none md:col-start-2">{children}</div>
    </fieldset>
  )
}

const OUTCOMES: { label: string; rule: string; tone: string }[] = [
  { label: 'Approved', rule: 'Every check passed.', tone: 'bg-approved' },
  { label: 'Waiting for vendor', rule: 'Something only the vendor can fix. They get a secure link.', tone: 'bg-pending' },
  { label: 'Waiting for staff', rule: 'Anything uncertain goes to a person, never to a rejection.', tone: 'bg-pending' },
  { label: 'Rejected', rule: 'A hard fail: a cancelled GSTIN, a watchlist hit, a link to a rejected vendor.', tone: 'bg-rejected' },
]

/** The four outcomes and the rule behind each: what a first-time reader needs to know. */
function OutcomeKey() {
  return (
    <section aria-labelledby="outcomes-title" className="panel p-5">
      <h2 id="outcomes-title" className="font-semibold">
        How a vendor is decided
      </h2>
      <ol className="mt-4 space-y-3.5">
        {OUTCOMES.map((o) => (
          <li key={o.label} className="grid grid-cols-[0.625rem_minmax(0,1fr)] gap-x-3">
            <span aria-hidden="true" className={`mt-[0.45rem] size-2 rounded-full ${o.tone}`} />
            <span className="text-sm">
              <span className="block font-medium">{o.label}</span>
              <span className="block text-ink-muted">{o.rule}</span>
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-4 border-t border-line pt-3 text-xs text-ink-muted">Checked in this order. The first that applies wins.</p>
    </section>
  )
}

/** `locked`: the manual form is submitting. `onBusy` tells the page a demo run is starting,
 * so the two never start at once. */
function DemoPanel({ locked, onBusy }: { locked: boolean; onBusy: (busy: boolean) => void }) {
  const navigate = useNavigate()
  const [scenarios, setScenarios] = useState<Scenario[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [runError, setRunError] = useState<string | null>(null)
  const errId = useId()

  useEffect(() => {
    const ctl = new AbortController()
    api
      .get<Scenario[]>('/api/demo/scenarios', ctl.signal)
      .then(setScenarios)
      .catch((e) => {
        if (!ctl.signal.aborted) setLoadError(errorText(e))
      })
    return () => ctl.abort()
  }, [])

  async function run(id: string) {
    setBusy(id)
    onBusy(true)
    setRunError(null)
    try {
      const { run_id } = await api.postJson<{ run_id: string }>(`/api/demo/scenarios/${id}/run`, {})
      navigate(`/runs/${run_id}`)
    } catch (e) {
      setRunError(errorText(e))
      setBusy(null)
      onBusy(false)
    }
  }

  return (
    <section aria-labelledby="demo-heading" className="panel overflow-hidden">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 px-5 py-4 sm:px-6">
        <h2 id="demo-heading" className="font-semibold">
          Prepared cases
        </h2>
        <p className="text-sm text-ink-muted">Sample vendors with documents attached. About ten seconds each.</p>
      </div>

      {loadError && (
        <p role="alert" className="border-t border-line px-6 py-4 font-medium text-fail">
          <span aria-hidden="true">✕ </span>Could not load the scenarios. {loadError}
        </p>
      )}
      {!scenarios && !loadError && <p className="border-t border-line px-6 py-4 text-ink-muted">Loading the prepared cases…</p>}

      {scenarios && (
        <ul className="divide-y divide-line border-t border-line" aria-label="Demo scenarios">
          {scenarios.map((s) => {
            const exp = EXPECTED[s.id]
            return (
              <li
                key={s.id}
                className="grid grid-cols-[3.5rem_minmax(0,1fr)] items-start gap-x-4 gap-y-3 px-5 py-4 transition-colors hover:bg-ground/70 sm:grid-cols-[3.5rem_minmax(0,1fr)_9.5rem_auto] sm:items-center sm:px-6"
              >
                <span className="micr inline-flex w-fit rounded-md border border-line bg-ground px-1.5 py-0.5 text-xs font-medium text-ink">
                  {s.id}
                </span>
                <div className="min-w-0">
                  <span className="block font-medium">{s.title}</span>
                  <span className="mt-0.5 block text-sm text-ink-muted">{s.description}</span>
                </div>
                {exp ? (
                  <span className={`col-start-2 inline-flex w-fit items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium sm:col-start-3 ${PILL[exp.tone]}`}>
                    <span aria-hidden="true" className={`size-1.5 rounded-full ${DOT[exp.tone]}`} />
                    <span className="sr-only">Should end: </span>
                    {exp.label}
                  </span>
                ) : (
                  <span />
                )}
                <button
                  type="button"
                  disabled={busy !== null || locked}
                  onClick={() => run(s.id)}
                  aria-label={`${busy === s.id ? 'Starting' : 'Run'} scenario: ${s.title}`}
                  className="btn-secondary col-start-2 justify-self-start px-3.5 py-1.5 text-sm disabled:cursor-not-allowed disabled:opacity-60 sm:col-start-4"
                >
                  {busy === s.id ? 'Starting…' : 'Run check'}
                </button>
              </li>
            )
          })}
        </ul>
      )}
      <p id={errId} role="alert" className={runError ? 'border-t border-line px-6 py-3 font-medium text-fail' : 'sr-only'}>
        {runError && (
          <>
            <span aria-hidden="true">✕ </span>
            {runError}
          </>
        )}
      </p>
    </section>
  )
}

export function SubmitPage() {
  const navigate = useNavigate()
  const [country, setCountry] = useState<Country>('IN')
  const [values, setValues] = useState<Record<string, string>>({})
  const [files, setFiles] = useState<File[]>([])
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [fileErrors, setFileErrors] = useState<Record<string, string>>({})
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [demoStarting, setDemoStarting] = useState(false)
  const locked = submitting || demoStarting
  const submitErrId = useId()
  const countryId = useId()

  const secs = useMemo(() => sectionsFor(country), [country])

  function setValue(name: string, v: string) {
    setValues((p) => ({ ...p, [name]: v }))
    setFieldErrors((p) => {
      if (!p[name]) return p
      const next = { ...p }
      delete next[name]
      return next
    })
  }

  function changeFiles(next: File[]) {
    setFiles(next)
    setFileErrors({})
    setSubmitError(null)
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setSubmitError(null)
    setFileErrors({})

    const errs: Record<string, string> = {}
    for (const s of secs) {
      for (const f of s.fields) {
        if (f.required && !(values[f.name] ?? '').trim()) errs[f.name] = 'This field is required.'
      }
    }
    setFieldErrors(errs)

    const badFile = files.find((f) => fileProblem(f))
    let message: string | null = null
    if (Object.keys(errs).length) message = 'Some required fields are empty. Fill in the fields marked below.'
    else if (files.length === 0) message = 'Attach at least one document.'
    else if (files.length > MAX_FILES) message = `Attach at most ${MAX_FILES} documents.`
    else if (badFile) message = `Fix or remove "${badFile.name}" before submitting.`
    if (message) {
      setSubmitError(message)
      return
    }

    const submission: Record<string, string> = { country }
    for (const s of secs) for (const f of s.fields) submission[f.name] = (values[f.name] ?? '').trim()
    const form = new FormData()
    form.append('submission', JSON.stringify(submission))
    for (const f of files) form.append('files', f, f.name)

    setSubmitting(true)
    try {
      const { run_id } = await api.postForm<{ run_id: string }>('/api/runs', form)
      navigate(`/runs/${run_id}`)
    } catch (err) {
      const text = errorText(err)
      setSubmitError(text)
      // If the server names a file, mark it beside that file as well.
      const named = files.find((f) => text.includes(f.name))
      if (named) setFileErrors({ [named.name]: text })
      setSubmitting(false)
    }
  }

  return (
    <div>
      <PageHeading title="New vendor check">
        Documents are read, then every detail is checked against the GST registry, the UN and MHA
        watchlists and every vendor seen before.
      </PageHeading>

      <div className="mt-8 grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="min-w-0 space-y-6">
      <DemoPanel locked={submitting} onBusy={setDemoStarting} />

      <form onSubmit={onSubmit} noValidate className="panel overflow-hidden">
        <div className="px-5 pt-5 pb-1 sm:px-6">
          <h2 className="font-semibold">Check your own vendor</h2>
          <p className="mt-0.5 text-sm text-ink-muted">Fields marked * are required.</p>
        </div>
        <div className="px-5 pt-4 pb-6 sm:px-6 md:pl-[14.5rem]">
          <label htmlFor={countryId} className="block text-sm font-medium">
            Country of registration <span aria-hidden="true">*</span>
          </label>
          <select
            id={countryId}
            value={country}
            disabled={locked}
            onChange={(e) => {
              setCountry(e.target.value as Country)
              setFieldErrors({})
            }}
            className="mt-1.5 w-full max-w-xs border border-line-strong bg-page px-3 py-2"
          >
            {COUNTRIES.map((c) => (
              <option key={c.code} value={c.code}>
                {c.label}
              </option>
            ))}
          </select>
        </div>

        {secs.map((s) => (
          <FormSection key={s.title} title={s.title}>
            {s.fields.map((f) => {
              const id = `f-${f.name}`
              const hintId = `${id}-hint`
              const errId = `${id}-err`
              const err = fieldErrors[f.name]
              return (
                <div key={f.name} className={f.half ? '' : 'sm:col-span-2'}>
                  <label htmlFor={id} className="block text-sm font-medium">
                    {f.label} {f.required && <span aria-hidden="true">*</span>}
                  </label>
                  {f.hint && (
                    <p id={hintId} className="text-xs text-ink-muted">
                      {f.hint}
                    </p>
                  )}
                  <input
                    id={id}
                    name={f.name}
                    type={f.type ?? 'text'}
                    inputMode={f.inputMode}
                    autoComplete="off"
                    required={f.required}
                    disabled={locked}
                    value={values[f.name] ?? ''}
                    onChange={(e) => setValue(f.name, e.target.value)}
                    aria-invalid={err ? true : undefined}
                    aria-describedby={[f.hint ? hintId : '', err ? errId : ''].filter(Boolean).join(' ') || undefined}
                    className={`mt-1.5 w-full border bg-page px-3 py-2 ${err ? 'border-fail ring-3 ring-fail/10' : 'border-line-strong'}`}
                  />
                  {err && (
                    <p id={errId} className="mt-1 flex gap-2 text-sm font-semibold text-fail">
                      <span aria-hidden="true">✕</span>
                      <span>{err}</span>
                    </p>
                  )}
                </div>
              )
            })}
          </FormSection>
        ))}

        <fieldset className="border-t border-line px-5 py-6 sm:px-6 md:grid md:grid-cols-[11rem_minmax(0,1fr)] md:gap-x-8">
          <legend className="float-left mb-4 w-full font-semibold md:mb-0 md:w-44">Documents</legend>
          <div className="clear-both md:clear-none md:col-start-2">
          <p className="mb-4 text-sm text-ink-muted">
            For example the registration certificate, PAN or tax card, a cancelled cheque or bank
            letter, and a recent utility bill.
          </p>
          <DocumentDrop
            files={files}
            onChange={changeFiles}
            serverErrors={fileErrors}
            disabled={locked}
            describedBy={submitError ? submitErrId : undefined}
          />
          </div>
        </fieldset>

        <div className="flex flex-wrap items-center justify-end gap-4 border-t border-line bg-ground/60 px-5 py-4 sm:px-6">
          <p
            id={submitErrId}
            role="alert"
            className={
              submitError ? 'mr-auto rounded-lg bg-fail-soft px-3 py-2 text-sm font-medium text-fail' : 'sr-only'
            }
          >
            {submitError && (
              <>
                <span aria-hidden="true">✕ </span>
                {submitError}
              </>
            )}
          </p>
          <button
            type="submit"
            disabled={locked}
            aria-describedby={submitError ? submitErrId : undefined}
            className="btn-primary px-5 py-2.5 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? 'Starting the check…' : 'Run the check'}
          </button>
        </div>
      </form>
      </div>
      <div className="lg:sticky lg:top-10">
        <OutcomeKey />
      </div>
      </div>
    </div>
  )
}
