import type { ReactNode } from 'react'

export function PageHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="max-w-2xl">
      <h1 className="text-4xl leading-[1.1] font-bold sm:text-5xl">{title}</h1>
      {children && <p className="mt-4 text-lg text-ink-muted">{children}</p>}
    </div>
  )
}
