import type { ReactNode } from 'react'

export function PageHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="max-w-prose">
      <h1 className="text-3xl font-bold">{title}</h1>
      {children && <p className="mt-3 text-lg text-ink-muted">{children}</p>}
    </div>
  )
}
