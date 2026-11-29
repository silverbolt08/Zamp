CREATE TABLE IF NOT EXISTS runs (
    id uuid PRIMARY KEY,
    dataset text NOT NULL CHECK (dataset IN ('demo', 'eval')),
    scenario_id text,
    vendor_key text NOT NULL,
    status text NOT NULL,
    submission jsonb NOT NULL,
    rule_decision jsonb,
    human_decision jsonb,
    risk_score int,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    pending_since timestamptz,
    decided_at timestamptz
);

CREATE TABLE IF NOT EXISTS documents (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    filename text NOT NULL,
    mime text NOT NULL,
    size_bytes int NOT NULL,
    sha256 text NOT NULL,
    content bytea NOT NULL,
    doc_type text,
    source text NOT NULL CHECK (source IN ('submission', 'vendor_reply')),
    attempt int NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS documents_run_id_idx ON documents (run_id);

CREATE TABLE IF NOT EXISTS extractions (
    id bigserial PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    attempt int NOT NULL DEFAULT 1,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS extractions_run_id_idx ON extractions (run_id);
CREATE INDEX IF NOT EXISTS extractions_document_id_idx ON extractions (document_id);

CREATE TABLE IF NOT EXISTS check_results (
    id bigserial PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    check_id text NOT NULL,
    attempt int NOT NULL DEFAULT 1,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
-- latest row per (run_id, check_id) is the current result
CREATE INDEX IF NOT EXISTS check_results_run_check_idx ON check_results (run_id, check_id, id);

CREATE TABLE IF NOT EXISTS run_events (
    id bigserial PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    type text NOT NULL,
    stage text,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS run_events_run_id_id_idx ON run_events (run_id, id);

CREATE TABLE IF NOT EXISTS messages (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    audience text NOT NULL CHECK (audience IN ('vendor', 'staff')),
    subject text NOT NULL,
    body text NOT NULL,
    recipient text NOT NULL,
    delivery text NOT NULL CHECK (delivery IN ('sent', 'console', 'failed', 'blocked')),
    provider_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_run_id_idx ON messages (run_id);
-- Task 23: who wrote a vendor message (staff messages: NULL), and the portal link a vendor
-- message carried when it issued a token.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS source text
    CHECK (source IN ('llm', 'template'));
ALTER TABLE messages ADD COLUMN IF NOT EXISTS portal_url text;

CREATE TABLE IF NOT EXISTS portal_tokens (
    token_hash text PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    closed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS portal_tokens_run_id_idx ON portal_tokens (run_id);

CREATE TABLE IF NOT EXISTS vendor_replies (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    fields jsonb NOT NULL DEFAULT '{}'::jsonb,
    note text,
    document_ids uuid[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS vendor_replies_run_id_idx ON vendor_replies (run_id);

CREATE TABLE IF NOT EXISTS eval_runs (
    id uuid PRIMARY KEY,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    llm_mode text NOT NULL,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    per_vendor jsonb NOT NULL DEFAULT '{}'::jsonb
);
