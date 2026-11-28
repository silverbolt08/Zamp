import type { IconKind } from '../components/StatusIcon'

/** The glyphs' SVG paths (20 x 20 box, stroked), also used to draw them inside graph nodes. */
export const ICON_PATHS: Record<Exclude<IconKind, 'running' | 'waiting'>, string> = {
  pass: 'M5 10.5l3.2 3.2L15 6.8',
  warn: 'M10 5v6.5M10 14.6v.4',
  fail: 'M6.2 6.2l7.6 7.6M13.8 6.2l-7.6 7.6',
  clock: 'M10 5.5V10l3 2M10 3.5a6.5 6.5 0 1 1 0 13a6.5 6.5 0 0 1 0-13z',
  not_run: 'M6 10h8',
  // A replay arrow: an AI reading recorded earlier and played back (demo cache).
  recorded: 'M4.6 7.4A6 6 0 1 1 4 10M4.3 3.8v3.8h3.8',
}
