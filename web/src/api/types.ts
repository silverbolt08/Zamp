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

export interface RunDetail {
  id: string
  status: RunStatus
  submission: Record<string, unknown>
  checks: Record<string, CheckResult>
  decision: Decision | null
}

export type ComponentHealth = 'ok' | 'down'

/** GET /api/health */
export interface Health {
  status: 'ok' | 'degraded'
  postgres: ComponentHealth
  neo4j: ComponentHealth
}
