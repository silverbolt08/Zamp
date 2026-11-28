import { useState } from 'react'
import type { DocumentMeta } from '../api/types'
import { docTypeLabel, formatSize } from '../lib/runText'

function documentUrl(runId: string, docId: string) {
  return `/api/runs/${encodeURIComponent(runId)}/documents/${encodeURIComponent(docId)}`
}

/**
 * The original file a check relied on: PDFs in a frame, images as images, anything else as a
 * download. When a check used more than one document, a row of buttons switches between them.
 */
export function DocumentViewer({ runId, documents }: { runId: string; documents: DocumentMeta[] }) {
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const doc = documents.find((d) => d.id === selectedId) ?? documents[0]

  if (!doc) {
    return (
      <div className="flex h-full min-h-48 items-center justify-center border border-line bg-ground p-6 text-center text-ink-muted">
        This check compares details the vendor entered, so there is no document to show.
      </div>
    )
  }

  const url = documentUrl(runId, doc.id)
  const isPdf = doc.mime === 'application/pdf'
  const isImage = doc.mime.startsWith('image/')

  return (
    <div className="flex h-full min-h-0 flex-col">
      {documents.length > 1 && (
        <div role="group" aria-label="Documents used by this check" className="mb-3 flex flex-wrap gap-2">
          {documents.map((d) => (
            <button
              key={d.id}
              type="button"
              aria-pressed={d.id === doc.id}
              onClick={() => setSelectedId(d.id)}
              className={`border px-3 py-1 text-sm font-semibold ${
                d.id === doc.id ? 'border-ink bg-ink text-page' : 'border-line-strong bg-page text-ink hover:bg-ground'
              }`}
            >
              {docTypeLabel(d.doc_type)}
            </button>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border border-b-0 border-line bg-ground px-3 py-2">
        <p className="min-w-0 break-all">
          <span className="font-semibold">{doc.filename}</span>
          <span className="text-sm text-ink-muted">
            {' '}
            · {docTypeLabel(doc.doc_type)} · {formatSize(doc.size_bytes)}
          </span>
        </p>
        <a href={url} target="_blank" rel="noreferrer" className="text-sm font-semibold text-brand underline">
          Open in a new tab
        </a>
      </div>

      <div className="min-h-[24rem] flex-1 border border-line bg-ground">
        {isPdf ? (
          <iframe key={doc.id} src={`${url}#view=FitH&navpanes=0`} title={`${doc.filename} (original document)`} className="size-full bg-page" />
        ) : isImage ? (
          <div className="flex size-full items-start justify-center overflow-auto p-3">
            <img src={url} alt={`${docTypeLabel(doc.doc_type)} as uploaded: ${doc.filename}`} className="max-w-full" />
          </div>
        ) : (
          <p className="p-6">
            This file type cannot be previewed.{' '}
            <a href={url} download={doc.filename} className="font-semibold text-brand underline">
              Download {doc.filename}
            </a>
          </p>
        )}
      </div>
    </div>
  )
}
