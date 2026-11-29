# Vendor Trust Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A live, runnable vendor-onboarding process that checks each submission and returns APPROVED / PENDING / REJECTED with evidence, with a cross-vendor fraud graph, pause-and-resume with the vendor, staff review, a live run view, a dashboard and an evaluation harness.

**Architecture:** One FastAPI service runs each onboarding as a LangGraph workflow in a background task (checkpointed to Postgres, so it can pause for the vendor or staff and resume the same run). Every stage writes events to Postgres; the React UI follows them over SSE. Neo4j holds the vendor relationship graph. Gemini only reads documents and writes wording; fixed rules make every decision.

**Tech Stack:** Python 3.12 (Docker) / 3.13 (local), FastAPI, LangGraph + `langgraph-checkpoint-postgres`, Pydantic v2 + pydantic-settings, psycopg 3 (async pool), Neo4j 5 Community + `neo4j` driver, `google-genai`, pytesseract + `pypdfium2` (PDF→image, no system deps), rapidfuzz, pypdf, reportlab + Pillow (document generation), `resend`, `sse-starlette`; React 18 + Vite + TypeScript + Tailwind + react-router + cytoscape; pytest + pytest-asyncio, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-27-vendor-trust-engine-design.md` (read it first). Detailed source spec: `PS2_master_prompt.md`.

## Global Constraints

- The LLM never decides. Decisions come only from `vte/decision.py` applying the four rules in spec §8.4.
- Nothing auto-rejects on uncertainty: low confidence, registry not-found, integrity metadata, possible sanctions match and vendor notes are **staff-review**, never hard fail.
- Reference values (registry data, other vendors' details) never reach the vendor: not in the portal API response, not in any vendor email. Staff views show them.
- No runtime dependency on flaky externals: registry and the watchlist (UN Consolidated List + MHA UAPA) are local files; email falls back to console; `DEMO_CACHE` replays LLM responses for the demo scenarios.
- Hard numbers: address proof stale after **90 days**; portal token **32 random bytes**, stored as SHA-256 hash, expires after **14 days**; upload limit **10 MB**, types **PDF, PNG, JPEG**; graph weights bank **1.0**, PAN **0.9**, GSTIN **0.9**, signatory **0.5**, phone **0.4**, address **0.3** (known registered-agent address **0.1**), email domain **0.2** (free-mail domains ignored).
- Gemini calls: one at a time app-wide, timeout **60 s**, up to **4** retries with exponential back-off (2, 4, 8, 16 s) on rate-limit/5xx; model name from `GEMINI_MODEL`.
- All config from environment variables (`.env`, never committed; `.env.example` committed). Uploaded documents stored in Postgres, never on local disk.
- Windows dev machine: every command has a `python -m ...` or `npm` form. Python commands run from `api/` with its venv active (`api\.venv\Scripts\Activate.ps1`); `pytest` means `python -m pytest`.
- Tests marked `@pytest.mark.integration` need `docker compose up -d postgres neo4j`. Unit tests need nothing.
- Prior work: functions adapted from `adityamalik24/udyam-digital` `core/kyc/` carry a `# Adapted from udyam-digital (co-authored), core/kyc/<file>` comment and a README credit line. Anything larger than one function: ask the owner first.
- No unrequested features or refactors. Proposals go to the owner and wait.
- **Phase gates:** at the end of each phase, run all tests, show results, tell the owner how to run and see it, update the Progress table below and `DECISIONS.md`, then **stop and wait for the owner's go-ahead.**

## Review Focus

1. **A vendor uploads a wrong or broken file through the portal** (a selfie, a 0-byte file, a password-protected PDF, a 25 MB scan) — the reply is accepted or rejected with a clear message, the bad document is marked unreadable, the run stays PENDING with a `DOC_UNREADABLE` request, nothing crashes. Test in Task 23.
2. **A portal link used after the run is decided, after expiry, or twice at once** — closed/expired links show "this request is closed" (HTTP 410); a second reply while a re-check is running gets HTTP 409. Test in Task 23.
3. **The live view opened late or reconnecting mid-run** — the full history replays once, in order, with no duplicates, then live events follow. Test in Task 16.
4. **Gemini returns malformed output, refuses, or times out on every retry** — affected fields become low-confidence, the run goes to staff review, never REJECTED, never stuck "running". Test in Task 11.
5. **A reference value leaks into vendor wording in a different format** (spaces in a GSTIN, lower case, masked digits spelled out) — the leak guard normalises before comparing and blocks the send, falling back to the template message. Test in Task 22.

---

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    S[Submit page] --> R[Run page<br/>live timeline + detail]
    D[Dashboard + Evaluation]
    P[Vendor portal]
  end
  S -- POST /api/runs --> API
  R -- SSE /api/runs/id/events --> API
  P -- POST /api/portal/token/reply --> API
  R -- POST staff-decision --> API
  subgraph API[FastAPI service]
    WF[LangGraph workflow<br/>background task] --> EV[Event emitter]
    WF --> LLM[llm/ module<br/>Gemini · fake · cache]
    WF --> CK[checks/ + decision.py]
    WF --> MAIL[email.py<br/>Resend or console]
  end
  EV --> PG[(Postgres<br/>runs · docs · checks · events · checkpoints)]
  WF --> PG
  CK --> NEO[(Neo4j<br/>vendor graph)]
  CK --> FILES[(Local data files<br/>GST registry · UN + MHA watchlist)]
```

Workflow (LangGraph nodes, in order):

```mermaid
flowchart TD
  intake --> extraction --> format --> consistency --> integrity --> sanctions --> graph --> decision --> communication
  communication -->|PENDING_VENDOR| await_vendor --> apply_vendor_reply --> intake
  communication -->|PENDING_STAFF| await_staff --> finalize --> END
  communication -->|APPROVED / REJECTED| finalize
```

`await_vendor` and `await_staff` contain **only** the `interrupt()` call (LangGraph re-runs an interrupted node from its start on resume, so any side effect there would repeat). Events, messages and graph writes happen in neighbouring nodes.

## Folder structure

```
api/
  pyproject.toml  Dockerfile
  vte/
    config.py  main.py  models.py  events.py  decision.py  messages.py  email.py  portal.py  ocr.py
    db/        schema.sql  pool.py  repo.py
    llm/       base.py  gemini.py  fake.py  cache.py  limiter.py  schemas.py  prompts.py
    checks/    catalog.py  formats.py  names.py  intake.py  consistency.py  integrity.py  sanctions.py  graph_check.py
    graphdb/   client.py  writer.py  queries.py  weights.py
    workflow/  state.py  nodes.py  build.py  runner.py
    routes/    health.py  runs.py  demo.py  portal.py  dashboard.py  eval.py
    data/      gst_registry.csv  watchlist/ (un_consolidated.xml, mha_uapa.csv, SOURCES.md)  registered_agent_addresses.txt  free_mail_domains.txt  llm_cache/
  synth/       ids.py  registry.py  watchlist.py  vendors.py  documents.py  scenarios.py  build.py
  synth_out/   (generated; committed) scenarios/<id>/  eval/<id>/  seed_vendors.json  ground_truth.json  truth_index.json
  eval/        run.py  metrics.py
  scripts/     reset_demo.py  record_demo_cache.py
  tests/
web/
  src/ api/  pages/  components/  hooks/
  e2e/  (Playwright)
docker-compose.yml  .env.example  .github/workflows/ci.yml
README.md  DECISIONS.md  DEMO.md  PLAN.md
```

## Data model

**Postgres (`api/vte/db/schema.sql`):**

| Table | Columns |
|---|---|
| `runs` | `id uuid pk`, `dataset text` (`demo`\|`eval`; manual submissions and demo scenarios both use `demo`, so they see the same seeded vendors), `scenario_id text null`, `vendor_key text`, `status text`, `submission jsonb`, `rule_decision jsonb null`, `human_decision jsonb null`, `risk_score int null`, `created_at`, `updated_at`, `pending_since timestamptz null`, `decided_at timestamptz null` |
| `documents` | `id uuid pk`, `run_id fk`, `filename`, `mime`, `size_bytes int`, `sha256 text`, `content bytea`, `doc_type text null`, `source text` (`submission`\|`vendor_reply`), `attempt int`, `created_at` |
| `extractions` | `id bigserial`, `run_id`, `document_id`, `attempt int`, `result jsonb`, `created_at` |
| `check_results` | `id bigserial`, `run_id`, `check_id`, `attempt int`, `result jsonb`, `created_at`; latest per `(run_id, check_id)` is current |
| `run_events` | `id bigserial pk`, `run_id`, `type text`, `stage text null`, `payload jsonb`, `created_at`; index `(run_id, id)` |
| `messages` | `id uuid`, `run_id`, `audience` (`vendor`\|`staff`), `subject`, `body`, `recipient`, `delivery` (`sent`\|`console`\|`failed`\|`blocked`), `provider_id null`, `created_at` |
| `portal_tokens` | `token_hash text pk`, `run_id`, `expires_at`, `closed_at null`, `created_at` |
| `vendor_replies` | `id uuid`, `run_id`, `fields jsonb`, `note text null`, `document_ids uuid[]`, `created_at` |
| `eval_runs` | `id uuid`, `started_at`, `finished_at`, `llm_mode`, `metrics jsonb`, `per_vendor jsonb` |

LangGraph's own checkpoint tables are created by `AsyncPostgresSaver.setup()`.

**Neo4j:** nodes `Vendor{key, dataset, name, status, run_id}`, `BankAccount{value, masked}`, `PAN`, `GSTIN`, `Address{value, registered_agent: bool}`, `Phone`, `EmailDomain`, `Signatory` — every identifier node has `{dataset, value}` and a uniqueness constraint on `(dataset, value)` per label. Relationships from `Vendor`: `PAYS_TO`→BankAccount, `HAS_PAN`, `HAS_GSTIN`, `REGISTERED_AT`, `REACHABLE_AT`→Phone, `USES_DOMAIN`, `SIGNED_BY`.

## Shared vocabulary (used across tasks)

**Stages** (`vte/models.py: Stage`, str enum, in order): `intake, extraction, format, consistency, integrity, sanctions, graph, decision, communication`.

**Run status** (`RunStatus`): `QUEUED, RUNNING, PENDING_VENDOR, PENDING_STAFF, APPROVED, REJECTED, INTERRUPTED, ERROR`.

**Doc types** (`DocType`): `GST_CERTIFICATE, PAN_CARD, BANK_PROOF, ADDRESS_PROOF, VAT_CERTIFICATE, UNKNOWN`. Required: India → GST_CERTIFICATE, PAN_CARD, BANK_PROOF, ADDRESS_PROOF. EU (DE, FR, NL) → VAT_CERTIFICATE, BANK_PROOF, ADDRESS_PROOF.

**Check outcome** (`Outcome`): `ok, vendor_action, staff_review, hard_fail`. `status` maps: ok→pass, staff_review→warn, vendor_action→fail, hard_fail→fail.

**Issue codes** (`vte/checks/catalog.py: IssueCode`):
- hard_fail: `GSTIN_CANCELLED, GSTIN_SUSPENDED, REGISTRY_GSTIN_MISMATCH, SANCTIONS_HIT, SHARED_BANK_WITH_REJECTED, SHARED_PAN_WITH_REJECTED`
- vendor_action: `DOC_MISSING, DOC_STALE, DOC_UNREADABLE, FIELD_INVALID, FIELD_MISMATCH, BANK_ACCOUNT_NOT_IN_COMPANY_NAME, NAME_MISMATCH`
- staff_review: `LOW_CONFIDENCE, GSTIN_NOT_IN_REGISTRY, REGISTRY_NAME_PARTIAL, NAME_PARTIAL_MATCH, EDIT_METADATA, SANCTIONS_POSSIBLE, GRAPH_LINK_REVIEW, VENDOR_NOTE`

**Severity (risk points per non-ok check):** hard_fail 1.0, vendor_action 0.3, staff_review 0.2, LOW_CONFIDENCE 0.1; graph checks use the graph weight. `risk_score = min(100, round(100 * Σ severity))`.

**Core models (`vte/models.py`):**

```python
class Evidence(BaseModel):
    document_id: str | None = None
    document_type: DocType | None = None
    field: str | None = None
    extracted_value: str | None = None
    reference_value: str | None = None      # staff only
    confidence: float | None = None

class CheckResult(BaseModel):
    check_id: str                 # e.g. "format.gstin"
    stage: Stage
    outcome: Outcome
    status: Literal["pass", "warn", "fail"]   # derived from outcome
    issue_code: IssueCode | None
    severity: float
    summary: str                  # one line, staff-facing
    vendor_text: str | None       # vendor-safe sentence when outcome == vendor_action
    rule_text: str
    evidence: list[Evidence]
    depends_on: list[str]         # "doc:BANK_PROOF", "field:pan", "graph"
    attempt: int = 1

class Decision(BaseModel):
    status: Literal["APPROVED", "PENDING_VENDOR", "PENDING_STAFF", "REJECTED"]
    reasons: list[str]            # check_ids that drove it
    risk_score: int
    risk_breakdown: list[tuple[str, float]]   # (check_id, points)
```

**Event types:** `run_started, stage_started, check_result, stage_finished, decision, message_sent, paused, vendor_replied, resumed, staff_decided, rate_limited, error, run_finished`. SSE frames: `id: <run_events.id>`, `event: <type>`, `data: <json payload>`.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | `{status, postgres, neo4j}` |
| POST | `/api/runs` | multipart: `submission` (JSON) + `files[]` → `{run_id}` |
| GET | `/api/runs?status=&q=` | list (staff) |
| GET | `/api/runs/{id}` | `RunDetail` (staff view, includes reference values, portal link) |
| GET | `/api/runs/{id}/events` | SSE with `Last-Event-ID` replay |
| GET | `/api/runs/{id}/documents/{doc_id}` | original file |
| GET | `/api/runs/{id}/graph` | `{nodes, edges, paths}` |
| POST | `/api/runs/{id}/staff-decision` | `{decision: APPROVED\|REJECTED, note, actor}` |
| POST | `/api/runs/{id}/rerun` | re-run an INTERRUPTED/ERROR run |
| GET | `/api/demo/scenarios` | list demo scenarios |
| POST | `/api/demo/scenarios/{id}/run` | submit a scenario → `{run_id}` |
| POST | `/api/demo/reset` | same as `python -m scripts.reset_demo` |
| GET | `/api/portal/{token}` | vendor-safe issue list |
| POST | `/api/portal/{token}/reply` | multipart: `fields` JSON, `note`, files named `doc_<issue_index>` |
| GET | `/api/dashboard/summary` | counts, pending ages, top stuck reasons, avg time to approval |
| GET | `/api/eval/latest` | latest evaluation metrics + per-vendor rows |

## Evaluation set (ground truth)

Generated into `api/synth_out/ground_truth.json` as `{id: {expected: <Decision.status>, codes: [IssueCode...]}}`. Expected = the **rule decision** on first pass.

| id | Scenario | expected | codes |
|---|---|---|---|
| HP | Clean Indian vendor | APPROVED | — |
| E1 | Passes all, bank account shared with REJECTED seed vendor | REJECTED | SHARED_BANK_WITH_REJECTED |
| E2A | "Sharma Traders Pvt Ltd" vs "SHARMA TRADERS PRIVATE LIMITED" | APPROVED | — |
| E2B | Bank account in director's own name | PENDING_VENDOR | BANK_ACCOUNT_NOT_IN_COMPANY_NAME |
| E3 | Address proof missing (reply via portal → APPROVED) | PENDING_VENDOR | DOC_MISSING |
| E4 | Printed GSTIN ≠ registry GSTIN for same trade name + address, editing metadata | REJECTED | REGISTRY_GSTIN_MISMATCH, EDIT_METADATA |
| V07 | GSTIN cancelled in registry | REJECTED | GSTIN_CANCELLED |
| V08 | GSTIN suspended | REJECTED | GSTIN_SUSPENDED |
| V09 | Vendor name exact match to a watchlist entity (UN or MHA UAPA) | REJECTED | SANCTIONS_HIT |
| V10 | Signatory near-match to a watchlist individual (score 85–91) | PENDING_STAFF | SANCTIONS_POSSIBLE |
| V11 | Address proof 140 days old | PENDING_VENDOR | DOC_STALE |
| V12 | GSTIN checksum wrong (typo) in form | PENDING_VENDOR | FIELD_INVALID, FIELD_MISMATCH |
| V13 | PAN not inside GSTIN | PENDING_VENDOR | FIELD_INVALID |
| V14 | Claims DE, gives FR-format VAT | PENDING_VENDOR | FIELD_INVALID |
| V15 | Valid DE vendor, VAT + IBAN valid | APPROVED | — |
| V16 | NL vendor, IBAN check digits wrong | PENDING_VENDOR | FIELD_INVALID |
| V17 | Phone shared with an APPROVED seed vendor | PENDING_STAFF | GRAPH_LINK_REVIEW |
| V18 | Address shared with seed vendors, address is a known registered-agent office | APPROVED | — |
| V19 | Gmail address domain shared with many vendors | APPROVED | — |
| V20 | Rotated (90°) clean scans | APPROVED | — |
| V21 | Heavily blurred PAN card | PENDING_STAFF | LOW_CONFIDENCE |
| V22 | Editing metadata only, everything else consistent | PENDING_STAFF | EDIT_METADATA |
| V23 | Form PAN ≠ PAN card PAN | PENDING_VENDOR | FIELD_MISMATCH |
| V24 | PAN card missing | PENDING_VENDOR | DOC_MISSING |
| V25 | Legal name differs from registry legal name (fuzzy 75–89) | PENDING_STAFF | REGISTRY_NAME_PARTIAL |

## Progress

| Phase | Status |
|---|---|
| 0 Scaffold | done (Tasks 1–4), awaiting owner go-ahead |
| 1 Synthetic data | done (Tasks 5–8), awaiting owner go-ahead |
| 2 Happy path backend | done (Tasks 9–15 + 15b OCR fix), awaiting owner go-ahead |
| 3 Live run view + run detail UI | done (Tasks 16–18), awaiting owner go-ahead |
| 4 Vendor relationship graph | done (Tasks 19–21) |
| 5 Pause and resume + staff review | done (Tasks 21b demo cache + backup model, 22–25); AI-written vendor messages not yet recorded (Gemini 503 on 2026-11-29), demo uses fixed wording |
| 6 Document integrity + sanctions | done (Tasks 26–27) |
| 7 Dashboard + evaluation | done (Tasks 28–29): eval --llm cache 25/25, false rejections 0%, awaiting owner go-ahead |
| 8 Hardening + deploy + demo prep | not started |

---

# Phase 0 — Scaffold

*Done when:* `docker compose up` brings up api, web, postgres, neo4j and `GET http://localhost:8000/api/health` returns `{"status":"ok","postgres":"ok","neo4j":"ok"}`.

### Task 1: Python project, config, health route, decisions log

**Files:**
- Create: `api/pyproject.toml`, `api/vte/__init__.py`, `api/vte/config.py`, `api/vte/main.py`, `api/vte/routes/health.py`, `api/tests/conftest.py`, `api/tests/test_health.py`, `.gitignore`, `.env.example`, `DECISIONS.md`

**Interfaces:**
- Produces: `vte.config.Settings` (pydantic-settings) with fields `database_url: str`, `neo4j_uri: str`, `neo4j_user: str`, `neo4j_password: str`, `llm_provider: Literal["gemini","fake"]="fake"`, `gemini_api_key: str|None`, `gemini_model: str="gemini-2.5-flash"`, `demo_cache: Literal["off","on","record"]="on"`, `email_provider: Literal["resend","console"]="console"`, `resend_api_key: str|None`, `email_from: str="onboarding@resend.dev"`, `email_to_override: str|None`, `public_base_url: str="http://localhost:5173"`, `portal_token_ttl_days: int=14`; `get_settings() -> Settings` (cached). `vte.main.create_app() -> FastAPI` with all routers under `/api`.

- [ ] **Step 1:** `pyproject.toml`: package `vte`, `requires-python = ">=3.11"`, runtime deps from Tech Stack, dev extras `pytest pytest-asyncio httpx ruff`. `[tool.pytest.ini_options]` with `asyncio_mode = "auto"` and marker `integration`. Create venv: `python -m venv .venv; .venv\Scripts\python -m pip install -e ".[dev]"`.
- [ ] **Step 2: Failing test** `tests/test_health.py::test_health_reports_component_status` — with Postgres and Neo4j probes monkeypatched to return `"ok"` and `"down"`, `GET /api/health` returns 200 and `{"status":"degraded","postgres":"ok","neo4j":"down"}`; all ok → `"status":"ok"`.
- [ ] **Step 3:** Run `pytest tests/test_health.py -v` → FAIL (no app).
- [ ] **Step 4:** Implement `create_app()` and `routes/health.py` with probe functions `check_postgres() -> str` and `check_neo4j() -> str` (each returns `"ok"` or `"down"`, never raises; real probes land in Task 2).
- [ ] **Step 5:** Run → PASS. `.gitignore`: `.env`, `.venv/`, `__pycache__/`, `node_modules/`, `web/dist/`. `.env.example` lists every Settings field with a safe placeholder. `DECISIONS.md`: table `| Decision | Why | Alternative considered |` seeded with every **(owner)** and **(my call)** item in spec §7–§8.
- [ ] **Step 6: Commit** `git add api .gitignore .env.example DECISIONS.md; git commit -m "chore: python scaffold, settings, health route"`

### Task 2: Postgres schema, pool, Neo4j client, Docker Compose

**Files:**
- Create: `api/vte/db/schema.sql`, `api/vte/db/pool.py`, `api/vte/graphdb/client.py`, `api/Dockerfile`, `docker-compose.yml`, `api/tests/test_db_integration.py`
- Modify: `api/vte/routes/health.py` (real probes), `api/tests/conftest.py`

**Interfaces:**
- Produces: `vte.db.pool.get_pool() -> psycopg_pool.AsyncConnectionPool`; `async apply_schema(pool) -> None` (idempotent, `CREATE TABLE IF NOT EXISTS`); `vte.graphdb.client.get_driver() -> neo4j.AsyncDriver`; `async ensure_constraints(driver) -> None`. App lifespan opens both, applies schema and constraints, and calls `AsyncPostgresSaver.setup()`.
- conftest fixtures: `pg` (pool on database `vte_test`, schema applied, all tables truncated per test), `neo` (driver, deletes nodes with `dataset="test"` after each test). Both `integration`-marked. conftest sets `DATABASE_URL` to `vte_test`, `LLM_PROVIDER=fake`, `EMAIL_PROVIDER=console` before the app is created, so app-level integration tests (and the LangGraph checkpointer) never touch the dev database.

- [ ] **Step 1: Failing test** `test_db_integration.py::test_schema_applies_twice` (integration) — `apply_schema` twice raises nothing; `runs`, `documents`, `extractions`, `check_results`, `run_events`, `messages`, `portal_tokens`, `vendor_replies`, `eval_runs` all exist in `information_schema.tables`.
- [ ] **Step 2:** `docker-compose.yml`: `postgres:16` (db `vte`, plus init script creating `vte_test`), `neo4j:5-community` (`NEO4J_AUTH=${NEO4J_USER}/${NEO4J_PASSWORD}`, ports 7474/7687), `api` (build `api/`, `uvicorn vte.main:create_app --factory --host 0.0.0.0 --port 8000 --reload`, depends on healthy postgres+neo4j), `web` (node:22, `npm run dev -- --host`, port 5173). Healthchecks on postgres (`pg_isready`) and neo4j (`cypher-shell RETURN 1`). `api/Dockerfile`: `python:3.12-slim`, `apt-get install tesseract-ocr`, `pip install .`.
- [ ] **Step 3:** `docker compose up -d postgres neo4j`, run test → FAIL; implement `schema.sql` per the Data model table, `pool.py`, `client.py`; run → PASS.
- [ ] **Step 4:** Health probes run `SELECT 1` and `RETURN 1`. Verify: `docker compose up -d --build`, then `curl http://localhost:8000/api/health` → `{"status":"ok","postgres":"ok","neo4j":"ok"}`.
- [ ] **Step 5: Commit** `git commit -am "chore: postgres schema, neo4j client, docker compose"` (add new files first).

### Task 3: LLM module — provider interface, fake, Gemini, cache, limiter

**Files:**
- Create: `api/vte/llm/base.py`, `fake.py`, `gemini.py`, `cache.py`, `limiter.py`, `schemas.py`, `prompts.py`, `__init__.py`; `api/tests/test_llm.py`

**Interfaces:**
- Produces:
  - `class DocumentInput(BaseModel): sha256: str; mime: str; content: bytes`
  - `class ExtractedField(BaseModel): value: str | None; confidence: float` (0–1, model self-report)
  - `class Extraction(BaseModel): doc_type: DocType; fields: dict[str, ExtractedField]; issued_on: date | None; raw_notes: str | None`
  - Per-type field names in `schemas.py: FIELDS_BY_TYPE` — GST_CERTIFICATE: `gstin, legal_name, trade_name, address, pincode, registration_date`; PAN_CARD: `pan, name`; BANK_PROOF: `account_number, ifsc, iban, account_holder_name, bank_name`; ADDRESS_PROOF: `name, address, pincode, document_date`; VAT_CERTIFICATE: `vat_number, legal_name, country, address`.
  - `class WrittenMessage(BaseModel): subject: str; body: str`
  - `class LLMProvider(Protocol): async def extract(self, doc: DocumentInput) -> Extraction; async def write_message(self, prompt: str) -> WrittenMessage`
  - `get_provider() -> LLMProvider` — composes `CachedProvider(RateLimited(GeminiProvider|FakeProvider))` from settings.
  - `class LLMUnavailable(Exception)` — raised after retries are exhausted or output can't be parsed.
  - `FakeProvider(truth_index: dict[str, Extraction])` — returns the truth entry for `doc.sha256`, else `Extraction(doc_type=UNKNOWN, fields={})`.
  - `RateLimited(inner, on_wait: Callable[[float], Awaitable[None]] | None)` — global `asyncio.Semaphore(1)`; retries per Global Constraints; calls `on_wait(seconds)` before each back-off sleep (used to emit `rate_limited` events).
  - `CachedProvider(inner, mode, cache_dir)` — key `sha256(PROMPT_VERSION + doc_type-agnostic prompt id + doc.sha256)`; `on`: read hit, else call inner; `record`: call inner, write `<key>.json`; `off`: always inner.
  - `GeminiProvider` — `google.genai.Client(api_key=...)`, `client.aio.models.generate_content(model=settings.gemini_model, contents=[types.Part.from_bytes(data=..., mime_type=...), EXTRACT_PROMPT], config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=Extraction))`, returns `response.parsed`; `None`/invalid → `LLMUnavailable`.

- [ ] **Step 1: Failing tests** in `test_llm.py`:
  - `test_fake_returns_truth_by_sha` — known sha → the stored Extraction; unknown → `doc_type == UNKNOWN`.
  - `test_rate_limited_retries_then_succeeds` — inner raises a rate-limit error twice then returns; result returned; `on_wait` called with `[2, 4]` (patch `asyncio.sleep`).
  - `test_rate_limited_gives_up_with_llm_unavailable` — inner always raises → `LLMUnavailable` after 5 calls.
  - `test_rate_limited_serialises_calls` — two concurrent calls never overlap (inner records max concurrency == 1).
  - `test_cache_record_then_on_replays_without_inner` — `record` writes a file; a fresh `on` instance with an inner that raises still returns the value.
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS.
- [ ] **Step 3:** `prompts.py`: `PROMPT_VERSION = "v1"`, `EXTRACT_PROMPT` (identify doc type from content not filename; fill only fields printed on the document; per-field confidence 0–1; never guess). Gemini is not exercised by tests (no key yet); it is smoke-tested in Task 11 once the owner adds `GEMINI_API_KEY`.
- [ ] **Step 4: Commit** `feat(llm): provider interface, fake, gemini, cache, rate limiter`

### Task 4: Web skeleton, app shell, CI

**Files:**
- Create: `web/` via `npm create vite@latest web -- --template react-ts`; add Tailwind, `react-router-dom`; `web/src/api/client.ts`, `web/src/api/types.ts`, `web/src/App.tsx` (routes `/`, `/runs/:id`, `/dashboard`, `/portal/:token`), `web/src/components/AppShell.tsx`, `web/vite.config.ts` (proxy `/api` → `http://localhost:8000`; in Docker use `http://api:8000` via env `VITE_API_PROXY`); `.github/workflows/ci.yml`

**Interfaces:**
- Produces: `api.get<T>(path)`, `api.postJson<T>(path, body)`, `api.postForm<T>(path, form)` in `client.ts`; TS types in `types.ts` mirroring `CheckResult`, `Evidence`, `Decision`, `RunStatus`, `Stage`, `RunDetail` (filled out as later tasks add fields).

- [ ] **Step 1:** **Invoke the frontend-design skill** and set the visual direction once: type scale, colour tokens (status colours for pass/warn/fail and APPROVED/PENDING/REJECTED), spacing, the shell (top nav: Submit · Dashboard; product name "Vendor Trust Engine"; the line "AI reads documents and writes messages. Fixed rules make every decision." in the footer). Record the direction in `DECISIONS.md`.
- [ ] **Step 2:** Build pages as placeholders inside the shell. Verify: `npm run build` exits 0; `docker compose up` then open `http://localhost:5173` → shell renders, nav works.
- [ ] **Step 3:** `ci.yml`: job `api` (services postgres:16 + neo4j:5-community, install tesseract, `pip install -e .[dev]`, `pytest`), job `web` (`npm ci && npm run build`).
- [ ] **Step 4: Commit** `chore(web): vite react tailwind shell, CI`
- [ ] **Phase 0 gate:** run all tests, show the health output, update Progress, stop for the owner.

---

# Phase 1 — Synthetic data

*Done when:* the owner can open the generated documents in `api/synth_out/` and they look realistic; `python -m synth.build` regenerates everything deterministically; `python -m scripts.reset_demo` restores the starting state.

### Task 5: Identifier generators/validators and mock GST registry

Validators are needed here because generated GSTINs must carry correct check digits; Phase 2 wires them into checks.

**Files:**
- Create: `api/vte/checks/formats.py`, `api/synth/ids.py`, `api/synth/registry.py`, `api/tests/test_formats.py`, `api/tests/test_synth_ids.py`

**Interfaces:**
- Produces (`vte/checks/formats.py`, pure functions, input normalised by `norm_id(s) -> str` = upper-case, strip spaces/hyphens/dots):
  - `gstin_check_char(first14: str) -> str`, `is_valid_gstin(s) -> bool` (regex `^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$` + check char), `pan_from_gstin(gstin) -> str` (chars 3–12)
  - `is_valid_pan(s) -> bool` (`^[A-Z]{5}\d{4}[A-Z]$`), `is_valid_ifsc(s) -> bool` (`^[A-Z]{4}0[A-Z0-9]{6}$`)
  - `is_valid_indian_phone(s) -> bool` (`^(\+91|91|0)?[6-9]\d{9}$` after stripping spaces/hyphens), `is_valid_pincode(s) -> bool` (`^[1-9]\d{5}$`)
  - `is_valid_eu_vat(s, country: Literal["DE","FR","NL"]) -> bool` — DE `^DE\d{9}$`, FR `^FR[0-9A-Z]{2}\d{9}$`, NL `^NL\d{9}B\d{2}$`
  - `is_valid_iban(s) -> bool` — move first 4 chars to end, letters→numbers (A=10…Z=35), integer mod 97 == 1; length DE 22, FR 27, NL 18
- GSTIN check character (not otherwise determined by tests):
  ```python
  CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
  total = 0
  for i, c in enumerate(first14):
      p = CHARS.index(c) * (2 if i % 2 else 1)
      total += p // 36 + p % 36
  return CHARS[(36 - total % 36) % 36]
  ```
- `synth/ids.py`: `make_pan(rng, entity="C") -> str`, `make_gstin(rng, state_code: str, pan: str, entity_no="1") -> str`, `make_ifsc(rng, bank_code) -> str`, `make_account_number(rng) -> str` (11–14 digits), `make_iban(rng, country) -> str` (valid check digits). `rng` is `random.Random(seed)`.
- `synth/registry.py`: `build_registry(vendors) -> list[RegistryRow]`; writes `api/vte/data/gst_registry.csv` with columns `gstin,legal_name,trade_name,status,address,pincode,state_code,registered_on` (status `Active|Cancelled|Suspended`), ~60 rows (all eval/seed Indian vendors + filler).

- [ ] **Step 1: Failing tests** `test_formats.py`:
  - `test_gstin_known_valid` — `is_valid_gstin("27AAPFU0939F1ZV")` is True; changing the last char → False; lower-case with spaces `"27aapfu0939f1zv "` → True.
  - `test_pan_from_gstin` — `"AAPFU0939F"`.
  - `test_pan_ifsc_phone_pincode` — `"ABCDE1234F"` ✓, `"ABCD1234F"` ✗; `"HDFC0001234"` ✓, `"HDFC1001234"` ✗; `"+91 98765 43210"` ✓, `"5876543210"` ✗; `"560001"` ✓, `"060001"` ✗.
  - `test_eu_vat` — `("DE123456789","DE")` ✓, `("FRXX123456789","DE")` ✗, `("NL123456789B01","NL")` ✓.
  - `test_iban` — `"DE89370400440532013000"` ✓, `"DE89370400440532013001"` ✗, `"NL91ABNA0417164300"` ✓.
- [ ] **Step 2:** `test_synth_ids.py::test_generated_ids_validate` — 200 generated GSTINs/PANs/IBANs all pass the validators; same seed → same output.
- [ ] **Step 3:** Run → FAIL; implement; run → PASS.
- [ ] **Step 4: Commit** `feat: identifier validators, id generators, mock GST registry`

### Task 6: Indian watchlist snapshot (UN Consolidated List + MHA UAPA)

The owner replaced OFAC with Indian sources (2026-11-27). Download is approved.

**Files:**
- Create: `api/synth/watchlist.py` (one-off fetch/transcribe helpers, run manually), `api/vte/data/watchlist/un_consolidated.xml`, `api/vte/data/watchlist/mha_uapa.csv`, `api/vte/data/watchlist/SOURCES.md`, `api/vte/checks/sanctions.py` (loader only), `api/tests/test_watchlist_loader.py`

**Interfaces:**
- Produces: `load_watchlist(dir=DATA/"watchlist") -> list[WatchEntry]` where `WatchEntry(source: Literal["UN","MHA_UAPA"], ref: str, name: str, kind: Literal["individual","entity"], aliases: list[str], program: str)`.
  - UN: parse `INDIVIDUALS/INDIVIDUAL` and `ENTITIES/ENTITY` from the XML; name = joined `FIRST_NAME SECOND_NAME THIRD_NAME FOURTH_NAME` (individuals) or `FIRST_NAME` (entities); aliases from `INDIVIDUAL_ALIAS/ENTITY_ALIAS` `ALIAS_NAME`; ref = `REFERENCE_NUMBER`; program = `UN_LIST_TYPE`.
  - MHA: `mha_uapa.csv` columns `ref,name,kind,aliases,schedule,source_url` (aliases `;`-separated; schedule `First` for organisations, `Fourth` for individuals); program = `"UAPA " + schedule + " Schedule"`.
  - Skips entries with an empty name.

- [ ] **Step 1: Fetch once.** UN: download `https://scsanctions.un.org/resources/xml/en/consolidated.xml` to `un_consolidated.xml`. MHA: transcribe the banned organisations list and the individual terrorists list from mha.gov.in (pages listing organisations under the First Schedule and individuals under the Fourth Schedule of UAPA) into `mha_uapa.csv`, one row per name with the page URL. `SOURCES.md` records each URL, the download date, and the entry counts. Record the source change in `DECISIONS.md`. Never fetched at runtime.
- [ ] **Step 2: Failing tests** `test_watchlist_loader.py`: `test_loads_both_sources` — > 500 UN entries and > 30 MHA entries, every entry non-empty name, both `kind`s present; `test_parses_un_aliases` — a 1-individual temp XML with two aliases yields them; `test_skips_blank_names` — a temp MHA CSV with one blank-name row skips it.
- [ ] **Step 3:** Implement; run → PASS.
- [ ] **Step 4: Commit** `data: bundle UN consolidated list and MHA UAPA watchlist`

### Task 7: Vendor specs and document generator

**Files:**
- Create: `api/synth/vendors.py`, `api/synth/documents.py`, `api/tests/test_documents.py`

**Interfaces:**
- Produces:
  - `class VendorSpec(BaseModel)` — every form field (`company_name, legal_name, country, pan, gstin, vat_number, bank_account, ifsc, iban, account_holder_name, address, pincode, phone, email, signatory_name`) plus `docs: list[DocSpec]`; `DocSpec(doc_type, values: dict[str,str], issued_on: date, layout: int (0–2), fmt: "pdf"|"png", rotate: int, blur: float, edited_with: str|None, omit: bool)`. `values` default to the form values; scenarios override individual values to create mismatches.
  - `render(doc: DocSpec, vendor: VendorSpec) -> bytes` — reportlab for PDF (three visibly different layouts per doc type: letterhead, government-form style, bank-branded), Pillow for PNG (render PDF page via `pypdfium2`, then apply `rotate` and `GaussianBlur(blur)`). `edited_with` sets PDF metadata `/Producer` and `/Creator` to that string and `/ModDate` 30 days after `/CreationDate` via `pypdf`.
  - `truth_for(doc, vendor) -> Extraction` — the exact fields printed, confidence 0.95 (0.4 when `blur >= 3`), used by `FakeProvider` and evaluation.

- [ ] **Step 1: Failing tests** `test_documents.py`:
  - `test_pdf_contains_printed_values` — render a GST certificate PDF; `pypdf` text contains the GSTIN and legal name.
  - `test_png_rotated_and_ocr_readable` — PNG with `rotate=90`; Tesseract (with OSD rotation) recovers the PAN.
  - `test_edited_metadata` — `edited_with="Adobe Photoshop 25.0"` → reader metadata Producer equals it and ModDate > CreationDate.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat(synth): vendor specs and realistic document generator`

### Task 8: Scenarios, evaluation set, seed vendors, build and reset commands

**Files:**
- Create: `api/synth/scenarios.py`, `api/synth/build.py`, `api/scripts/reset_demo.py`, `api/tests/test_scenarios.py`
- Output: `api/synth_out/scenarios/<ID>/` (`submission.json` + documents), `api/synth_out/eval/<ID>/`, `seed_vendors.json`, `ground_truth.json`, `truth_index.json` (`{sha256: Extraction}` for every generated document), `api/vte/data/registered_agent_addresses.txt`, `api/vte/data/free_mail_domains.txt`

**Interfaces:**
- Produces: `SCENARIOS: dict[str, VendorSpec]` for the 25 ids in the Evaluation set table (HP, E1, E2A, E2B, E3, E4 are the demo scenarios); `E3_REPLY: DocSpec` (the address proof the vendor uploads in the demo, written to `synth_out/scenarios/E3/reply/`); `SEED_VENDORS: list[SeedVendor(name, status: APPROVED|REJECTED|UNDER_REVIEW, identifiers)]` — at least 8, including `Apex Global Traders` REJECTED whose bank account (masked `****4417`) E1 reuses, an APPROVED vendor whose phone V17 reuses, and three vendors at a registered-agent address V18 reuses. `python -m synth.build` writes all outputs from seed `20261127`. `python -m scripts.reset_demo` truncates `runs` and dependent tables for dataset `demo` (Neo4j part added in Task 19).

- [ ] **Step 1: Failing tests** `test_scenarios.py`:
  - `test_all_25_ids_have_ground_truth` — keys equal the table's ids; expected values equal the table.
  - `test_e1_shares_bank_with_rejected_seed` — E1's `bank_account`+`ifsc` equals Apex Global Traders'.
  - `test_e4_printed_gstin_differs_from_registry` — the GST certificate value differs from the registry row with the same trade name and pincode, and both are checksum-valid.
  - `test_hp_documents_consistent_with_form` — every truth field equals the form value.
  - `test_build_is_deterministic` — two builds into temp dirs produce identical `truth_index.json`.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS. Run `python -m synth.build` and commit `synth_out/`.
- [ ] **Step 3: Commit** `feat(synth): demo scenarios, 25-vendor eval set, seeds, reset command`
- [ ] **Phase 1 gate:** show the owner the folder of generated PDFs/PNGs (HP, E1, E4 at least), run all tests, update Progress, stop.

---

# Phase 2 — Happy path end to end (backend)

*Done when:* `POST /api/demo/scenarios/HP/run` produces a run that ends APPROVED with every check visible via `GET /api/runs/{id}`; unit tests cover every validator and the decision rules.

### Task 9: Domain models, repository, event emitter

**Files:**
- Create: `api/vte/models.py`, `api/vte/checks/catalog.py`, `api/vte/db/repo.py`, `api/vte/events.py`, `api/tests/test_repo_integration.py`, `api/tests/test_models.py`

**Interfaces:**
- Produces: everything in **Shared vocabulary**; `catalog.py`: `IssueCode` enum, `OUTCOME_OF: dict[IssueCode, Outcome]`, `SEVERITY: dict[Outcome, float]`, `make_result(check_id, stage, issue_code: IssueCode|None, summary, rule_text, evidence, depends_on, vendor_text=None, severity=None) -> CheckResult` (derives outcome/status/severity).
- `repo.py` (all `async`, take a connection): `create_run(dataset, scenario_id, submission) -> UUID`, `add_document(run_id, filename, mime, content, source, attempt) -> UUID`, `get_documents(run_id) -> list[DocumentRow]`, `get_document(run_id, doc_id) -> DocumentRow | None`, `save_extraction`, `save_check(run_id, result)`, `current_checks(run_id) -> dict[str, CheckResult]`, `set_status(run_id, status, *, pending=False, decided=False)`, `save_decision(run_id, decision)`, `save_human_decision(run_id, payload)`, `get_run_detail(run_id) -> RunDetail`, `list_runs(status: str|None, q: str|None) -> list[RunSummary]`.
- `events.py`: `class EventBus` with `async emit(run_id, type, stage=None, payload={}) -> int` (insert into `run_events`, then publish to subscribers), `subscribe(run_id) -> asyncio.Queue`, `unsubscribe(run_id, q)`, `async replay(run_id, after_id: int) -> list[EventRow]`. One module-level `bus`.

- [ ] **Step 1: Failing tests:**
  - `test_models.py::test_make_result_derives_outcome` — `REGISTRY_GSTIN_MISMATCH` → hard_fail/fail/1.0; `DOC_MISSING` → vendor_action/fail/0.3; `EDIT_METADATA` → staff_review/warn/0.2; `None` → ok/pass/0.
  - `test_repo_integration.py::test_latest_check_wins` — save `format.pan` attempt 1 (fail) then attempt 2 (pass) → `current_checks` returns attempt 2.
  - `test_repo_integration.py::test_emit_persists_and_publishes` — subscriber receives the event; `replay(run_id, 0)` returns it with the same id.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: domain models, repository, event bus`

### Task 10: OCR helper

**Files:**
- Create: `api/vte/ocr.py`, `api/tests/test_ocr.py`

**Interfaces:**
- Produces: `ocr_text(content: bytes, mime: str) -> str` — PDF: render pages with `pypdfium2` at 200 dpi; images: Pillow; auto-rotate using Tesseract OSD; grayscale + autocontrast; `pytesseract.image_to_string`. `value_in_text(value: str, text: str) -> bool` — compares after removing everything but `[A-Z0-9]` and upper-casing both sides; for values ≥ 8 chars also accept a rapidfuzz `partial_ratio >= 90` against the normalised text.

- [ ] **Step 1: Failing tests:** `test_ocr_reads_generated_pan_card` (HP PAN card → `value_in_text(pan, text)`); `test_value_in_text_ignores_spacing` (`"27 AAPFU 0939F1ZV"` in `"GSTIN: 27AAPFU0939F1ZV"` → True; a different GSTIN → False).
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: OCR helper with rotation and value matching`

### Task 11: Intake and extraction stages

**Files:**
- Create: `api/vte/checks/intake.py`, `api/scripts/extract_one.py` (prints the Extraction for one file using the configured provider), `api/tests/test_intake_extraction.py`
- Modify: `api/vte/checks/catalog.py` (check ids)

**Interfaces:**
- Consumes: `LLMProvider.extract`, `ocr_text`, `value_in_text`, `make_result`.
- Produces:
  - `async extract_document(provider, doc: DocumentRow) -> Extraction` — calls the provider; on `LLMUnavailable` returns `Extraction(doc_type=UNKNOWN, fields={}, raw_notes="llm_unavailable")`. Then adjusts each field: if `value_in_text(value, ocr)` → keep confidence; else `confidence = min(confidence, 0.5)`. If the model said UNKNOWN, classify from OCR keywords (`"GOODS AND SERVICES TAX"`/`"GSTIN"` → GST_CERTIFICATE; `"INCOME TAX DEPARTMENT"`/`"PERMANENT ACCOUNT NUMBER"` → PAN_CARD; `"IFSC"`/`"IBAN"`/`"CANCELLED"` → BANK_PROOF; `"VAT"`/`"UMSATZSTEUER"`/`"TVA"`/`"BTW"` → VAT_CERTIFICATE; utility-bill words → ADDRESS_PROOF).
  - `CONFIDENCE_THRESHOLD = 0.75`.
  - `extraction_checks(extractions: dict[str, Extraction]) -> list[CheckResult]` — one `extract.<DOC_TYPE>` per document: ok, or `LOW_CONFIDENCE` (staff_review) listing low-confidence fields; `llm_unavailable` → `LOW_CONFIDENCE` with summary "Document could not be read automatically".
  - `intake_checks(submission, extractions) -> list[CheckResult]` — `intake.required.<DOC_TYPE>` for each required type: missing → `DOC_MISSING` with `vendor_text` naming the document; a document classified UNKNOWN → `intake.unreadable.<doc_id>` `DOC_UNREADABLE`.
  - `best_doc(extractions, doc_type) -> tuple[str, Extraction] | None` — latest document of that type.

- [ ] **Step 1: Failing tests:**
  - `test_doc_type_from_content_not_filename` — HP PAN card renamed `gst.pdf` is classified PAN_CARD (fake provider with truth index).
  - `test_ocr_disagreement_downgrades_confidence` — fake returns a PAN not printed on the document → confidence ≤ 0.5 → `extract.PAN_CARD` is `LOW_CONFIDENCE`.
  - `test_missing_address_proof_requests_document` — E3 → `intake.required.ADDRESS_PROOF` is vendor_action `DOC_MISSING`, vendor_text mentions "address proof".
  - **Review Focus 4:** `test_llm_failure_becomes_staff_review_not_reject` — provider raising `LLMUnavailable` for every doc → all `extract.*` are staff_review; none hard_fail.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3 (needs owner's `GEMINI_API_KEY`):** list models available to the key (`client.models.list()`), choose the strongest vision-capable one the free tier allows, set `GEMINI_MODEL` default in `.env.example`, record in `DECISIONS.md`. Smoke: `python -m scripts.extract_one synth_out/scenarios/HP/<gst file>` prints the parsed Extraction. If the key isn't there yet, tell the owner and continue with the fake provider.
- [ ] **Step 4: Commit** `feat: intake and extraction stages with OCR cross-check`

### Task 12: Format validation stage

**Files:**
- Create: `api/vte/checks/format_checks.py` (wraps `formats.py`), `api/tests/test_format_checks.py`

**Interfaces:**
- Produces: `format_checks(submission) -> list[CheckResult]` — India: `format.gstin`, `format.pan`, `format.pan_in_gstin`, `format.ifsc`, `format.phone`, `format.pincode`; EU: `format.vat` (country-specific), `format.iban`, `format.phone` skipped for non-Indian numbers (pass with summary "non-Indian number, format not checked"). Failures → `FIELD_INVALID` with `vendor_text` "The <field label> you entered isn't in a valid format. Please re-enter it." (never echoing a reference). `depends_on=["field:<name>"]`.

- [ ] **Step 1: Failing tests:** HP → all pass; V12 → `format.gstin` FIELD_INVALID; V13 → `format.pan_in_gstin` FIELD_INVALID; V14 → `format.vat` FIELD_INVALID; V16 → `format.iban` FIELD_INVALID; `test_lowercase_and_spaced_input_normalised` — HP submission with `" 27aapfu0939f1zv"` style values still passes.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: format validation stage`

### Task 13: Consistency stage

**Files:**
- Create: `api/vte/checks/names.py`, `api/vte/checks/consistency.py`, `api/vte/checks/registry_lookup.py`, `api/tests/test_names.py`, `api/tests/test_consistency.py`

**Interfaces:**
- Produces:
  - `normalise_company(name) -> str` — upper-case; `&`→`AND`; strip punctuation; drop tokens `{PVT, PRIVATE, LTD, LIMITED, LLP, CO, COMPANY, INC, MS, M/S, THE}`; collapse spaces. `name_score(a, b) -> int` = `rapidfuzz.fuzz.token_set_ratio` of normalised names. Thresholds: `PASS_AT = 90`, `REVIEW_AT = 75`.
  - `looks_like_person(account_holder, legal_name, signatory) -> bool` — True if `name_score(account_holder, signatory) >= 90`, or the legal name has a company suffix and the account holder has none and has 2–4 tokens.
  - `registry_lookup.find_by_gstin(gstin) -> RegistryRow | None`, `find_by_name_and_pincode(name, pincode) -> RegistryRow | None` (best `name_score >= 90` among rows with that pincode).
  - `consistency_checks(submission, extractions, today: date) -> list[CheckResult]`:
    - `consistency.match.<field>` for form↔document pairs: gstin (GST cert), legal_name (GST cert, fuzzy), pan (PAN card), account_number + ifsc (bank proof), iban (bank proof), vat_number (VAT cert), address/pincode (address proof). Exact IDs compared after `norm_id`; mismatch → `FIELD_MISMATCH`, vendor_text names the document and field, evidence carries extracted value (form) and document value; skipped if that document is missing or the field is low-confidence (that's already flagged).
    - `consistency.account_holder` — `looks_like_person` → `BANK_ACCOUNT_NOT_IN_COMPANY_NAME` (vendor_text: "The bank account is in an individual's name. Please provide an account held in the company's registered name, with a cancelled cheque or bank letter for it."); else score ≥ 90 ok; 75–89 `NAME_PARTIAL_MATCH`; < 75 `NAME_MISMATCH`.
    - `consistency.registry_status` (India only) — Active ok; Cancelled `GSTIN_CANCELLED`; Suspended `GSTIN_SUSPENDED`; not found `GSTIN_NOT_IN_REGISTRY`. `reference_value` holds the registry status/name (staff only).
    - `consistency.registry_name` — registry legal name vs form legal name: ≥ 90 ok; 75–89 `REGISTRY_NAME_PARTIAL`; < 75 `REGISTRY_NAME_PARTIAL` with severity 0.4.
    - `consistency.address_proof_age` — `today - document_date > 90 days` → `DOC_STALE`.

- [ ] **Step 1: Failing tests** `test_names.py`: `name_score("Sharma Traders Pvt Ltd", "SHARMA TRADERS PRIVATE LIMITED") == 100`; `looks_like_person("Rajesh Kumar Sharma", "Sharma Traders Pvt Ltd", "Rajesh Kumar Sharma")` True.
- [ ] **Step 2: Failing tests** `test_consistency.py`: HP all ok; E2A ok; E2B → `BANK_ACCOUNT_NOT_IN_COMPANY_NAME`; V07 → `GSTIN_CANCELLED`; V08 → `GSTIN_SUSPENDED`; V11 → `DOC_STALE` (with `today` fixed to the build date); V23 → `consistency.match.pan` FIELD_MISMATCH; V25 → `REGISTRY_NAME_PARTIAL`; an unknown real-looking GSTIN → `GSTIN_NOT_IN_REGISTRY` (staff_review, not hard_fail); no vendor_text contains a registry value.
- [ ] **Step 3:** Run → FAIL; implement; run → PASS.
- [ ] **Step 4: Commit** `feat: consistency stage with fuzzy names and mock registry`

### Task 14: Decision engine

**Files:**
- Create: `api/vte/decision.py`, `api/tests/test_decision.py`

**Interfaces:**
- Produces: `decide(checks: dict[str, CheckResult]) -> Decision` — rules in order: any hard_fail → REJECTED; any vendor_action → PENDING_VENDOR; any staff_review → PENDING_STAFF; else APPROVED. `reasons` = check_ids of the deciding class. `risk_score`/`risk_breakdown` per the severity rule (breakdown sorted by points desc).

- [ ] **Step 1: Failing tests:** one test per rule; `test_hard_fail_beats_vendor_action`; `test_vendor_action_beats_staff_review`; `test_risk_score_capped_at_100`; `test_all_ok_is_approved_with_zero_risk`.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: rule-based decision engine with itemised risk score`

### Task 15: Workflow, runner, run and demo APIs

**Files:**
- Create: `api/vte/workflow/state.py`, `nodes.py`, `build.py`, `runner.py`; `api/vte/routes/runs.py`, `api/vte/routes/demo.py`; `api/tests/test_workflow_hp.py`

**Interfaces:**
- Consumes: Tasks 9–14.
- Produces:
  - `RunState(TypedDict)`: `run_id: str`, `dataset: str`, `submission: dict`, `attempt: int`, `changed: list[str] | None` (None = check everything; otherwise `doc:<TYPE>` / `field:<name>` / `graph` keys), `decision: dict | None`, `vendor_reply: dict | None`, `staff_decision: dict | None`. Check results, extractions and documents live in Postgres, not state.
  - Each stage node: `async def <stage>_node(state) -> dict` — emits `stage_started`, computes, saves each `CheckResult` (with `attempt`), emits `check_result` per check and `stage_finished {status, duration_ms, summary}`. On resume (`changed` not None), a check re-runs only if its `depends_on` intersects `changed`; others keep their latest result (implemented once as `should_run(check_depends_on, changed) -> bool` in `nodes.py`; Phase 2 always passes `changed=None`).
  - `build.py`: `STAGE_NODES: list[tuple[Stage, NodeFn]]` (Phase 2: intake, extraction, format, consistency, decision); `build_graph(checkpointer) -> CompiledStateGraph`.
  - `runner.py`: `async start_run(run_id) -> None` (schedules `graph.ainvoke(initial_state, {"configurable": {"thread_id": str(run_id)}})` with `asyncio.create_task`, keeps a reference set, sets status RUNNING, catches exceptions → status ERROR + `error` event); `async wait_idle(run_id)` (tests only).
  - `routes/runs.py`: `POST /api/runs` (validate size ≤ 10 MB and mime in PDF/PNG/JPEG per file → 422 otherwise; store submission + documents; `start_run`), `GET /api/runs`, `GET /api/runs/{id}`, `GET /api/runs/{id}/documents/{doc_id}`.
  - `routes/demo.py`: `GET /api/demo/scenarios` (`[{id, title, description}]` for HP, E1, E2A, E2B, E3, E4), `POST /api/demo/scenarios/{id}/run` (loads from `synth_out/scenarios/<id>`, dataset `demo`).
  - When `LLM_PROVIDER=fake`, `get_provider()` loads `synth_out/truth_index.json`.

- [ ] **Step 1: Failing test** (integration) `test_workflow_hp.py::test_hp_ends_approved_with_all_checks` — via `httpx.AsyncClient(app)`: POST HP scenario → wait idle → `GET /api/runs/{id}` has `status == "APPROVED"`, every check outcome `ok`, and events in `run_events` include `stage_started`/`stage_finished` for the five stages in order and one `decision`.
- [ ] **Step 2:** `test_upload_rejects_large_or_wrong_type` — 11 MB file → 422; `.docx` → 422.
- [ ] **Step 3:** Run → FAIL; implement; run → PASS. Manual: `curl -X POST localhost:8000/api/demo/scenarios/HP/run` then `GET /api/runs/<id>`.
- [ ] **Step 4: Commit** `feat: langgraph workflow, run API, demo scenario API`
- [ ] **Phase 2 gate:** all tests, show the HP run JSON, update Progress, stop.

---

# Phase 3 — Live run view + run detail UI

*Done when:* the owner submits HP in the browser and watches each stage complete live.

### Task 16: SSE events endpoint with replay

**Files:**
- Modify: `api/vte/routes/runs.py`; Create: `api/tests/test_sse_integration.py`

**Interfaces:**
- Produces: `GET /api/runs/{id}/events` via `sse_starlette.EventSourceResponse` — subscribe **first**, then replay rows with `id > Last-Event-ID` (header, or `?after=` query), then stream queue items, skipping any id ≤ the last id sent (de-duplicates the subscribe/replay overlap). Sends a `ping` comment every 15 s. Closes after `run_finished`, or keeps open if the run is paused.

- [ ] **Step 1: Failing tests (Review Focus 3):**
  - `test_late_subscriber_gets_full_history_once` — run HP to completion, then open the stream → receives every event once, ids strictly increasing, ends with `run_finished`.
  - `test_reconnect_with_last_event_id_resumes` — read the first 5 events, reconnect with `Last-Event-ID` of the 5th → the next event has the 6th id; no duplicates.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: SSE run events with replay`

### Task 17: Submission page with demo scenario loader

**Files:**
- Create: `web/src/pages/SubmitPage.tsx`, `web/src/components/DocumentDrop.tsx`

**Interfaces:**
- Consumes: `GET /api/demo/scenarios`, `POST /api/demo/scenarios/{id}/run`, `POST /api/runs`.
- Produces: route `/` — form with all intake fields (country select India / Germany / France / Netherlands switches GSTIN+PAN+IFSC ↔ VAT+IBAN), multi-file drop zone (PDF/PNG/JPEG, 10 MB shown), "Load demo scenario" dropdown that submits the chosen scenario directly; on success navigate to `/runs/:id`.

- [ ] **Step 1:** Build. Verify: `npm run build` exits 0; in the browser, choose HP → lands on `/runs/<id>`; a manual submission with one PDF returns a run id; an 11 MB file shows the server's 422 message inline.
- [ ] **Step 2: Commit** `feat(web): submission page with demo scenario loader`

### Task 18: Live run view and run detail

**Files:**
- Create: `web/src/hooks/useRunEvents.ts`, `web/src/pages/RunPage.tsx`, `web/src/components/StageTimeline.tsx`, `CheckRow.tsx`, `EvidencePanel.tsx`, `DocumentViewer.tsx`, `DecisionBanner.tsx`, `RiskBreakdown.tsx`

**Interfaces:**
- Consumes: `GET /api/runs/{id}`, SSE events, `GET /api/runs/{id}/documents/{doc_id}`.
- Produces: `useRunEvents(runId) -> {events, stages: Record<Stage, StageView>, connected}` (EventSource with automatic `Last-Event-ID` reconnect); route `/runs/:id`: vertical timeline of the nine stages (pending → running spinner → pass/warn/fail with duration and one-line result; stages not yet built show "not in this build" muted), expanding a stage lists its checks; clicking a check opens the evidence panel (document, field, extracted value, **reference value labelled "Staff only"**, confidence, rule text) beside the source document (PDF in `<iframe>`, images `<img>`). After the decision: decision banner, risk breakdown, timeline of the run's events.

- [ ] **Step 1:** Build. Verify with the run skill / browser: submit HP → stages tick live in order; reload mid-run → history restored, live continues; click `consistency.account_holder` → evidence + document visible.
- [ ] **Step 2: Commit** `feat(web): live run view and run detail`
- [ ] **Phase 3 gate:** demo HP live to the owner, update Progress, stop.

---

# Phase 4 — Vendor relationship graph

*Done when:* E1 is REJECTED with the linking path shown visually, and E2A still passes.

### Task 19: Graph writer, vendor identity, seeding

**Files:**
- Create: `api/vte/graphdb/writer.py`, `api/vte/graphdb/weights.py`, `api/tests/test_graph_writer_integration.py`
- Modify: `api/scripts/reset_demo.py`, `api/vte/routes/demo.py` (`POST /api/demo/reset`)

**Interfaces:**
- Produces:
  - `vendor_key(submission) -> str` = `f"{norm_id(gstin or vat_number)}|{normalise_company(legal_name)}"`.
  - `identifiers(submission) -> list[Identifier(label, value, display)]` — bank value `f"{ifsc}:{account_number}"` (or IBAN), display masked to last 4; email domain from email (skipped if in `free_mail_domains.txt`); address value = `normalise_company(address)+"|"+pincode`, `registered_agent=True` if listed in `registered_agent_addresses.txt`.
  - `async upsert_vendor(driver, dataset, submission, run_id, status) -> str` — MERGE vendor by `(dataset, key)`; MERGE identifier nodes and relationships; delete this vendor's relationships to identifiers it no longer has (resubmission with new bank details).
  - `async set_vendor_status(driver, dataset, key, status)`.
  - `async seed(driver, dataset)` — clears the dataset, loads `SEED_VENDORS`.
  - `weights.py`: `WEIGHTS = {"BankAccount": 1.0, "PAN": 0.9, "GSTIN": 0.9, "Signatory": 0.5, "Phone": 0.4, "Address": 0.3, "EmailDomain": 0.2}`, `REGISTERED_AGENT_ADDRESS_WEIGHT = 0.1`.
  - `reset_demo` also calls `seed(driver, "demo")`. `async seed_if_empty(driver, dataset)` runs in the app lifespan for `demo`, so E1 works on a fresh start without a manual reset.

- [ ] **Step 1: Failing tests (integration, dataset `test`):** `test_resubmission_updates_same_vendor` (two upserts with same key → one Vendor node); `test_changed_bank_detaches_old_account`; `test_free_mail_domain_not_linked`; `test_seed_is_idempotent`.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat(graph): vendor graph writer, identity, seeding`

### Task 20: Graph check stage and graph API

**Files:**
- Create: `api/vte/graphdb/queries.py`, `api/vte/checks/graph_check.py`, `api/tests/test_graph_check_integration.py`
- Modify: `api/vte/workflow/build.py` (add graph node after consistency), `api/vte/routes/runs.py` (`GET /api/runs/{id}/graph`), `api/vte/workflow/nodes.py` (decision node calls `set_vendor_status`)

**Interfaces:**
- Produces:
  - `async shared_links(driver, dataset, key) -> list[Link(identifier_label, identifier_display, other_key, other_name, other_status, weight)]` — one Cypher query: `MATCH (v:Vendor {dataset:$ds, key:$key})-[r]->(i)<-[r2]-(o:Vendor {dataset:$ds}) WHERE o.key <> $key RETURN ...`.
  - `graph_checks(links) -> list[CheckResult]` — one `graph.<label>.<other_key_hash8>` per link; BankAccount/PAN with REJECTED other → `SHARED_BANK_WITH_REJECTED` / `SHARED_PAN_WITH_REJECTED` (hard_fail); BankAccount/PAN/GSTIN with APPROVED or UNDER_REVIEW other → `GRAPH_LINK_REVIEW`; Signatory/Phone with any other → `GRAPH_LINK_REVIEW` with that weight as severity; Address/EmailDomain → ok but severity = weight (counted in risk only); summary is the path string `"<this> → <Label> <display> ← <other name> (<status>)"`; `reference_value` = other vendor's name (staff only); `depends_on=["graph"]`. No links → one `graph.no_links` ok.
  - `async subgraph(driver, dataset, key) -> {nodes:[{id,label,kind,status?}], edges:[{source,target,type}], paths:[str]}` — this vendor, its identifiers, and vendors sharing any of them (1 hop).
  - Graph node: `upsert_vendor` (status `UNDER_REVIEW`), then `shared_links`, then checks. Changed keys including any identifier field add `"graph"` to `changed`.

- [ ] **Step 1: Failing tests (integration):** E1 after `seed` → `SHARED_BANK_WITH_REJECTED`, summary contains `****4417` and `Apex Global Traders`, `decide` → REJECTED; E2A → no hard fail; V17 → `GRAPH_LINK_REVIEW`; V18 → address link ok with severity 0.1; HP run twice in a row → second run still APPROVED (self-links ignored).
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat(graph): shared-identifier fraud check with paths`

### Task 21: Graph panel in the run view

**Files:**
- Create: `web/src/components/GraphPanel.tsx`

**Interfaces:**
- Consumes: `GET /api/runs/{id}/graph`.
- Produces: Cytoscape.js panel shown while the graph stage runs and on the detail view; layout `concentric` (this vendor centre, identifiers ring, other vendors outer ring); REJECTED vendors red, shared identifiers highlighted, others muted; the path strings listed under the graph; clicking a node shows its label and status.

- [ ] **Step 1:** Build. Verify in browser: run E1 → graph panel appears during the graph stage with the red path to Apex Global Traders; layout doesn't move after rendering.
- [ ] **Step 2: Commit** `feat(web): vendor graph panel`
- [ ] **Phase 4 gate:** demo E1 and E2A, update Progress, stop.

---

# Phase 5 — Pause and resume with the vendor, staff review

*Done when:* E3 goes PENDING → upload via portal → APPROVED in the same run; E2B produces the correct specific request; a PENDING_STAFF run is approved by staff with a note.

### Task 22: Vendor message writing, leak guard, email

**Files:**
- Create: `api/vte/messages.py`, `api/vte/email.py`, `api/tests/test_messages.py`, `api/tests/test_email.py`

**Interfaces:**
- Produces:
  - `reference_values(checks) -> set[str]` — every non-empty `evidence.reference_value`, plus other vendors' names from graph checks.
  - `leaks(text: str, refs: set[str]) -> list[str]` — normalise text and each ref with `[A-Z0-9]`-only upper-case; a ref of ≥ 4 normalised chars leaks if it appears in the normalised text; also flags any run of the ref's last-4 digits preceded by `*`/`X` masks.
  - `template_message(decision, checks, portal_url) -> WrittenMessage` — fixed wording: PENDING_VENDOR lists each vendor_action check's `vendor_text` as a numbered list + portal link + "Your application will continue automatically once we receive these."; PENDING_STAFF "Your application is being reviewed by our team"; APPROVED confirmation; REJECTED "We're unable to proceed with your application at this time" with no reasons.
  - `async compose_vendor_message(provider, decision, checks, portal_url) -> tuple[WrittenMessage, Literal["llm","template"]]` — asks the LLM to rewrite the template in a friendly professional tone, **given only the vendor_text items and portal URL**; if `LLMUnavailable` or `leaks(...)` non-empty or the portal URL is missing from the body → returns the template.
  - `staff_summary(decision, checks) -> str` (deterministic, includes reference values).
  - `email.py`: `async send(to, subject, body) -> SendResult(delivery: "sent"|"console"|"failed", provider_id)` — Resend (`resend.Emails.send({"from": EMAIL_FROM, "to": [EMAIL_TO_OVERRIDE or to], "subject", "text"})`) when configured, else log and return `console`; any Resend error → log and `failed` (never raises).

- [ ] **Step 1: Failing tests:**
  - `test_template_for_e2b_names_document_and_problem` — mentions "bank account", "company's registered name", "cancelled cheque or bank letter".
  - **Review Focus 5:** `test_leak_guard_catches_reformatted_values` — ref `"27AAPFU0939F1ZV"`; texts `"27 aapfu 0939 f1zv"` and `"27-AAPFU-0939-F1ZV"` leak; `"your GSTIN"` doesn't.
  - `test_llm_leak_falls_back_to_template` — fake provider returns a body containing a ref → result source `"template"`.
  - `test_rejection_message_has_no_reasons` — E4 checks → body contains no issue code, no GSTIN.
  - `test_email_falls_back_to_console_without_key`; `test_resend_error_returns_failed` (patched).
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: vendor messages with leak guard, email with console fallback`

### Task 23: Portal tokens, vendor pause/resume, partial re-check

**Files:**
- Create: `api/vte/portal.py`, `api/vte/routes/portal.py`, `api/tests/test_portal_integration.py`, `api/tests/test_resume_e3_integration.py`
- Modify: `api/vte/workflow/build.py`, `nodes.py`, `runner.py`, `api/vte/db/repo.py`

**Interfaces:**
- Produces:
  - `portal.py`: `async issue_token(conn, run_id) -> str` (`secrets.token_urlsafe(32)`, stores SHA-256, `expires_at = now + 14 days`; closes earlier open tokens for the run); `async resolve(conn, token) -> run_id` raising `TokenClosed` (closed, expired, or run not PENDING_VENDOR) or `TokenUnknown`; `async close_for_run(conn, run_id)`.
  - Nodes: `communication_node` — composes and sends the vendor message (issuing a token for PENDING_VENDOR), stores both messages, emits `message_sent`, sets status and `pending_since`, emits `paused {waiting_for: "vendor"|"staff"}` when pending; `await_vendor_node` — only `reply = interrupt({"waiting_for": "vendor"})`, returns `{"vendor_reply": reply}`; `apply_vendor_reply_node` — computes `changed` (`doc:<TYPE>` for each newly classified doc — classification happens here by running extraction on the new docs —, `field:<name>` for each changed field, `graph` if any identifier field changed), merges fields into the stored submission, saves a `VENDOR_NOTE` staff-review check if a note exists (`intake.vendor_note.<attempt>`), increments `attempt`, emits `resumed`, routes back to `intake`.
  - Every stage node uses `should_run` so only affected checks re-run; re-run results carry the new `attempt` and the event payload `rechecked: true`. `intake.required.*` depends on `doc:<TYPE>`; extraction runs only for documents whose `attempt == state.attempt`.
  - `runner.py`: `async resume_vendor(run_id, reply: dict) -> None` — `graph.ainvoke(Command(resume=reply), config)` in a background task; guarded by a per-run `asyncio.Lock` held until the workflow pauses or ends.
  - `routes/portal.py`: `GET /api/portal/{token}` → `{company_name, issues: [{index, kind: "document"|"field", doc_type?, field?, label, text}], expires_at}` built **only** from `vendor_text`, doc types and field names (never evidence); `POST /api/portal/{token}/reply` — multipart `fields` (JSON of field→new value, only fields named in issues), `note` (≤ 2000 chars), files `doc_<index>`; validates each file like `POST /api/runs`; empty / unreadable PDF (pypdf/pypdfium2 can't open, or 0 bytes) is still stored but produces `DOC_UNREADABLE` on re-check; returns 202. Errors: unknown → 404; closed/expired → 410 `{"detail":"This request is closed."}`; run locked/re-checking → 409.
  - `RunDetail` gains `portal_url` (staff only) and `messages`.

- [ ] **Step 1: Failing tests:**
  - `test_resume_e3_integration.py::test_e3_pending_then_reply_then_approved_same_run` — E3 → PENDING_VENDOR, one vendor message with the portal URL; POST reply with `E3_REPLY` file → same `run_id` ends APPROVED; `format.*` checks have `attempt == 1` (not re-run), `intake.required.ADDRESS_PROOF` and `consistency.address_proof_age` have `attempt == 2`; events include `paused`, `vendor_replied`, `resumed`, second `decision`.
  - `test_e2b_reply_with_new_bank_fields_rechecks_graph` — new account fields + new cheque → `consistency.account_holder` and graph checks re-run, run APPROVED, old BankAccount relationship gone.
  - `test_portal_get_never_contains_reference_values` — for E2B and E4-like runs, the JSON contains none of `reference_values(checks)`.
  - **Review Focus 1:** `test_bad_file_reply_keeps_run_pending` — 0-byte PDF and a JPEG of a non-document → 202; after re-check status PENDING_VENDOR with `DOC_UNREADABLE`; a new token/message is issued; 25 MB file → 422.
  - **Review Focus 2:** `test_closed_and_expired_tokens_return_410` (after APPROVED; with `expires_at` in the past); `test_concurrent_reply_returns_409`.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: vendor portal tokens, pause and resume, partial re-check`

### Task 24: Staff review pause and decision

**Files:**
- Modify: `api/vte/workflow/build.py`, `nodes.py`, `runner.py`, `api/vte/routes/runs.py`; Create: `api/tests/test_staff_review_integration.py`

**Interfaces:**
- Produces: `await_staff_node` — only `decision = interrupt({"waiting_for": "staff"})`; `finalize_node` — for staff decisions saves `human_decision = {decision, note, actor, at}`, sets final status, `decided_at`, `set_vendor_status`, sends the vendor the APPROVED/REJECTED template message, closes tokens, emits `staff_decided` then `run_finished`; for rule-decided APPROVED/REJECTED it just finishes. `runner.resume_staff(run_id, payload)`. `POST /api/runs/{id}/staff-decision` body `{decision: "APPROVED"|"REJECTED", note: str (1–2000, required), actor: str (1–100)}` → 202; 409 unless status PENDING_STAFF; 422 on empty note. Rule decision stays stored unchanged beside the human decision.

- [ ] **Step 1: Failing tests:** V22 → PENDING_STAFF; staff approve with note → APPROVED, `rule_decision.status == "PENDING_STAFF"`, `human_decision.actor` set, vendor confirmation message stored; empty note → 422; staff decision on an APPROVED run → 409.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: staff review pause with approve/reject and note`

### Task 25: Portal page and run-page additions

**Files:**
- Create: `web/src/pages/PortalPage.tsx`, `web/src/components/StaffReviewPanel.tsx`, `web/src/components/MessagePanel.tsx`
- Modify: `web/src/pages/RunPage.tsx`

**Interfaces:**
- Produces: `/portal/:token` — minimal, vendor-branded-neutral page: company name, numbered plain-language list of what's needed, per issue an upload slot or an empty field input, optional note, submit → "Thanks — we're checking your documents now." Closed link → friendly closed message. Run page: "Waiting for vendor since <time>" with the portal link (copy button, staff only), vendor + staff messages panel (delivery badge sent/console/failed), staff review panel (Approve / Reject, required note, name field) when PENDING_STAFF, timeline shows paused → replied → re-checked steps and "re-checked" badges on checks.

- [ ] **Step 1:** Build. Verify in browser: E3 end to end — run page shows pending + link, open link in a new tab, upload the E3 reply file, run page updates live to APPROVED. V22 — approve with note from the run page.
- [ ] **Step 2: Commit** `feat(web): vendor portal and staff review UI`
- [ ] **Phase 5 gate:** demo E3, E2B and a staff approval; update Progress; stop.

---

# Phase 6 — Document integrity + sanctions

*Done when:* E4 is REJECTED with the right staff-only evidence and its vendor message reveals no reference values; sanctions eval cases behave per ground truth.

### Task 26: Document integrity stage

**Files:**
- Create: `api/vte/checks/integrity.py`, `api/tests/test_integrity.py`
- Modify: `api/vte/workflow/build.py` (integrity node after consistency)

**Interfaces:**
- Produces: `integrity_checks(submission, documents, extractions) -> list[CheckResult]`:
  - `integrity.metadata.<doc_id>` — PDF `/Producer` or `/Creator` matches `EDITING_SOFTWARE = ["photoshop", "gimp", "illustrator", "canva", "ilovepdf", "pdf-xchange editor", "foxit phantompdf", "sejda"]` (case-insensitive), or ModDate > CreationDate by more than 1 day, or image EXIF `Software` matches → `EDIT_METADATA` (staff_review, never more).
  - `integrity.registry_gstin` (India) — registry row found by `find_by_name_and_pincode(trade/legal name, pincode)` whose GSTIN ≠ GSTIN printed on the certificate (both normalised) → `REGISTRY_GSTIN_MISMATCH` (hard_fail), evidence: printed value (extracted) and registry value (`reference_value`); skipped if the certificate GSTIN is low-confidence (then it's staff review via extraction).

- [ ] **Step 1: Failing tests:** E4 → `REGISTRY_GSTIN_MISMATCH` + `EDIT_METADATA`, `decide` → REJECTED; V22 → only `EDIT_METADATA` → PENDING_STAFF; HP → both ok; E4 vendor message (template and LLM paths) passes the leak guard and contains no GSTIN.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: document integrity signals and registry GSTIN mismatch`

### Task 27: Sanctions screening stage

**Files:**
- Modify: `api/vte/checks/sanctions.py`, `api/vte/workflow/build.py` (sanctions node after integrity); Create: `api/tests/test_sanctions.py`

**Interfaces:**
- Produces: `class SanctionsIndex` built once from `load_watchlist()` (names and aliases both indexed) (normalised names, blocked by first-token for speed); `screen(name) -> list[Match(entry, score)]` using `rapidfuzz.fuzz.token_sort_ratio` on normalised names; `sanctions_checks(submission) -> list[CheckResult]` for `sanctions.vendor` (legal name) and `sanctions.signatory`: best score ≥ **92** → `SANCTIONS_HIT` (hard_fail); **85–91** → `SANCTIONS_POSSIBLE` (staff_review); else ok. Evidence `reference_value` = watchlist name + source (UN / MHA UAPA) + ref + program (staff only).

- [ ] **Step 1: Failing tests:** V09 → `SANCTIONS_HIT`; V10 → `SANCTIONS_POSSIBLE`; HP, E2A → ok; screening 1 name against the full list takes < 200 ms.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3: Commit** `feat: UN + MHA UAPA watchlist screening`
- [ ] **Phase 6 gate:** demo E4 (staff view vs vendor message side by side), update Progress, stop.

---

# Phase 7 — Dashboard + evaluation

*Done when:* `python -m eval.run` runs all 25 vendors and the dashboard shows accuracy and false-rejection rate.

### Task 28: Dashboard API and page

**Files:**
- Create: `api/vte/routes/dashboard.py`, `api/tests/test_dashboard_integration.py`, `web/src/pages/DashboardPage.tsx`

**Interfaces:**
- Produces: `GET /api/dashboard/summary` (dataset `demo` only; evaluation runs excluded) → `{counts: {APPROVED, PENDING_VENDOR, PENDING_STAFF, REJECTED, RUNNING, ERROR}, pending: [{run_id, company, status, waiting_since, waiting_hours}], top_stuck_reasons: [{issue_code, label, count}] (issue codes behind PENDING decisions, top 5), avg_hours_to_approval: float|null (submission → final APPROVED, by rules or staff)}`. Page `/dashboard`: tabs **Vendors** (count tiles, table with status filter + search, row → run page; PENDING split into "awaiting vendor" / "awaiting staff"), **Pending** (oldest first with wait time), **Insights** (stuck reasons bar list, average time to approval), **Evaluation** (Task 29).

- [ ] **Step 1: Failing test:** seed runs (two approved with known timestamps, one pending vendor, one pending staff) → counts, ordering of pending, `avg_hours_to_approval` exact.
- [ ] **Step 2:** Run → FAIL; implement API; run → PASS. Build page; verify in browser after running HP, E1, E3.
- [ ] **Step 3: Commit** `feat: dashboard`

### Task 29: Evaluation runner and Evaluation tab

**Files:**
- Create: `api/eval/__init__.py`, `api/eval/run.py`, `api/eval/metrics.py`, `api/vte/routes/eval.py`, `api/tests/test_metrics.py`, `web/src/components/EvalTab.tsx`

**Interfaces:**
- Produces:
  - `metrics.compute(rows: list[EvalRow(id, expected, got, expected_codes, got_codes, seconds)]) -> EvalMetrics` with `accuracy`, `false_rejection_rate` = (#expected ≠ REJECTED and got REJECTED) / (#expected ≠ REJECTED), `false_approval_rate` = (#expected ≠ APPROVED and got APPROVED)/(#expected ≠ APPROVED), `per_code: {code: {precision, recall, support}}` for codes with support ≥ 1, `avg_seconds`, `confusion: {expected: {got: n}}`.
  - `python -m eval.run [--llm cache|live] [--only ID,...]` — re-seeds Neo4j dataset `eval`, deletes previous `eval` runs, runs each vendor through the real workflow (dataset `eval`) **to its first decision** (no portal replies), compares against `ground_truth.json`, prints a table + metrics, stores an `eval_runs` row. `cache` uses `DEMO_CACHE=on` with recorded responses (falls back to the fake provider truth index when a response isn't recorded, and says so in the output); `live` uses Gemini through the rate limiter.
  - `GET /api/eval/latest` → latest `eval_runs` row. Evaluation tab: accuracy, false-rejection rate (highlighted, explained as "the costly error"), false-approval rate, per-check table, per-vendor rows with expected vs got and mismatches highlighted, when it ran and in which mode.

- [ ] **Step 1: Failing tests** `test_metrics.py`: hand-built 4-row case → exact accuracy 0.75, FRR 0.5 etc.; codes precision/recall exact.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS. Run `python -m eval.run --llm cache` → all 25 rows; investigate any mismatch (fix rules or generator, never the ground truth unless the table above is wrong — then ask the owner).
- [ ] **Step 3:** Build the tab; verify in browser.
- [ ] **Step 4: Commit** `feat: evaluation harness and evaluation tab`
- [ ] **Phase 7 gate:** show eval output and the tab, update Progress, stop.

---

# Phase 8 — Hardening, deploy, demo prep

*Done when:* a fresh clone plus documented commands reproduces the full demo, and the hosted link works.

### Task 30: Demo cache recording, error states, startup recovery

**Files:**
- Create: `api/scripts/record_demo_cache.py`, `api/tests/test_recovery_integration.py`
- Modify: `api/vte/main.py` (lifespan recovery), `api/vte/workflow/runner.py` (rerun), `api/vte/routes/runs.py` (`POST /api/runs/{id}/rerun`), `web/src/pages/RunPage.tsx`

**Interfaces:**
- Produces: `python -m scripts.record_demo_cache` — with `GEMINI_API_KEY`, runs extraction and message writing for every document and message of HP, E1, E2A, E2B, E3 (+ reply), E4 in `record` mode into `api/vte/data/llm_cache/` (committed). On startup, runs in RUNNING/QUEUED → INTERRUPTED with an `error` event "Server restarted during this run"; `rerun` starts a fresh thread for the same run (`attempt + 1`, `changed=None`) — allowed only for INTERRUPTED/ERROR (else 409). `RateLimited.on_wait` emits `rate_limited {seconds}`; the run page shows "Rate-limited by the AI provider, retrying in Ns". Run page shows ERROR/INTERRUPTED with the message and a Re-run button.

- [ ] **Step 1: Failing tests:** `test_startup_marks_running_as_interrupted`; `test_rerun_only_for_interrupted_or_error` (409 otherwise); `test_demo_scenarios_run_offline_with_cache` — with `LLM_PROVIDER=gemini`, no key, `DEMO_CACHE=on`, all six demo scenarios reach their expected first decision.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS. Record the cache (needs key) and commit it.
- [ ] **Step 3: Commit** `feat: demo cache, rate-limit and error states, startup recovery`

### Task 31: Playwright smoke test

**Files:**
- Create: `web/playwright.config.ts`, `web/e2e/smoke.spec.ts`

**Interfaces:**
- Produces: `npm run e2e` against a running stack (`docker compose up`, `LLM_PROVIDER=fake`): (1) dashboard loads; (2) load demo HP → run page shows `APPROVED` within 60 s and all nine stages reached a final state; (3) E3 → PENDING → open the portal link shown on the run page → upload `synth_out/scenarios/E3/reply/*` → run page shows APPROVED; (4) E1 → REJECTED and the graph panel is visible.

- [ ] **Step 1:** Write the spec; run `npm run e2e` → all pass. Add an `e2e` job to CI using docker compose.
- [ ] **Step 2: Commit** `test: playwright smoke covering HP, E3, E1`

### Task 32: Production image and hosted deploy

**Files:**
- Modify: `api/Dockerfile` (multi-stage: build `web/` with node:22, copy `web/dist` into the image; FastAPI serves it at `/` with SPA fallback for non-`/api` paths), `api/vte/main.py`; Create: `DEPLOY.md`

- [ ] **Step 1: Failing test** `test_spa_fallback` — with a dummy `dist/index.html`, `GET /runs/abc` returns it; `GET /api/health` unaffected.
- [ ] **Step 2:** Implement; run → PASS; `docker build` the production image and run it against compose postgres/neo4j → full flow works on one port.
- [ ] **Step 3: Choose hosting with the owner** (deferred decision). Present the options for the built stack (one container + Postgres + Neo4j), recommend one, wait for the choice, then deploy, set env vars (owner pastes secrets), run `reset_demo` remotely, run HP/E1/E3 on the hosted link. Record in `DECISIONS.md` and `DEPLOY.md`.
- [ ] **Step 4: Commit** `chore: production image, SPA serving, deploy notes`

### Task 33: README, DEMO.md, final DECISIONS

**Files:**
- Create: `README.md`, `DEMO.md`; Modify: `DECISIONS.md`, `PLAN.md` (Progress)

- [ ] **Step 1:** `README.md`: what it is (one paragraph for a procurement buyer), the AI/rules split, architecture diagram (copy from this plan), setup on a fresh clone (Windows + Docker commands), running tests/eval/reset, configuration table, the decision rules and graph weights, limitations (no staff login, mock registry, Resend sandbox, in-process runs stop on restart), what I'd build next, Udyam Digital credit.
- [ ] **Step 2:** `DEMO.md`: pre-flight checklist (reset demo, warm the host, Neo4j resumed, `DEMO_CACHE=on`), interview order HP → E2A → E2B → E1 → E3 (with portal reply) → E4, what to click and what to say at each step, the evaluation tab as the closer, recovery plan per failure (LLM down → cache; email down → portal link on run page; host down → local `docker compose up`; mid-run restart → Re-run). **5-minute video script:** timed sections (0:00 problem, 0:30 HP live, 2:00 E1 graph, 3:00 E3 pause/resume, 4:15 eval tab + AI/rules split, 4:45 close).
- [ ] **Step 3:** Fresh-clone check: clone into a temp folder, follow README exactly, run the Playwright smoke → passes.
- [ ] **Step 4: Commit** `docs: README, demo runbook with video script, decisions`
- [ ] **Phase 8 gate:** walk the owner through `DEMO.md`; update Progress; done.
