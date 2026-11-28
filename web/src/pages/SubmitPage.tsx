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
              name: 'pan',
              label: 'PAN (Permanent Account Number)',
              hint: '10 characters, for example ABCDE1234F.',
              required: true,
            },
            { name: 'gstin', label: 'GSTIN (GST registration number)', hint: '15 characters.', required: true },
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
            { name: 'bank_account', label: 'Bank account number', required: true, inputMode: 'numeric' },
            { name: 'ifsc', label: 'IFSC (bank branch code)', hint: '11 characters.', required: true },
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
        { name: 'pincode', label: india ? 'PIN code' : 'Postal code', required: true },
        { name: 'phone', label: 'Phone number', required: true, type: 'tel', inputMode: 'tel' },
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

function FormSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="border-t border-line pt-6">
      <legend className="float-left mb-4 w-full text-xl font-bold">{title}</legend>
      <div className="clear-both max-w-xl space-y-5">{children}</div>
    </fieldset>
  )
}

function DemoPanel() {
  const navigate = useNavigate()
  const [scenarios, setScenarios] = useState<Scenario[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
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
    setRunError(null)
    try {
      const { run_id } = await api.postJson<{ run_id: string }>(`/api/demo/scenarios/${id}/run`, {})
      navigate(`/runs/${run_id}`)
    } catch (e) {
      setRunError(errorText(e))
      setBusy(null)
    }
  }

  return (
    <section aria-labelledby="demo-heading" className="border border-line-strong bg-ground p-5 sm:p-6">
      <h2 id="demo-heading" className="text-xl font-bold">
        Run a prepared demo scenario
      </h2>
      <p className="mt-1 text-ink-muted">
        Each scenario is a sample vendor with its documents already attached. Running one starts a
        check straight away.
      </p>

      {loadError && (
        <p role="alert" className="mt-4 font-semibold text-fail">
          <span aria-hidden="true">✕ </span>Could not load the scenarios. {loadError}
        </p>
      )}
      {!scenarios && !loadError && <p className="mt-4 text-ink-muted">Loading scenarios…</p>}

      {scenarios && (
        <ul
          className="mt-4 divide-y divide-line border-y border-line bg-page"
          role="radiogroup"
          aria-label="Demo scenarios"
        >
          {scenarios.map((s) => {
            const isSel = selected === s.id
            return (
              <li
                key={s.id}
                className={`flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 ${isSel ? 'border-l-4 border-l-brand pl-3' : ''}`}
              >
                <label className="flex min-w-0 flex-1 basis-64 cursor-pointer items-start gap-3">
                  <input
                    type="radio"
                    name="scenario"
                    value={s.id}
                    checked={isSel}
                    disabled={busy !== null}
                    onChange={() => setSelected(s.id)}
                    aria-describedby={errId}
                    className="mt-1.5 size-4 shrink-0 accent-brand"
                  />
                  <span>
                    <span className="block font-semibold">{s.title}</span>
                    <span className="block text-sm text-ink-muted">{s.description}</span>
                  </span>
                </label>
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => run(s.id)}
                  aria-label={`Run scenario: ${s.title}`}
                  className="border border-brand bg-page px-4 py-1.5 font-semibold text-brand hover:bg-ground disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {busy === s.id ? 'Starting…' : 'Run'}
                </button>
              </li>
            )
          })}
        </ul>
      )}
      <p id={errId} role="alert" className={runError ? 'mt-3 font-semibold text-fail' : 'sr-only'}>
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
    <div className="max-w-3xl">
      <PageHeading title="Submit a vendor">
        Enter the vendor's details and attach their registration documents. The documents are read,
        and every claim is checked against the onboarding rules.
      </PageHeading>

      <div className="mt-8">
        <DemoPanel />
      </div>

      <h2 className="mt-12 text-2xl font-bold">Or submit a real vendor</h2>
      <p className="mt-1 text-ink-muted">Fields marked * are required.</p>

      <form onSubmit={onSubmit} noValidate className="mt-6 space-y-8">
        <div>
          <label htmlFor={countryId} className="block font-semibold">
            Country of registration <span aria-hidden="true">*</span>
          </label>
          <select
            id={countryId}
            value={country}
            disabled={submitting}
            onChange={(e) => {
              setCountry(e.target.value as Country)
              setFieldErrors({})
            }}
            className="mt-1 w-full max-w-xs border border-line-strong bg-page px-3 py-2"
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
                <div key={f.name}>
                  <label htmlFor={id} className="block font-semibold">
                    {f.label} {f.required && <span aria-hidden="true">*</span>}
                  </label>
                  {f.hint && (
                    <p id={hintId} className="text-sm text-ink-muted">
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
                    disabled={submitting}
                    value={values[f.name] ?? ''}
                    onChange={(e) => setValue(f.name, e.target.value)}
                    aria-invalid={err ? true : undefined}
                    aria-describedby={[f.hint ? hintId : '', err ? errId : ''].filter(Boolean).join(' ') || undefined}
                    className={`mt-1 w-full border bg-page px-3 py-2 ${err ? 'border-2 border-fail' : 'border-line-strong'}`}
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

        <fieldset className="border-t border-line pt-6">
          <legend className="float-left mb-1 w-full text-xl font-bold">Documents</legend>
          <p className="clear-both mb-4 text-ink-muted">
            For example the registration certificate, PAN or tax card, a cancelled cheque or bank
            letter, and a recent utility bill.
          </p>
          <DocumentDrop
            files={files}
            onChange={changeFiles}
            serverErrors={fileErrors}
            disabled={submitting}
            describedBy={submitError ? submitErrId : undefined}
          />
        </fieldset>

        <div className="border-t border-line pt-6">
          <p
            id={submitErrId}
            role="alert"
            className={
              submitError ? 'mb-4 border-l-4 border-fail bg-fail-soft px-4 py-3 font-semibold text-fail' : 'sr-only'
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
            disabled={submitting}
            aria-describedby={submitError ? submitErrId : undefined}
            className="bg-brand px-6 py-2.5 font-bold text-page hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? 'Submitting…' : 'Submit for checking'}
          </button>
        </div>
      </form>
    </div>
  )
}
