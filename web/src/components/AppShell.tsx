import { Link, NavLink, Outlet } from 'react-router-dom'
import { BackendStatus } from './BackendStatus'

const NAV = [
  { to: '/', label: 'Submit', end: true },
  { to: '/dashboard', label: 'Dashboard', end: false },
]

function navClass({ isActive }: { isActive: boolean }) {
  // Transparent top border balances the 3px underline so link text centres on the wordmark.
  const base = 'inline-block border-y-[3px] border-transparent py-4 font-semibold'
  return isActive
    ? `${base} border-b-brand text-ink`
    : `${base} text-ink-muted hover:border-b-line hover:text-ink`
}

/** Staff layout: product name and navigation, page content, and the principle footer. */
export function AppShell() {
  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-10 focus:bg-page focus:px-3 focus:py-2"
      >
        Skip to main content
      </a>

      <header className="border-b border-line bg-page">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-10 px-4 sm:px-6">
          <Link to="/" className="py-4 text-lg font-extrabold tracking-tight text-ink">
            Vendor Trust Engine
          </Link>
          <nav aria-label="Main" className="flex-1">
            <ul className="flex gap-7">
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

      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 sm:px-6">
        <Outlet />
      </main>

      <footer className="border-t border-line bg-ground">
        <p className="mx-auto max-w-6xl px-4 py-6 font-semibold sm:px-6">
          AI reads documents and writes messages. Fixed rules make every decision.
        </p>
      </footer>
    </div>
  )
}
