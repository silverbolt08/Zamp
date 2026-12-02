import type { ReactNode } from 'react'
import type { RunDetail } from '../api/types'
import { formatDateTime } from '../lib/runText'

function str(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v.trim() : null
}

/** Last four digits only: the full account number never needs to be on screen here. */
function maskAccount(v: string | null): string | null {
  if (!v) return null
  const digits = v.replace(/\s/g, '')
  return digits.length <= 4 ? digits : `•••• ${digits.slice(-4)}`
}

/**
 * The vendor's identity at the top of a run, set like the magnetic-ink line of a cheque: the
 * identifiers every check is about, on security-print paper.
 */
export function IdentityStrip({ detail, status }: { detail: RunDetail | null; status?: ReactNode }) {
  const sub = detail?.submission ?? {}
  const name = str(sub.company_name) ?? str(sub.legal_name) ?? 'Vendor check'
  const legal = str(sub.legal_name)
  const india = (str(sub.country) ?? 'IN').toUpperCase().startsWith('IN')
  const ids: [string, string | null][] = india
    ? [
        ['GSTIN', str(sub.gstin)],
        ['PAN', str(sub.pan)],
        ['IFSC', str(sub.ifsc)],
        ['Account', maskAccount(str(sub.bank_account))],
      ]
    : [
        ['VAT', str(sub.vat_number)],
        ['IBAN', maskAccount(str(sub.iban))],
      ]

  return (
    <header className="security-print -mx-4 border-y-2 border-ink px-4 pt-6 pb-5 sm:mx-0 sm:px-7 sm:pt-7">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0">
          {detail ? (
            <h1 className="text-4xl leading-[1.1] font-bold sm:text-5xl">{name}</h1>
          ) : (
            <>
              <h1 className="sr-only">Loading the vendor check</h1>
              <span aria-hidden="true" className="block h-11 w-72 max-w-full animate-pulse rounded-md bg-line/70 sm:h-12" />
              <span aria-hidden="true" className="mt-3 block h-4 w-96 max-w-full animate-pulse rounded bg-line/60" />
            </>
          )}
          {detail && (
            <p className="mt-2 text-ink-muted">
              {legal && legal !== name ? `${legal}. ` : ''}
              Submitted {formatDateTime(detail.created_at)}, {detail.documents.length}{' '}
              {detail.documents.length === 1 ? 'document' : 'documents'}
              {detail.scenario_id ? `, prepared case ${detail.scenario_id}` : ''}.
            </p>
          )}
        </div>
        {status}
      </div>
      {detail && (
        <dl className="mt-6 flex flex-wrap gap-x-10 gap-y-3 border-t border-dashed border-line-strong pt-4">
          {ids.map(([label, value]) => (
            <div key={label}>
              <dt className="text-sm text-ink-muted">{label}</dt>
              <dd className="micr text-lg text-ink">{value ?? 'not given'}</dd>
            </div>
          ))}
        </dl>
      )}
    </header>
  )
}
