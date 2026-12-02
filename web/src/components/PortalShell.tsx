import { Outlet } from 'react-router-dom'

/** Vendor-facing layout: no staff navigation and no system status. */
export function PortalShell() {
  return (
    <div className="flex min-h-dvh flex-col bg-ground">
      <header className="border-b border-line bg-page">
        <div className="mx-auto flex max-w-2xl items-center gap-2.5 px-4 py-4 sm:px-6">
          <svg viewBox="0 0 28 28" aria-hidden="true" className="size-6 shrink-0">
            <rect width="28" height="28" rx="7" fill="var(--brand)" />
            <path d="M14 6.5l6 2.4v4.6c0 4-2.6 6.8-6 8-3.4-1.2-6-4-6-8V8.9z" fill="none" stroke="#fff" strokeWidth="1.6" strokeLinejoin="round" />
            <path d="M11.2 14l2 2 3.8-4" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <p className="font-semibold tracking-tight">Vendor onboarding</p>
        </div>
      </header>
      <main className="mx-auto w-full max-w-2xl flex-1 px-4 py-10 sm:px-6 sm:py-12">
        <Outlet />
      </main>
      <footer>
        <p className="mx-auto max-w-2xl px-4 py-6 text-xs text-ink-muted sm:px-6">
          This page only collects what we asked you for. Your link works until the date shown above.
        </p>
      </footer>
    </div>
  )
}
