// Status glyphs from DECISIONS.md: pass ✓, warn !, fail ×, pending clock, not run –.
// Always decorative (aria-hidden): the written label next to it carries the meaning.

export type IconKind = 'pass' | 'warn' | 'fail' | 'clock' | 'not_run' | 'waiting' | 'running'

const PATHS: Record<Exclude<IconKind, 'running' | 'waiting'>, string> = {
  pass: 'M5 10.5l3.2 3.2L15 6.8',
  warn: 'M10 5v6.5M10 14.6v.4',
  fail: 'M6.2 6.2l7.6 7.6M13.8 6.2l-7.6 7.6',
  clock: 'M10 5.5V10l3 2M10 3.5a6.5 6.5 0 1 1 0 13a6.5 6.5 0 0 1 0-13z',
  not_run: 'M6 10h8',
}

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
      <path d={PATHS[kind]} />
    </svg>
  )
}
