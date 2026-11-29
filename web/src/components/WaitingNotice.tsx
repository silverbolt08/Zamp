import { useState } from 'react'
import type { RunDetail } from '../api/types'
import { formatDateTime } from '../lib/runText'
import { StatusIcon } from './StatusIcon'

function since(iso: string | null): string {
  if (!iso) return ''
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  const ago = mins < 1 ? 'just now' : mins < 60 ? `${mins} min ago` : `${Math.round(mins / 60)} h ago`
  return ` since ${formatDateTime(iso)} (${ago})`
}

/** Staff only: what the run is waiting for, and the vendor's portal link to pass on. */
export function WaitingNotice({ detail }: { detail: RunDetail }) {
  const [copied, setCopied] = useState<'yes' | 'failed' | null>(null)
  const forVendor = detail.status === 'PENDING_VENDOR'
  if (!forVendor && detail.status !== 'PENDING_STAFF') return null
  const link = detail.portal_url ?? null

  async function copy() {
    if (!link) return
    try {
      await navigator.clipboard.writeText(link)
      setCopied('yes')
    } catch {
      setCopied('failed')
    }
    window.setTimeout(() => setCopied(null), 2500)
  }

  return (
    <section aria-labelledby="waiting-title" className="border border-pending px-5 py-4">
      <h2 id="waiting-title" className="flex items-center gap-2 font-bold text-pending">
        <StatusIcon kind="clock" />
        {forVendor ? 'Waiting for the vendor' : 'Waiting for staff review'}
        <span className="font-normal text-ink-muted">{since(detail.pending_since)}</span>
      </h2>
      {forVendor ? (
        <>
          <p className="mt-1 text-ink-muted">
            The vendor was sent a secure link to upload what is missing. The checks continue on their own
            once they reply.
          </p>
          {link ? (
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <a href={link} target="_blank" rel="noreferrer" className="min-w-0 break-all font-semibold text-brand underline">
                Open the vendor’s link
              </a>
              <button
                type="button"
                onClick={copy}
                className="border border-ink px-3 py-1 text-sm font-semibold hover:bg-ground"
              >
                Copy link
              </button>
              <span role="status" className="text-sm font-semibold text-ink-muted">
                {copied === 'yes' ? 'Copied' : copied === 'failed' ? 'Could not copy — open the link instead' : ''}
              </span>
            </div>
          ) : (
            <p className="mt-2 text-sm text-ink-muted">No open link: it was used or has expired.</p>
          )}
          <p className="mt-2 text-sm text-ink-muted">Staff only: the vendor never sees this page.</p>
        </>
      ) : (
        <p className="mt-1 text-ink-muted">Review the flagged checks below, then approve or reject with a note.</p>
      )}
    </section>
  )
}
