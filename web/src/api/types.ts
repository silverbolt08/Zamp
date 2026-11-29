// Mirrors of the backend's response shapes. Later tasks extend these as the api grows;
// keep field names identical to the Pydantic models.

export type Stage =
  | 'intake'
  | 'extraction'
  | 'format'
  | 'consistency'
  | 'integrity'
  | 'sanctions'
  | 'graph'
  | 'decision'
  | 'communication'

export type RunStatus =
  | 'QUEUED'
  | 'RUNNING'
  | 'PENDING_VENDOR'
  | 'PENDING_STAFF'
  | 'APPROVED'
  | 'REJECTED'
  | 'INTERRUPTED'
  | 'ERROR'

export type Outcome = 'ok' | 'vendor_action' | 'staff_review' | 'hard_fail'

export type CheckStatus = 'pass' | 'warn' | 'fail'

export interface Evidence {
  document_id: string | null
  document_type: string | null
  field: string | null
  extracted_value: string | null
  reference_value: string | null
  confidence: number | null
}

export interface CheckResult {
  check_id: string
  stage: Stage
  outcome: Outcome
  status: CheckStatus
  issue_code: string | null
  severity: number
  summary: string
  vendor_text: string | null
  rule_text: string
  evidence: Evidence[]
  depends_on: string[]
  attempt: number
}

export interface Decision {
  status: 'APPROVED' | 'PENDING_VENDOR' | 'PENDING_STAFF' | 'REJECTED'
  reasons: string[]
  risk_score: number
  risk_breakdown: [string, number][]
}

export interface DocumentMeta {
  id: string
  filename: string
  mime: string
  size_bytes: number
  doc_type: string | null
  source: string
  attempt: number
}

export interface RunDetail {
  id: string
  dataset: string
  scenario_id: string | null
  status: RunStatus
  submission: Record<string, unknown>
  checks: Record<string, CheckResult>
  decision: Decision | null
  human_decision: Record<string, unknown> | null
  risk_score: number | null
  documents: DocumentMeta[]
  created_at: string
  updated_at: string
  pending_since: string | null
  decided_at: string | null
  /** Open portal link while the run waits for the vendor (staff only). */
  portal_url?: string | null
  messages?: MessageOut[]
  /** Who made the final call: the rules, or staff after a review; null while undecided. */
  final_decision_by?: 'rules' | 'staff' | null
}

/** {decision, note, actor, at} stored when staff approve or reject a run. */
export interface HumanDecision {
  decision: 'APPROVED' | 'REJECTED'
  note: string
  actor: string
  at: string
}

export type Delivery = 'sent' | 'console' | 'failed' | 'blocked'

/** A stored message (staff API only). */
export interface MessageOut {
  id: string
  audience: 'vendor' | 'staff'
  subject: string
  body: string
  recipient: string
  delivery: Delivery
  provider_id: string | null
  source: 'llm' | 'template' | null
  portal_url: string | null
  created_at: string
}

/** One item of GET /api/portal/{token}: built only from the vendor-facing text. */
export interface PortalIssue {
  index: number
  /** The numbered request in the vendor's email this input belongs to. */
  request: number
  kind: 'document' | 'field'
  doc_type?: string | null
  field?: string | null
  label: string
  text: string
}

export interface PortalRequest {
  company_name: string
  issues: PortalIssue[]
  expires_at: string
}

export type RunEventType =
  | 'run_started'
  | 'stage_started'
  | 'check_result'
  | 'stage_finished'
  | 'decision'
  | 'message_sent'
  | 'paused'
  | 'vendor_replied'
  | 'resumed'
  | 'staff_decided'
  | 'rate_limited'
  | 'document_read_started'
  | 'document_read'
  | 'error'
  | 'run_finished'

/** One frame of GET /api/runs/{id}/events. `payload` depends on `type` (see useRunEvents). */
export interface RunEvent {
  id: number
  run_id: string
  type: RunEventType
  stage: Stage | null
  payload: Record<string, unknown>
  created_at: string
}

export interface StageFinishedPayload {
  status: CheckStatus
  duration_ms: number
  summary: string
}

/** document_read_started (index is 1-based; total = documents read in this attempt). */
export interface DocumentReadStartedPayload {
  document_id: string
  filename: string
  index: number
  total: number
}

/** document_read: what one document turned out to be. `note` says why a read was weak. */
export interface DocumentReadPayload extends DocumentReadStartedPayload {
  doc_type: string
  fields_read: number
  low_confidence: number
  duration_ms: number
  note: 'llm_unavailable' | 'ocr_unavailable' | null
  /** The reading was replayed from the recorded demo cache (absent on older runs). Staff only. */
  replayed?: boolean
  /** The live AI model that answered; null for a replay or the test reader. */
  model?: string | null
}

export type RateLimitReason = 'rate_limit' | 'server_busy' | 'timeout'

/** rate_limited: the document reader waits before it retries. Older runs sent `wait_s` only. */
export interface RateLimitedPayload {
  seconds?: number
  wait_s?: number
  reason?: RateLimitReason
}

export type ComponentHealth = 'ok' | 'down'

/** GET /api/health */
export interface Health {
  status: 'ok' | 'degraded'
  postgres: ComponentHealth
  neo4j: ComponentHealth
}

export type GraphIdentifierLabel = 'BankAccount' | 'PAN' | 'GSTIN' | 'Address' | 'Phone' | 'EmailDomain' | 'Signatory'

export type GraphVendorStatus = 'REJECTED' | 'APPROVED' | 'UNDER_REVIEW' | 'PENDING_VENDOR' | 'PENDING_STAFF'

/** One node of GET /api/runs/{id}/graph. Vendor ids start `v:`, identifier ids `i:`. */
export interface GraphNode {
  id: string
  label: 'Vendor' | GraphIdentifierLabel
  kind: 'vendor' | 'identifier'
  status?: GraphVendorStatus | null
  /** What to show; bank accounts arrive already masked. */
  display: string
}

export interface GraphEdge {
  source: string
  target: string
  type: string
}

/** GET /api/runs/{id}/graph: this run's vendor (first node), its identifiers, the vendors sharing them. */
export interface RunGraph {
  nodes: GraphNode[]
  edges: GraphEdge[]
  /** "<this> → <Label> <display> ← <other> (<status>)", one per link. */
  paths: string[]
}

/** One row of GET /api/runs. */
export interface RunSummary {
  id: string
  dataset: string
  scenario_id: string | null
  company_name: string | null
  status: RunStatus
  risk_score: number | null
  created_at: string
  pending_since: string | null
  decided_at: string | null
}

/** GET /api/dashboard/summary (demo dataset only). */
export interface DashboardSummary {
  counts: Record<'APPROVED' | 'PENDING_VENDOR' | 'PENDING_STAFF' | 'REJECTED' | 'RUNNING' | 'ERROR', number>
  pending: { run_id: string; company: string | null; status: RunStatus; waiting_since: string; waiting_hours: number }[]
  top_stuck_reasons: { issue_code: string; label: string; count: number }[]
  avg_hours_to_approval: number | null
}

export interface CodeStats {
  precision: number | null
  recall: number | null
  support: number
  raised: number
}

export interface EvalVendorRow {
  id: string
  expected: string
  got: string
  expected_codes: string[]
  got_codes: string[]
  seconds: number
}

/** GET /api/eval/latest (null before the first evaluation). */
export interface EvalLatest {
  id: string
  started_at: string
  finished_at: string
  llm_mode: 'cache' | 'live'
  metrics: {
    total: number
    accuracy: number
    false_rejection_rate: number | null
    false_approval_rate: number | null
    per_code: Record<string, CodeStats>
    avg_seconds: number
    confusion: Record<string, Record<string, number>>
    documents?: { recorded: number; test_reader: number }
  }
  per_vendor: EvalVendorRow[]
}
