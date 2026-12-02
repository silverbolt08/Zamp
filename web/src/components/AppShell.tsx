import { Link, NavLink, Outlet } from 'react-router-dom'
import { BackendStatus } from './BackendStatus'

const NAV = [
  { to: '/', label: 'New check', end: true },
  { to: '/dashboard', label: 'Dashboard', end: false },
]

function navClass({ isActive }: { isActive: boolean }) {
  const base = 'inline-block border-b-[3px] py-3 font-semibold whitespace-nowrap transition-colors sm:py-[1.125rem]'
  return isActive
    ? `${base} border-brand-soft text-page`
    : `${base} border-transparent text-page/75 hover:text-page`
}

/** The mark: a folded file corner, drawn once. */
function Mark() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className="size-6 shrink-0">
      <path d="M4 3h11l5 5v13H4z" fill="var(--brand-soft)" />
      <path d="M15 3v5h5" fill="var(--brand)" />
      <path d="M7.5 13.5l3 3 6-6.5" fill="none" stroke="var(--brand)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** Staff layout: product name and navigation, page content, and the principle footer. */
export function AppShell() {
  return (
    <div className="flex min-h-dvh flex-col bg-page">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-10 focus:bg-page focus:px-3 focus:py-2"
      >
        Skip to main content
      </a>

      <header className="bg-ink text-page [--focus:var(--brand-soft)]">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-10 px-4 sm:flex-nowrap sm:px-6">
          <Link to="/" className="flex w-full items-center gap-2.5 pt-4 pb-1 text-lg font-bold tracking-tight sm:w-auto sm:py-4">
            <Mark />
            Vendor Trust Engine
          </Link>
          <nav aria-label="Main" className="flex-1">
            <ul className="flex gap-6 sm:gap-7">
              {NAV.map((item) => (
                <li key={item.to}>
                  <NavLink to={item.to} end={item.end} className={navClass}>
                    {item.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
          <BackendStatus />
        </div>
      </header>

      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 sm:px-6 sm:py-12">
        <Outlet />
      </main>

      <footer className="security-print border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-wrap items-baseline justify-between gap-x-8 gap-y-2 px-4 py-7 sm:px-6">
          <p className="text-lg font-semibold">AI reads documents and writes messages. Fixed rules make every decision.</p>
          <p className="text-sm text-ink-muted">GST registry, UN and MHA watchlists checked from local copies.</p>
        </div>
      </footer>
    </div>
  )
}
