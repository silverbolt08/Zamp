import { Outlet } from 'react-router-dom'

/** Vendor-facing layout: no staff navigation and no system status. */
export function PortalShell() {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b border-line bg-page">
        <p className="mx-auto max-w-2xl px-4 py-4 text-lg font-extrabold tracking-tight sm:px-6">
          Vendor onboarding
        </p>
      </header>
      <main className="mx-auto w-full max-w-2xl flex-1 px-4 py-10 sm:px-6">
        <Outlet />
      </main>
    </div>
  )
}
