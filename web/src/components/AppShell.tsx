import { type ReactNode, useEffect, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { BackendStatus } from './BackendStatus'

/** The mark: a shield with a check, drawn once. */
function Mark({ className = 'size-7' }: { className?: string }) {
  return (
    <svg viewBox="0 0 28 28" aria-hidden="true" className={`${className} shrink-0`}>
      <rect width="28" height="28" rx="7" fill="var(--brand)" />
      <path d="M14 6.5l6 2.4v4.6c0 4-2.6 6.8-6 8-3.4-1.2-6-4-6-8V8.9z" fill="none" stroke="#fff" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M11.2 14l2 2 3.8-4" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

const ICONS: Record<string, ReactNode> = {
  check: <path d="M10 4v12M4 10h12" strokeLinecap="round" />,
  dash: (
    <>
      <rect x="3" y="3" width="6" height="6" rx="1.5" />
      <rect x="11" y="3" width="6" height="6" rx="1.5" />
      <rect x="3" y="11" width="6" height="6" rx="1.5" />
      <rect x="11" y="11" width="6" height="6" rx="1.5" />
    </>
  ),
  pending: (
    <>
      <circle cx="10" cy="10" r="7" />
      <path d="M10 6.5V10l2.5 1.5" strokeLinecap="round" />
    </>
  ),
  eval: <path d="M4 15.5l4-4.5 3 2.5 5-7" strokeLinecap="round" strokeLinejoin="round" />,
}

interface Item {
  to: string
  label: string
  icon: keyof typeof ICONS
  active: (path: string, tab: string | null) => boolean
}

const NAV: Item[] = [
  { to: '/', label: 'New check', icon: 'check', active: (p) => p === '/' },
  { to: '/dashboard', label: 'Vendors', icon: 'dash', active: (p, t) => p === '/dashboard' && (!t || t === 'vendors' || t === 'insights') },
  { to: '/dashboard?tab=pending', label: 'Waiting', icon: 'pending', active: (p, t) => p === '/dashboard' && t === 'pending' },
  { to: '/dashboard?tab=evaluation', label: 'Evaluation', icon: 'eval', active: (p, t) => p === '/dashboard' && t === 'evaluation' },
]

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const { pathname, search } = useLocation()
  const tab = new URLSearchParams(search).get('tab')
  return (
    <ul className="space-y-0.5">
      {NAV.map((item) => {
        const on = item.active(pathname, tab) || (item.to === '/dashboard' && pathname.startsWith('/runs/'))
        return (
          <li key={item.to}>
            <Link
              to={item.to}
              onClick={onNavigate}
              aria-current={item.active(pathname, tab) ? 'page' : undefined}
              className={`flex items-center gap-3 rounded-lg px-3 py-2 text-[0.9375rem] font-medium transition-colors ${
                on ? 'bg-[rgb(255_255_255/0.08)] text-[#fff]' : 'text-nav-muted hover:bg-[rgb(255_255_255/0.04)] hover:text-nav-ink'
              }`}
            >
              <svg viewBox="0 0 20 20" aria-hidden="true" className="size-[18px]" fill="none" stroke="currentColor" strokeWidth="1.6">
                {ICONS[item.icon]}
              </svg>
              {item.label}
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

function Brand() {
  return (
    <Link to="/" className="flex items-center gap-2.5 text-[0.9375rem] font-semibold tracking-tight text-[#fff]">
      <Mark />
      Vendor Trust Engine
    </Link>
  )
}

/** Staff layout: a fixed dark sidebar (navigation and system status) and a light canvas. */
export function AppShell() {
  const [open, setOpen] = useState(false)
  const { pathname, search } = useLocation()
  useEffect(() => setOpen(false), [pathname, search])

  return (
    <div className="min-h-dvh bg-ground">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-page focus:px-3 focus:py-2"
      >
        Skip to main content
      </a>

      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 flex-col bg-nav lg:flex">
        <div className="px-5 pt-5 pb-6">
          <Brand />
        </div>
        <nav aria-label="Main" className="flex-1 px-3">
          <p className="mb-2 px-3 text-xs font-medium text-nav-muted">Workspace</p>
          <NavList />
        </nav>
        <div className="border-t border-nav-line px-5 py-4">
          <BackendStatus />
          <p className="mt-3 text-xs leading-relaxed text-nav-muted">
            AI reads documents and writes messages. Fixed rules make every decision.
          </p>
        </div>
      </aside>

      {/* Phone and tablet top bar */}
      <header className="sticky top-0 z-30 flex items-center justify-between bg-nav px-4 py-3 lg:hidden">
        <Brand />
        <button
          type="button"
          aria-expanded={open}
          aria-controls="mobile-nav"
          onClick={() => setOpen((v) => !v)}
          className="flex size-9 items-center justify-center text-nav-ink hover:bg-[rgb(255_255_255/0.06)]"
        >
          <span className="sr-only">{open ? 'Close menu' : 'Open menu'}</span>
          <svg viewBox="0 0 20 20" aria-hidden="true" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.8">
            {open ? <path d="M5 5l10 10M15 5L5 15" strokeLinecap="round" /> : <path d="M3.5 6h13M3.5 10h13M3.5 14h13" strokeLinecap="round" />}
          </svg>
        </button>
      </header>
      {open && (
        <nav id="mobile-nav" aria-label="Main" className="sticky top-[60px] z-20 border-t border-nav-line bg-nav px-3 pt-2 pb-4 lg:hidden">
          <NavList onNavigate={() => setOpen(false)} />
          <div className="mt-3 border-t border-nav-line px-3 pt-3">
            <BackendStatus />
          </div>
        </nav>
      )}

      <main id="main" className="lg:pl-60">
        <div className="mx-auto w-full max-w-[1180px] px-4 py-8 sm:px-8 lg:py-10">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
