// Status glyphs from DECISIONS.md: pass ✓, warn !, fail ×, pending clock, not run –.
// Always decorative (aria-hidden): the written label next to it carries the meaning.

import { ICON_PATHS } from '../lib/iconPaths'

export type IconKind = 'pass' | 'warn' | 'fail' | 'clock' | 'not_run' | 'waiting' | 'running' | 'recorded'

export function StatusIcon({ kind, className = 'size-5' }: { kind: IconKind; className?: string }) {
  if (kind === 'running') {
    return (
      <svg viewBox="0 0 20 20" aria-hidden="true" className={`${className} animate-spin`} fill="none">
        <circle cx="10" cy="10" r="6.5" stroke="currentColor" strokeOpacity="0.25" strokeWidth="2.2" />
        <path d="M10 3.5a6.5 6.5 0 0 1 6.5 6.5" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
      </svg>
    )
  }
  if (kind === 'waiting') {
    return (
      <svg viewBox="0 0 20 20" aria-hidden="true" className={className} fill="none">
        <circle cx="10" cy="10" r="2.2" fill="currentColor" />
      </svg>
    )
  }
  return (
    <svg
      viewBox="0 0 20 20"
      aria-hidden="true"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={ICON_PATHS[kind]} />
    </svg>
  )
}
