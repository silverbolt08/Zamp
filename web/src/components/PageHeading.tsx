import type { ReactNode } from 'react'

/** Page header: title, one line of context, and the page's main action on the right. */
export function PageHeading({ title, children, actions }: { title: string; children?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
      <div className="max-w-2xl">
        <h1 className="text-[1.75rem] leading-tight font-semibold">{title}</h1>
        {children && <p className="mt-1.5 text-ink-muted">{children}</p>}
      </div>
      {actions}
    </div>
  )
}
