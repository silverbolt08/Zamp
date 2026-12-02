import { useId, useState } from 'react'

export const MAX_FILES = 10
export const MAX_FILE_BYTES = 10 * 1024 * 1024
const ACCEPT_TYPES = ['application/pdf', 'image/png', 'image/jpeg']
const ACCEPT_EXT = /\.(pdf|png|jpe?g)$/i

function formatSize(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/** Light client-side check; the server is the authority. Returns a message or null. */
export function fileProblem(file: File): string | null {
  if (!ACCEPT_TYPES.includes(file.type) && !ACCEPT_EXT.test(file.name)) {
    return 'Only PDF, PNG or JPEG files are accepted.'
  }
  if (file.size > MAX_FILE_BYTES) {
    return `This file is ${formatSize(file.size)}; the limit is 10 MB per file.`
  }
  return null
}

interface Props {
  files: File[]
  onChange: (files: File[]) => void
  /** Server message about a specific file, shown beside it (keyed by file name). */
  serverErrors?: Record<string, string>
  disabled?: boolean
  describedBy?: string
}

export function DocumentDrop({ files, onChange, serverErrors = {}, disabled, describedBy }: Props) {
  const inputId = useId()
  const hintId = useId()
  const [dragging, setDragging] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  function add(incoming: FileList | File[]) {
    const next = [...files]
    const skipped: string[] = []
    for (const f of Array.from(incoming)) {
      if (next.length >= MAX_FILES) {
        skipped.push(`${f.name}: at most ${MAX_FILES} files can be uploaded.`)
        continue
      }
      if (next.some((x) => x.name === f.name && x.size === f.size)) continue
      next.push(f)
    }
    setNotice(skipped.length ? skipped.join(' ') : null)
    onChange(next)
  }

  function remove(index: number) {
    setNotice(null)
    onChange(files.filter((_, i) => i !== index))
  }

  return (
    <div>
      <label
        htmlFor={inputId}
        onDragOver={(e) => {
          e.preventDefault()
          if (!disabled) setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          if (!disabled) add(e.dataTransfer.files)
        }}
        className={`block cursor-pointer rounded-lg border-2 border-dashed px-5 py-8 text-center has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus ${
          dragging ? 'border-brand bg-ground' : 'border-line-strong bg-page'
        } ${disabled ? 'cursor-not-allowed opacity-60' : ''}`}
      >
        <span className="block font-semibold">Drop files here, or choose them from your computer</span>
        <span id={hintId} className="mt-1 block text-sm text-ink-muted">
          PDF, PNG or JPEG. Up to {MAX_FILES} files, 10 MB each.
        </span>
        <span className="mt-3 inline-block border border-ink px-3 py-1.5 text-sm font-semibold">
          Choose files
        </span>
        <input
          id={inputId}
          type="file"
          multiple
          disabled={disabled}
          accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
          aria-describedby={[hintId, describedBy].filter(Boolean).join(' ')}
          className="sr-only"
          onChange={(e) => {
            if (e.target.files) add(e.target.files)
            e.target.value = ''
          }}
        />
      </label>

      {notice && (
        <p role="alert" className="mt-2 text-sm font-semibold text-fail">
          {notice}
        </p>
      )}

      {files.length > 0 && (
        <ul className="mt-4 divide-y divide-line border-y border-line" aria-label="Chosen documents">
          {files.map((f, i) => {
            const problem = fileProblem(f) ?? serverErrors[f.name] ?? null
            return (
              <li key={`${f.name}-${f.size}`} className="py-3">
                <div className="flex items-center justify-between gap-4">
                  <span className="min-w-0 break-words">
                    {f.name} <span className="text-ink-muted">({formatSize(f.size)})</span>
                  </span>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => remove(i)}
                    aria-label={`Remove ${f.name}`}
                    className="shrink-0 font-semibold text-brand underline underline-offset-2 disabled:opacity-60"
                  >
                    Remove
                  </button>
                </div>
                {problem && (
                  <p className="mt-1 flex gap-2 text-sm font-semibold text-fail">
                    <span aria-hidden="true">✕</span>
                    <span>{problem}</span>
                  </p>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
