// Plain-language wording for the run page: stage names, document types, field names, and
// small formatters. The backend speaks in ids (BANK_PROOF, account_holder_name); a procurement
// buyer reads "Bank proof" and "Account holder name".

import type { CheckStatus, Stage } from '../api/types'

export const STAGES: { stage: Stage; label: string }[] = [
  { stage: 'intake', label: 'Identify documents' },
  { stage: 'extraction', label: 'Read fields' },
  { stage: 'format', label: 'Check formats' },
  { stage: 'consistency', label: 'Cross-check details' },
  { stage: 'integrity', label: 'Document integrity' },
  { stage: 'sanctions', label: 'Watchlist screening' },
  { stage: 'graph', label: 'Links to other vendors' },
  { stage: 'decision', label: 'Decision' },
  { stage: 'communication', label: 'Message to vendor' },
]

export const STAGE_LABEL = Object.fromEntries(STAGES.map((s) => [s.stage, s.label])) as Record<Stage, string>

const DOC_TYPES: Record<string, string> = {
  GST_CERTIFICATE: 'GST certificate',
  PAN_CARD: 'PAN card',
  BANK_PROOF: 'Bank proof',
  ADDRESS_PROOF: 'Address proof',
  VAT_CERTIFICATE: 'VAT certificate',
  UNKNOWN: 'Unrecognised document',
}

export function docTypeLabel(t: string | null | undefined): string {
  if (!t) return 'Document'
  return DOC_TYPES[t] ?? humanise(t)
}

const FIELDS: Record<string, string> = {
  pan: 'PAN',
  gstin: 'GSTIN',
  ifsc: 'IFSC code',
  iban: 'IBAN',
  vat_number: 'VAT number',
  bank_account: 'Bank account number',
  account_number: 'Account number',
  account_holder_name: 'Account holder name',
  legal_name: 'Legal name',
  company_name: 'Company name',
  trade_name: 'Trade name',
  address: 'Address',
  pincode: 'PIN / postal code',
  phone: 'Phone number',
  email: 'Email address',
  signatory_name: 'Authorised signatory',
  document_date: 'Document date',
}

export function fieldLabel(f: string | null | undefined): string {
  if (!f) return ''
  return FIELDS[f] ?? humanise(f)
}

function humanise(id: string): string {
  const s = id.replace(/[_.]+/g, ' ').toLowerCase().trim()
  return s.charAt(0).toUpperCase() + s.slice(1)
}

const DOC_TOKEN = new RegExp(`\\b(${Object.keys(DOC_TYPES).join('|')})\\b`, 'g')

/**
 * Display form of a backend sentence: document-type ids become words ("ADDRESS_PROOF not
 * provided" -> "Address proof not provided"), and the sentence starts with a capital.
 */
export function plainText(s: string): string {
  let out = s.replace(DOC_TOKEN, (_m, t: string, offset: number) => {
    const label = DOC_TYPES[t]
    // Lower-case the first letter mid-sentence, but never inside an acronym ("PAN card").
    const acronym = label.charAt(1) === label.charAt(1).toUpperCase()
    return offset === 0 || acronym ? label : label.charAt(0).toLowerCase() + label.slice(1)
  })
  out = out.replace(/\bA (?=[aeiouAEIOU])/g, 'An ')
  return out.charAt(0).toUpperCase() + out.slice(1)
}

export const CHECK_STATUS_LABEL: Record<CheckStatus, string> = {
  pass: 'Passed',
  warn: 'Needs review',
  fail: 'Failed',
}

export function formatDuration(ms: number): string {
  if (ms < 1000) return 'under 1 s'
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`
  const m = Math.floor(ms / 60_000)
  const s = Math.round((ms % 60_000) / 1000)
  return `${m} min ${s} s`
}

export function wholeSeconds(ms: number): string {
  const total = Math.floor(ms / 1000)
  return total < 60 ? `${total} s` : `${Math.floor(total / 60)} min ${total % 60} s`
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit', second: '2-digit' })
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}
