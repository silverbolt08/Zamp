import cytoscape from 'cytoscape'
import { useEffect, useMemo, useRef, useState } from 'react'
import { ApiError, api } from '../api/client'
import type { CheckResult, CheckStatus, GraphIdentifierLabel, GraphNode, GraphVendorStatus, RunGraph } from '../api/types'
import { ICON_PATHS } from '../lib/iconPaths'
import { CHECK_STATUS_LABEL, plainText } from '../lib/runText'
import { CheckRow } from './CheckRow'
import type { IconKind } from './StatusIcon'
import { StatusIcon } from './StatusIcon'

// The "Links to other vendors" picture: this vendor in the centre, its identifiers on the
// middle ring, vendors that share any of them on the outer ring. The layout is fixed
// (concentric, no animation, no physics, no dragging or panning) so it stays still while the
// presenter talks over it. The canvas is decorative for assistive tech (aria-hidden); the
// summary sentence and the path list under it carry the same meaning as text.

const IDENTIFIER_TEXT: Record<GraphIdentifierLabel, string> = {
  BankAccount: 'Bank account',
  PAN: 'PAN',
  GSTIN: 'GSTIN',
  Signatory: 'Signatory',
  Phone: 'Phone',
  Address: 'Address',
  EmailDomain: 'Email domain',
}
const IDENTIFIER_ORDER = Object.keys(IDENTIFIER_TEXT) as GraphIdentifierLabel[]

type VendorTone = 'rejected' | 'approved' | 'pending'

const VENDOR_STATUS: Record<GraphVendorStatus, { label: string; icon: IconKind; tone: VendorTone }> = {
  REJECTED: { label: 'Rejected', icon: 'fail', tone: 'rejected' },
  APPROVED: { label: 'Approved', icon: 'pass', tone: 'approved' },
  UNDER_REVIEW: { label: 'Under review', icon: 'clock', tone: 'pending' },
  PENDING_VENDOR: { label: 'Waiting for the vendor', icon: 'clock', tone: 'pending' },
  PENDING_STAFF: { label: 'Waiting for staff', icon: 'clock', tone: 'pending' },
}

function vendorStatus(n: GraphNode) {
  return n.status ? VENDOR_STATUS[n.status] : { label: 'Status unknown', icon: 'not_run' as IconKind, tone: 'pending' as VendorTone }
}

function identifierText(n: GraphNode): string {
  return IDENTIFIER_TEXT[n.label as GraphIdentifierLabel] ?? n.label
}

// ---------------------------------------------------------------------------------------
// Model: what the graph response means, matched to the stage's checks.

interface Link {
  identifier: GraphNode
  other: GraphNode
  /** The path without its first vendor: "Bank account ****4417 ← Apex Global Traders (REJECTED)". */
  tail: string
  check: CheckResult | null
  status: CheckStatus
}

interface PathRow {
  text: string
  check: CheckResult | null
  status: CheckStatus
}

interface Model {
  subject: GraphNode | null
  /** Identifiers in ring order: shared ones first (worst first), then the rest. */
  identifiers: GraphNode[]
  /** Other vendors in ring order, following the identifiers they share. */
  others: GraphNode[]
  /** Worst link status per shared identifier (an identifier used by two or more vendors). */
  shared: Map<string, CheckStatus>
  links: Link[]
  rows: PathRow[]
  /** Stage checks that are not one of the paths (no links, graph unavailable, …). */
  rest: CheckResult[]
}

const RANK: Record<CheckStatus, number> = { fail: 0, warn: 1, pass: 2 }

const tailOf = (s: string) => {
  const at = s.indexOf(' → ')
  return at < 0 ? s : s.slice(at + 3)
}
const withoutStatus = (s: string) => s.replace(/ \([A-Z_]+\)$/, '')

/** The backend's rule, for a link whose check is not in hand (it always should be). */
function ruleStatus(identifier: GraphNode, other: GraphNode): CheckStatus {
  const strong = identifier.label === 'BankAccount' || identifier.label === 'PAN'
  if (strong && other.status === 'REJECTED') return 'fail'
  if (strong || identifier.label === 'GSTIN' || identifier.label === 'Signatory' || identifier.label === 'Phone') return 'warn'
  return 'pass'
}

function buildModel(g: RunGraph, checks: CheckResult[]): Model {
  const byId = new Map(g.nodes.map((n) => [n.id, n]))
  // The backend lists the run's own vendor first.
  const subject = g.nodes.find((n) => n.kind === 'vendor') ?? null

  const vendorsOf = new Map<string, string[]>()
  for (const e of g.edges) {
    const a = byId.get(e.source)
    const b = byId.get(e.target)
    if (!a || !b || a.kind === b.kind) continue
    const [vendor, ident] = a.kind === 'vendor' ? [a, b] : [b, a]
    const list = vendorsOf.get(ident.id) ?? []
    if (!list.includes(vendor.id)) list.push(vendor.id)
    vendorsOf.set(ident.id, list)
  }

  const findCheck = (tail: string) =>
    checks.find((c) => tailOf(c.summary) === tail) ??
    checks.find((c) => withoutStatus(tailOf(c.summary)) === withoutStatus(tail)) ??
    null

  const links: Link[] = []
  const shared = new Map<string, CheckStatus>()
  for (const ident of g.nodes) {
    if (ident.kind !== 'identifier') continue
    const vendors = vendorsOf.get(ident.id) ?? []
    if (vendors.length < 2) continue
    let worst: CheckStatus = 'pass'
    for (const vid of vendors) {
      const other = byId.get(vid)
      if (!other || vid === subject?.id) continue
      const tail = `${identifierText(ident)} ${ident.display} ← ${other.display} (${other.status ?? 'UNKNOWN'})`
      const check = findCheck(tail)
      const status = check?.status ?? ruleStatus(ident, other)
      links.push({ identifier: ident, other, tail, check, status })
      if (RANK[status] < RANK[worst]) worst = status
    }
    shared.set(ident.id, worst)
  }

  const typeRank = (n: GraphNode) => IDENTIFIER_ORDER.indexOf(n.label as GraphIdentifierLabel)
  const identifiers = g.nodes
    .filter((n) => n.kind === 'identifier')
    .sort((a, b) => {
      const sa = shared.get(a.id)
      const sb = shared.get(b.id)
      if (!!sa !== !!sb) return sa ? -1 : 1
      if (sa && sb && sa !== sb) return RANK[sa] - RANK[sb]
      return typeRank(a) - typeRank(b) || a.display.localeCompare(b.display)
    })

  const firstShared = (v: GraphNode) => {
    const i = identifiers.findIndex((n) => (vendorsOf.get(n.id) ?? []).includes(v.id))
    return i < 0 ? identifiers.length : i
  }
  const others = g.nodes
    .filter((n) => n.kind === 'vendor' && n.id !== subject?.id)
    .sort((a, b) => firstShared(a) - firstShared(b) || a.display.localeCompare(b.display))

  const used = new Set<CheckResult>()
  const rows = g.paths.map((text) => {
    const tail = tailOf(text)
    const link = links.find((l) => l.tail === tail)
    const check = link?.check ?? findCheck(tail)
    if (check) used.add(check)
    return { text, check, status: check?.status ?? link?.status ?? 'warn' }
  })
  const rest = checks.filter((c) => !used.has(c))

  return { subject, identifiers, others, shared, links, rows, rest }
}

function plural(n: number, one: string, many: string) {
  return `${n} ${n === 1 ? one : many}`
}

function summarise(m: Model): string {
  if (m.shared.size === 0) return 'No other vendor shares this vendor’s identifiers'
  const others = m.others.filter((o) => m.links.some((l) => l.other.id === o.id))
  const rejected = others.filter((o) => o.status === 'REJECTED').length
  let s = `Shares ${plural(m.shared.size, 'identifier', 'identifiers')} with ${plural(others.length, 'other vendor', 'other vendors')}`
  if (rejected > 0) {
    s +=
      others.length === 1
        ? ', which was rejected'
        : rejected === others.length
          ? ', all of which were rejected'
          : `, ${rejected} of which ${rejected === 1 ? 'was' : 'were'} rejected`
  }
  return s
}

/** The words for the box under the canvas when a node is picked. */
function describe(m: Model, id: string): string {
  if (m.subject?.id === id) {
    const status = m.subject.status ? ` Status in the graph: ${vendorStatus(m.subject).label.toLowerCase()}.` : ''
    return `${m.subject.display} — this vendor.${status}`
  }
  const ident = m.identifiers.find((n) => n.id === id)
  if (ident) {
    const linked = m.links.filter((l) => l.identifier.id === id)
    const head = `${identifierText(ident)} ${ident.display}`
    if (linked.length === 0) return `${head} — used only by this vendor.`
    const who = linked.map((l) => `${l.other.display} (${vendorStatus(l.other).label.toLowerCase()})`).join(', ')
    return `${head} — also used by ${who}.`
  }
  const other = m.others.find((n) => n.id === id)
  if (other) {
    const what = m.links.filter((l) => l.other.id === id).map((l) => `${identifierText(l.identifier).toLowerCase()} ${l.identifier.display}`)
    return `${other.display} — ${vendorStatus(other).label}. Shares ${what.join(' and ') || 'an identifier'} with this vendor.`
  }
  return ''
}

// ---------------------------------------------------------------------------------------
// Cytoscape: elements and style, coloured from the design tokens at runtime.

type Tokens = Record<
  | 'page' | 'ink' | 'inkMuted' | 'line' | 'lineStrong' | 'brand' | 'pass' | 'passSoft' | 'warn' | 'warnSoft' | 'fail'
  | 'failSoft' | 'approved' | 'approvedSoft' | 'pending' | 'pendingSoft' | 'rejected' | 'rejectedSoft',
  string
>

function readTokens(): Tokens {
  const css = getComputedStyle(document.documentElement)
  const v = (name: string) => css.getPropertyValue(name).trim()
  return {
    page: v('--page'),
    ink: v('--ink'),
    inkMuted: v('--ink-muted'),
    line: v('--line'),
    lineStrong: v('--line-strong'),
    brand: v('--brand'),
    pass: v('--pass'),
    passSoft: v('--pass-soft'),
    warn: v('--warn'),
    warnSoft: v('--warn-soft'),
    fail: v('--fail'),
    failSoft: v('--fail-soft'),
    approved: v('--approved'),
    approvedSoft: v('--approved-soft'),
    pending: v('--pending'),
    pendingSoft: v('--pending-soft'),
    rejected: v('--rejected'),
    rejectedSoft: v('--rejected-soft'),
  }
}

/** A status glyph as an image for inside a node. */
function glyph(kind: Exclude<IconKind, 'running' | 'waiting'>, color: string): string {
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" width="40" height="40">` +
    `<path d="${ICON_PATHS[kind]}" fill="none" stroke="${color}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`
}

/** Long addresses are cut on the canvas only; the full text is in the box and the list. */
function clip(s: string, max = 44): string {
  return s.length <= max ? s : `${s.slice(0, max - 1).trimEnd()}…`
}

/** `narrow`: values are clipped shorter, so a phone-width canvas stays legible. */
function elements(m: Model, t: Tokens, narrow: boolean): cytoscape.ElementDefinition[] {
  const out: cytoscape.ElementDefinition[] = []
  const tone = { fail: t.fail, warn: t.warn, pass: t.ink } as const
  const soft = { fail: t.failSoft, warn: t.warnSoft, pass: t.page } as const
  if (m.subject) {
    // The node stays neutral (one red vendor, not two); a decided status is written under it.
    const decided =
      m.subject.status === 'REJECTED' || m.subject.status === 'APPROVED'
        ? `${narrow ? '\n' : ' · '}${vendorStatus(m.subject).label}`
        : ''
    out.push({ data: { id: m.subject.id, caption: `${m.subject.display}\nThis vendor${decided}`, role: 'subject', level: 3 } })
  }
  m.identifiers.forEach((n, i) => {
    const s = m.shared.get(n.id)
    out.push({
      data: {
        id: n.id,
        caption: `${identifierText(n)}\n${clip(n.display, narrow ? 24 : 44)}`,
        role: s ? 'shared' : 'ident',
        level: 2.4 - i * 0.001,
        ...(s && { fg: tone[s], bg: soft[s] }),
      },
    })
  })
  m.others.forEach((n, i) => {
    const st = vendorStatus(n)
    const fg = { rejected: t.rejected, approved: t.approved, pending: t.pending }[st.tone]
    const bg = { rejected: t.rejectedSoft, approved: t.approvedSoft, pending: t.pendingSoft }[st.tone]
    out.push({
      data: {
        id: n.id,
        caption: `${n.display}\n${st.label}`,
        role: 'vendor',
        level: 1 - i * 0.001,
        fg,
        bg,
        icon: st.icon === 'running' || st.icon === 'waiting' ? 'none' : glyph(st.icon, fg),
      },
    })
  })
  for (const n of m.identifiers) {
    const s = m.shared.get(n.id)
    if (m.subject) {
      out.push({
        data: { id: `e:${m.subject.id}|${n.id}`, source: m.subject.id, target: n.id, ...(s && { strong: 1, fg: tone[s] }) },
      })
    }
  }
  for (const l of m.links) {
    const id = `e:${l.other.id}|${l.identifier.id}`
    out.push({ data: { id, source: l.other.id, target: l.identifier.id, strong: 1, fg: tone[l.status] } })
  }
  return out
}

function stylesheet(t: Tokens, font: string, narrow: boolean): cytoscape.StylesheetJson {
  return [
    {
      selector: 'core',
      style: { 'active-bg-opacity': 0, 'selection-box-opacity': 0 } as cytoscape.Css.Core,
    },
    {
      selector: 'node',
      style: {
        label: 'data(caption)',
        'font-family': font,
        'font-size': narrow ? 14 : 13,
        'line-height': 1.3,
        color: t.ink,
        'text-valign': 'bottom',
        'text-halign': 'center',
        'text-margin-y': 7,
        'text-wrap': 'wrap',
        'text-max-width': narrow ? '112px' : '150px',
        'text-background-color': t.page,
        'text-background-opacity': 0.92,
        'text-background-padding': '2px',
        'text-background-shape': 'roundrectangle',
        'overlay-opacity': 0,
        // Labels take taps too, so a small dot has a usable target.
        'text-events': 'yes',
        'border-style': 'solid',
      },
    },
    {
      selector: 'node[role = "subject"]',
      style: {
        shape: 'round-rectangle',
        width: 44,
        height: 44,
        'background-color': t.ink,
        'border-width': 0,
        'font-size': narrow ? 15 : 14,
        'font-weight': 'bold',
        'text-max-width': narrow ? '150px' : '190px',
      },
    },
    {
      selector: 'node[role = "vendor"]',
      style: {
        shape: 'round-rectangle',
        width: 40,
        height: 40,
        'background-color': 'data(bg)',
        'border-width': 3,
        'border-color': 'data(fg)',
        'background-image': 'data(icon)',
        'background-width': '70%',
        'background-height': '70%',
        color: 'data(fg)',
        'font-size': narrow ? 15 : 14,
        'font-weight': 'bold',
        'text-max-width': narrow ? '150px' : '190px',
      },
    },
    {
      selector: 'node[role = "shared"]',
      style: {
        shape: 'ellipse',
        width: 26,
        height: 26,
        'background-color': 'data(bg)',
        'border-width': 4,
        'border-color': 'data(fg)',
        color: 'data(fg)',
        'font-weight': 'bold',
      },
    },
    {
      selector: 'node[role = "ident"]',
      style: {
        shape: 'ellipse',
        width: 14,
        height: 14,
        'background-color': t.page,
        'border-width': 2,
        'border-color': t.lineStrong,
        color: t.inkMuted,
        'font-size': narrow ? 13 : 12,
      },
    },
    {
      selector: 'node[?picked]',
      style: {
        'underlay-color': t.brand,
        'underlay-opacity': 0.16,
        'underlay-padding': 9,
        'underlay-shape': 'ellipse',
      },
    },
    {
      selector: 'edge',
      style: {
        width: 1.5,
        'line-color': t.line,
        'curve-style': 'straight',
        'overlay-opacity': 0,
      },
    },
    {
      selector: 'edge[?strong]',
      style: { width: 4, 'line-color': 'data(fg)' },
    },
  ]
}

const PADDING = 16
/** Below this canvas width (px) the shared links go below the vendor instead of to its right. */
const NARROW = 520

function GraphCanvas({ model, picked, onPick }: { model: Model; picked: string | null; onPick: (id: string | null) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)

  useEffect(() => {
    const el = box.current
    if (!el) return
    let cancelled = false
    // Wait for the web font so the canvas draws labels in the same face as the page.
    void document.fonts.ready.then(() => {
      if (cancelled) return
      const t = readTokens()
      // Wide panels put the shared links to the right of the vendor; narrow ones below it.
      const narrow = el.clientWidth < NARROW
      const cy = cytoscape({
        container: el,
        elements: elements(model, t, narrow),
        style: stylesheet(t, getComputedStyle(document.body).fontFamily, narrow),
        layout: {
          name: 'concentric',
          concentric: (n: cytoscape.NodeSingular) => Number(n.data('level')),
          levelWidth: () => 0.5,
          startAngle: narrow ? Math.PI / 2 : 0,
          minNodeSpacing: narrow ? 80 : 76,
          animate: false,
          fit: true,
          padding: PADDING,
        } as cytoscape.ConcentricLayoutOptions,
        userPanningEnabled: false,
        userZoomingEnabled: false,
        boxSelectionEnabled: false,
        autoungrabify: true,
        autounselectify: true,
      })
      cy.on('tap', 'node', (e) => onPick(e.target.id()))
      cy.on('tap', (e) => {
        if (e.target === cy) onPick(null)
      })
      cy.on('mouseover', 'node', () => (el.style.cursor = 'pointer'))
      cy.on('mouseout', 'node', () => (el.style.cursor = ''))
      cyRef.current = cy
    })
    // Keep the picture fitted when the panel changes width; nodes keep their positions.
    const ro = new ResizeObserver(() => {
      const cy = cyRef.current
      if (!cy) return
      cy.resize()
      cy.fit(undefined, PADDING)
    })
    ro.observe(el)
    return () => {
      cancelled = true
      ro.disconnect()
      cyRef.current?.destroy()
      cyRef.current = null
    }
    // Rebuilt only when the model changes; the onPick captured here is the one for this model.
  }, [model]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    cy.nodes().forEach((n) => {
      n.data('picked', n.id() === picked ? 1 : undefined)
    })
  }, [picked])

  // Taller on phones, where the links are drawn below the vendor.
  return <div ref={box} aria-hidden="true" className="h-[480px] w-full sm:h-[420px]" />
}

// ---------------------------------------------------------------------------------------
// The panel.

type Load =
  | { state: 'loading' }
  | { state: 'ready'; graph: RunGraph }
  | { state: 'unavailable' }
  | { state: 'error' }

const STATUS_TONE: Record<CheckStatus, string> = { pass: 'text-pass', warn: 'text-warn', fail: 'text-fail' }

function PathItem({ row, onOpenCheck }: { row: PathRow; onOpenCheck: (c: CheckResult) => void }) {
  if (row.check) return <CheckRow check={{ ...row.check, summary: row.text }} onOpen={() => onOpenCheck(row.check!)} />
  return (
    <li className="grid grid-cols-[1.25rem_minmax(0,1fr)] items-start gap-x-3 px-3 py-2.5">
      <span className={`mt-0.5 ${STATUS_TONE[row.status]}`}>
        <StatusIcon kind={row.status} />
      </span>
      <span>
        <span className="block">{plainText(row.text)}</span>
        <span className={`block text-sm font-semibold ${STATUS_TONE[row.status]}`}>{CHECK_STATUS_LABEL[row.status]}</span>
      </span>
    </li>
  )
}

function CheckList({ checks, onOpenCheck }: { checks: CheckResult[]; onOpenCheck: (c: CheckResult) => void }) {
  if (checks.length === 0) return null
  return (
    <ul className="mt-3 divide-y divide-line border-y border-line">
      {checks.map((c) => (
        <CheckRow key={c.check_id} check={c} onOpen={onOpenCheck} />
      ))}
    </ul>
  )
}

/** Shown in the stage while it is still looking for links. */
export function GraphPlaceholder() {
  return (
    <p className="mt-2 border border-dashed border-line-strong px-4 py-3 text-ink-muted">
      Looking for other vendors that use the same bank account, PAN, GSTIN, phone, address, signatory or e-mail
      domain…
    </p>
  )
}

/**
 * The relationship graph for one run, with its paths as sentences. Fetched once when mounted
 * (the stage remounts it with a new key each time the graph stage finishes).
 */
export function GraphPanel({
  runId,
  checks,
  onOpenCheck,
}: {
  runId: string
  checks: CheckResult[]
  onOpenCheck: (c: CheckResult) => void
}) {
  const [load, setLoad] = useState<Load>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)
  // A pick belongs to one model: when the canvas is rebuilt for a new model, the pick (and
  // the info box) clear with it instead of describing a node that is no longer highlighted.
  const [pick, setPick] = useState<{ model: Model; id: string } | null>(null)

  useEffect(() => {
    const ctl = new AbortController()
    api
      .get<RunGraph>(`/api/runs/${encodeURIComponent(runId)}/graph`, ctl.signal)
      .then((graph) => setLoad({ state: 'ready', graph }))
      .catch((e) => {
        if (ctl.signal.aborted) return
        setLoad(e instanceof ApiError && e.status === 503 ? { state: 'unavailable' } : { state: 'error' })
      })
    return () => ctl.abort()
  }, [runId, attempt])

  const graph = load.state === 'ready' ? load.graph : null
  // The stage's checks array is re-created on every run event; key the model on what the
  // checks say so the canvas is rebuilt only when a check result actually changes.
  const checksKey = JSON.stringify(checks.map((c) => [c.check_id, c.status, c.summary]))
  const stableChecks = useMemo(() => checks, [checksKey]) // eslint-disable-line react-hooks/exhaustive-deps
  const model = useMemo(() => (graph ? buildModel(graph, stableChecks) : null), [graph, stableChecks])

  if (load.state === 'loading') {
    return (
      <div className="mt-3">
        <p className="flex h-[120px] items-center justify-center border border-line text-ink-muted">
          Loading the relationship graph…
        </p>
        <CheckList checks={checks} onOpenCheck={onOpenCheck} />
      </div>
    )
  }

  if (load.state === 'unavailable' || load.state === 'error') {
    return (
      <div className="mt-3">
        {load.state === 'unavailable' ? (
          <p role="status" className="flex items-start gap-2 border-l-4 border-warn bg-warn-soft px-3 py-2 font-semibold">
            <span className="mt-0.5 text-warn">
              <StatusIcon kind="warn" />
            </span>
            Relationship graph is unavailable right now — staff will verify links
          </p>
        ) : (
          <p role="status" className="flex flex-wrap items-center gap-x-3 text-ink-muted">
            Couldn’t load the relationship graph.
            <button
              type="button"
              onClick={() => {
                setLoad({ state: 'loading' })
                setAttempt((a) => a + 1)
              }}
              className="font-semibold text-brand underline"
            >
              Try again
            </button>
          </p>
        )}
        <CheckList checks={checks} onOpenCheck={onOpenCheck} />
      </div>
    )
  }

  if (!model || !model.subject) {
    const noIdentity = checks.find((c) => c.check_id === 'graph.no_identity')
    return (
      <div className="mt-3">
        <p className="border border-line px-4 py-3 text-ink-muted">
          {noIdentity ? plainText(noIdentity.summary) : 'This vendor is not in the relationship graph yet.'}
        </p>
        <CheckList checks={checks} onOpenCheck={onOpenCheck} />
      </div>
    )
  }

  const worst = model.rows.reduce<CheckStatus>((w, r) => (RANK[r.status] < RANK[w] ? r.status : w), 'pass')
  const linked = model.shared.size > 0
  const picked = pick?.model === model ? pick.id : null
  const info = picked ? describe(model, picked) : ''

  return (
    <div className="mt-3">
      <p className="flex items-start gap-2 text-lg font-bold">
        <span className={`mt-1 ${STATUS_TONE[linked ? worst : 'pass']}`}>
          <StatusIcon kind={linked ? worst : 'pass'} />
        </span>
        {summarise(model)}.
      </p>

      <div className="relative mt-3 -ml-12 border border-line bg-page sm:ml-0">
        <GraphCanvas model={model} picked={picked} onPick={(id) => setPick(id ? { model, id } : null)} />
        <p aria-live="polite" className="min-h-[3.25rem] border-t border-line bg-ground px-3 py-2 text-sm">
          {info || (
            <span className="text-ink-muted">
              Squares are vendors, dots are the identifiers they use; a line means “uses”. Select one to see its
              details.
            </span>
          )}
        </p>
      </div>

      {model.rows.length > 0 && (
        <>
          <h3 className="mt-5 font-bold">How they are linked</h3>
          <ul className="mt-1 divide-y divide-line border-y border-line">
            {model.rows.map((r) => (
              <PathItem key={r.text} row={r} onOpenCheck={onOpenCheck} />
            ))}
          </ul>
        </>
      )}
      <CheckList checks={model.rest} onOpenCheck={onOpenCheck} />
    </div>
  )
}
