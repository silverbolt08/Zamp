import { Outlet } from 'react-router-dom'

/** Vendor-facing layout: no staff navigation and no system status. */
export function PortalShell() {
  return (
    <div className="flex min-h-dvh flex-col bg-page">
      <header className="security-print border-b-2 border-ink">
        <p className="mx-auto max-w-2xl px-4 py-5 text-lg font-bold tracking-tight sm:px-6">Vendor onboarding</p>
      </header>
      <main className="mx-auto w-full max-w-2xl flex-1 px-4 py-10 sm:px-6 sm:py-12">
        <Outlet />
      </main>
      <footer className="border-t border-line">
        <p className="mx-auto max-w-2xl px-4 py-6 text-sm text-ink-muted sm:px-6">
          This page only collects what we asked you for. Your link works until the date shown above.
        </p>
      </footer>
    </div>
  )
}
