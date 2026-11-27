# Vendor Trust Engine — Design

**Date:** 2026-11-27
**Status:** Draft, awaiting approval
**Source material:** `ASA Case Study — Candidate Guide.pdf` (the brief), `PS2_master_prompt.md` (the owner's detailed spec). Where this document and the master prompt disagree, this document wins; where this document is silent, the master prompt is the reference.

---

## 1. Intent and why

This is a take-home case study for an AI Solutions Analyst placement round, problem statement **PS-2: Vendor onboarding — from submission to approval**. A procurement team receives vendor submissions; the process checks each one and returns **APPROVED / PENDING / REJECTED** with every reason visible and linked to evidence. For anything not approved, it tells the vendor what's needed and continues automatically when the vendor replies.

Graders judge three things (from the guide): whether the process actually runs on real inputs, the judgment behind the design, and how clearly it's explained to a non-technical buyer. The UI is graded: they expect a **live run view** (each stage as it executes) and a **dashboard** (history, status, outputs across runs).

Many candidates will build the same problem as "LLM reads a form → if-statements → status badge." This build stands out through three signature capabilities, each built deeply and reliably:

1. **Cross-vendor fraud checks** via a vendor relationship graph (Neo4j), with the linking path shown visually.
2. **Pause and resume with the vendor**: a specific request goes out by email with a portal link; the vendor's upload resumes the *same* run, re-checking only what's affected.
3. **Decisions you can check and measure**: the LLM only reads documents and writes messages; fixed rules make every decision; an evaluation harness reports accuracy and false-rejection rate.

**Success** = the owner runs the happy path plus four edge cases live in the interview, every time, and can explain every decision. **Demo reliability beats feature count.**

## 2. Deliverables

From the guide, due on Day 7:
1. A link to the working process (live and runnable).
2. A 5-minute demo video (happy path live + at least one edge case, narrated).

Plus the live interview demo afterwards.

Repo deliverables: working app, tests, `README.md`, `DECISIONS.md` (decision | why | alternative considered, kept current throughout), `DEMO.md` (interview run order, talking points per step, recovery plan if something fails live, **and a script for the 5-minute video**).

## 3. Goals

- Full scope of the master prompt: all nine pipeline stages, all three signature capabilities, the five demo scenarios, the ~25-vendor evaluation set, dashboard + evaluation tab, Playwright smoke test, hosted deploy. **Nothing is cut.**
- Every check produces a structured, inspectable result with evidence.
- The five demo scenarios work every time, including with the LLM provider unavailable (cached mode).
- A fresh clone plus documented commands reproduces the full demo.

## 4. Non-goals

- Real government registry or bank verification APIs (registry is a local mock; sanctions list is a local snapshot).
- Multi-tenant auth, staff login, roles. The staff UI is open; the vendor portal is protected only by its unguessable token link.
- Scaling beyond demo volume (dozens of runs).
- Unrequested features or refactors beyond this document (owner's non-negotiable #6). Proposed changes are raised and wait for approval.

## 5. Anti-goals (would be failure even if it "works")

- The LLM deciding approve/reject, or any decision that can't be traced to named checks.
- Auto-rejecting on uncertainty. Low confidence → PENDING, never REJECTED.
- Leaking reference values (registry data, other vendors' details) to the vendor, in the portal or in email.
- A demo that depends on a flaky external: live LLM, live email, live sanctions fetch.
- A generic "AI dashboard" look; UI a procurement buyer can't read.
- Secrets in the repo.

## 6. Constraints

- **Time:** one week total (Day 1 pick, Days 2–6 build, Day 7 submit). The owner judges scope is achievable; build phase by phase and stop for approval after each.
- **Machine:** Windows 11. Installed: Docker 29.8, Python 3.13.5, Node 22.17, npm 10.9, git 2.52, Tesseract 5.4 (`C:\Program Files\Tesseract-OCR`, on user PATH, `eng` + `osd` data). Repo initialised at `C:\Zamp` (no commits yet). GNU `make` is likely absent — every command must have a `python -m ...` / npm entry point; a Makefile is optional sugar.
- **LLM:** Google Gemini via the official `google-genai` Python SDK. API key from Google AI Studio (free tier), supplied later by the owner as `GEMINI_API_KEY` in `.env`; it is not needed until Phase 2. Free-tier rate limits are a real constraint (see §9.4).
- **Email:** Resend. Without a verified domain, Resend only delivers to the account owner's own address — acceptable, since the owner plays the vendor in the demo.
- **Hosting:** **deferred** by the owner until the stack is built; decided at Phase 8. The design must therefore stay host-agnostic (see §8.9).
- **Prior work:** the owner co-built Udyam Digital (`https://github.com/adityamalik24/udyam-digital`), whose `core/kyc/` has GSTIN checksum, PAN-from-GSTIN, Tesseract preprocessing (deskew, blur detection), registry cross-checks, file-edit forensics. Small functions may be adapted **with a credit comment and a README note**; anything larger than a single function needs the owner's OK first.

## 7. Approaches considered (for how a run executes, streams live, and pauses)

| Option | Summary | Trade-off |
|---|---|---|
| **A. In-process (chosen)** | FastAPI starts each LangGraph run as a background asyncio task. Each stage writes events to Postgres; the live view replays stored events, then tails new ones over SSE. Vendor upload resumes the same run from LangGraph's Postgres checkpointer. | Fewest moving parts: one service + Postgres + Neo4j. If the API restarts mid-run, that in-flight run stops (paused runs are safe — they're checkpointed). |
| B. Separate worker + queue | Redis + worker process. | Runs survive API restarts; two more pieces to deploy and debug; nothing gained at demo volume. |
| C. LangGraph Platform/Server | Managed streaming and resume. | Adds a hosted dependency and hides the mechanics the owner needs to explain in the interview. |

**Owner picked A.** Within A, **Postgres (not SQLite)** holds both app data and LangGraph checkpoints — same effort locally under Docker, and survives hosts that wipe local disk.

## 8. Decided design

Items marked **(owner)** were decided by the owner. Items marked **(my call)** are proposals the owner can overturn while reviewing this document.

### 8.1 Stack

- **Backend (owner):** Python, FastAPI, LangGraph with checkpointer, Pydantic schemas everywhere.
- **Graph DB (owner):** Neo4j — Docker locally; hosted instance decided with hosting.
- **App DB (owner):** Postgres for runs, checks, events, messages, documents. LangGraph checkpoints via its Postgres saver.
- **LLM (owner):** Gemini, all calls behind one module (`llm/`) with a provider interface so a provider can be swapped by env var. Model name from `GEMINI_MODEL`; the builder picks the default once a key exists by listing models available to it (prefer the strongest vision-capable model the free tier allows).
- **OCR (owner):** Tesseract via pytesseract, fallback and cross-check.
- **Frontend (owner):** React + Vite + TypeScript + Tailwind. Use the frontend-design skill; professional, readable by a non-technical buyer.
- **Live updates (owner):** SSE.
- **Email (owner):** Resend, set by env var, with console/log fallback.
- **Tests (owner):** pytest for rules, validators, decision engine and graph checks; one end-to-end test per demo scenario; Playwright smoke test for the UI.
- **Graph visualisation (my call):** Cytoscape.js with a fixed layout (e.g. breadth-first/concentric) rather than a force-directed graph — the subgraph stays still and readable while the owner talks over it.

### 8.2 Run execution and live streaming (approach A)

- A run = one vendor submission's journey. `run_id` is also the LangGraph `thread_id`.
- `POST /runs` stores the submission + documents, creates the run row, and schedules the LangGraph invocation as a background task; returns `run_id` immediately.
- Every node emits events (`stage_started`, `check_result`, `stage_finished`, `paused`, `resumed`, `decision`, `message_sent`, `error`) through one emitter that (1) inserts into a `run_events` table with a monotonically increasing id and (2) pushes to an in-process per-run asyncio queue.
- `GET /runs/{id}/events` (SSE) first replays stored events after `Last-Event-ID`, then streams live ones. Reconnects and late page loads therefore always show the full history.
- **Startup recovery (my call):** on API start, any run left in a `running` state is marked `interrupted` with a visible error and a "re-run" action, rather than silently hanging.

### 8.3 Pipeline stages

Each stage appears in the live view with pending → running → pass/warn/fail, a duration, and a one-line result. Full detail per stage is in the master prompt (§ "Pipeline stages"); the decisions that matter:

1. **Intake.** Form fields (company name, legal name, country, PAN, GSTIN, bank account, IFSC, account-holder name, address, phone, email, signatory) + documents (GST certificate, PAN card, cancelled cheque / bank letter, address proof). PDF and images. **Document type is identified from content**, not file name: the extraction call returns a `doc_type`; Tesseract keyword cues cross-check it.
2. **Extraction.** Gemini reads each document into a fixed per-type Pydantic schema via structured output. **Confidence per field (my call):** the model's self-reported confidence is not trusted on its own; it is combined with an OCR agreement check — if Tesseract's text contains the normalised extracted value, confidence holds; if OCR disagrees or can't find it, the field is downgraded and flagged. Fields below threshold are flagged "low confidence" and never used as hard evidence.
3. **Format validation (fixed rules).** GSTIN checksum, PAN structure, PAN-inside-GSTIN match, IFSC format, Indian phone and pincode. One non-Indian path: **EU VAT format + IBAN check digits** for a vendor claiming an EU country — covers "tax ID format wrong for the country they claim to be in."
4. **Consistency (rules + fuzzy matching).** Form vs documents; account-holder vs legal name (normalise: strip Pvt/Ltd/Private/Limited, punctuation, case; token-set ratio); bank account in an individual's name for a company vendor → PENDING with a specific request; mock GST registry lookup (status Active/Cancelled/Suspended, legal name, address); document age (address proof > 90 days → PENDING).
5. **Document integrity.** Editing-software metadata, PDF modified after creation → **staff review signals only, never reject on their own**. GSTIN printed on the certificate differing from the registry record for the same trade name and address → **hard reject**.
6. **Sanctions / watchlist screening (owner: Indian sources).** Fuzzy match vendor and signatory names against a local watchlist built from (a) the **UN Security Council Consolidated List** (official XML from un.org; enforced in India under UAPA s.51A) and (b) **MHA's UAPA lists** — banned organisations (First Schedule) and designated individual terrorists (Fourth Schedule), transcribed from mha.gov.in with source URLs. Bundled in the repo; downloaded once in Phase 1 (owner approved); never fetched at runtime. This replaces the US OFAC list from the master prompt.
7. **Graph check.** See §8.5.
8. **Decision engine.** See §8.4.
9. **Communication.** LLM writes the vendor-facing wording around fixed facts (issue codes come from rules), plus a staff summary; sends; pauses. See §8.6.

### 8.4 Check results and the decision engine

Every check returns:

```
{check_id, stage, status: pass|warn|fail, severity, hard: bool,
 vendor_action: optional issue code (what the vendor must fix),
 evidence: {document, field, extracted_value, reference_value (staff only), confidence},
 rule_text}
```

Decision rules (explicit, documented in README and `DECISIONS.md`):

1. Any **hard fail** (cancelled/suspended GSTIN, registry GSTIN mismatch, sanctions hit above threshold, bank account or PAN shared with a REJECTED vendor) → **REJECTED**.
2. Else any check with a **vendor action** (missing/stale document, name mismatch needing explanation, format error) → **PENDING — awaiting vendor**.
3. Else any **staff-review signal** (low-confidence field, integrity metadata, medium-severity graph link, GSTIN not found in the registry, a vendor's free-text note) → **PENDING — awaiting staff review**.
4. Else → **APPROVED**.

If a run has both vendor actions and staff-review signals, it waits for the vendor first; after the vendor replies and the re-check runs, any remaining staff-review signals then put it into staff review.

**Staff review (owner).** A run in "awaiting staff review" pauses with a second kind of LangGraph `interrupt()` (`await_staff`). The run detail page shows **Approve** and **Reject** buttons, each requiring a note. The button resumes the same run, which ends APPROVED or REJECTED. The record keeps both decisions side by side: the **rule decision** (PENDING — staff review, with its reasons) and the **human decision** (who acted — free-text name, since there is no login — the note and the time). The timeline shows the staff step. Staff actions apply only to runs awaiting staff review; overriding a rule-made REJECTED or APPROVED is out of scope.

**Ground truth (my call):** the evaluation set's "expected outcome" is the **rule decision** (APPROVED / PENDING_VENDOR / PENDING_STAFF / REJECTED). Human decisions aren't part of evaluation.

A **risk score (0–100)** with an itemised breakdown (each contributing check and its weight) is shown alongside. The score explains; the rules decide. The UI states the split plainly: "AI reads documents and writes messages. Fixed rules make every decision."

### 8.5 Vendor relationship graph (signature capability 1)

- Nodes: `Vendor`, `BankAccount`, `PAN`, `GSTIN`, `Address`, `Phone`, `EmailDomain`, `Signatory`. Relationships such as `PAYS_TO`, `HAS_PAN`, `HAS_GSTIN`, `REGISTERED_AT`, `REACHABLE_AT`, `USES_DOMAIN`, `SIGNED_BY`. Identifier nodes are keyed by a normalised value; bank account keyed by IFSC + account number, displayed masked (`****4417`).
- Every submission is written to the graph before the graph check runs; the vendor node carries its current status.
- The check finds shared identifiers with any other vendor and returns each link with its path (`NewVendor → BankAccount ****4417 ← RejectedVendor`).
- **Severity weights (my call; documented in `DECISIONS.md`):** bank account 1.0, PAN 0.9, GSTIN 0.9, signatory 0.5, phone 0.4, address 0.3, email domain 0.2. Free-mail domains (gmail etc.) are ignored. Addresses flagged in seed data as known registered-agent / shared-office addresses drop to 0.1. Bank account or PAN shared with a **REJECTED** vendor = hard fail; shared with an approved/under-review vendor = staff-review signal; lower-weight links only add to the risk score.
- The run page shows the subgraph during and after the graph stage.
- **Vendor identity across runs (my call):** a submission whose normalised GSTIN + legal name match an existing `Vendor` node is the **same vendor** (a resubmission): its node is updated, not duplicated, and links from a vendor to its own earlier identifiers are ignored. So any demo scenario can be run twice without a reset.
- **Graph separation (my call):** every node carries a `dataset` property (`demo` or `eval`), and all graph queries are scoped to one dataset. Seed vendors (including the rejected ones) are loaded into both. The evaluation harness clears and re-seeds the `eval` dataset at the start of every run, so results don't depend on run order or on demo activity. `reset-demo` clears and re-seeds `demo` only.

### 8.6 Pause and resume with the vendor (signature capability 2)

- On PENDING — awaiting vendor, the communication node writes one specific, actionable request per issue: names the document and the exact problem, **never the reference value**. A guard function checks the outgoing message text against every staff-only reference value in the run and blocks sending if any appears (a deterministic backstop for the LLM wording).
- Email via Resend (env-configured) with a console/log fallback; the message and its delivery status are stored and shown on the run page either way.
- **Portal link (my call):** random 32-byte token, stored hashed, bound to one run, expires after 14 days, usable for multiple uploads until the run leaves PENDING.
- **What the vendor can send (owner):** the portal lists each open issue in plain language, with the right input for it: an **upload slot** for document issues (missing, stale or unreadable document), **empty form fields** for field issues (e.g. a mistyped PAN, or new bank account number + IFSC + account-holder name for E2(b)), and an **optional free-text note**. Fields are never prefilled with registry or reference values. A vendor note can't be judged by rules, so its presence adds a staff-review signal; it is shown to staff on the run page.
- The graph pauses with LangGraph `interrupt()` in an `await_vendor` node. Portal submit → API resumes the same thread with the new document ids, changed field values and note.
- **Partial re-check (my call):** each check declares the documents **and form fields** it depends on. On resume, only new documents are extracted, only checks whose inputs changed (new documents or changed fields) re-run, the graph is updated and re-queried if identifiers changed, and the decision engine always re-runs. Re-run checks are marked "re-checked" in the timeline.
- Timeline on the run page: submitted → pending (reasons) → request sent → vendor replied → re-checked → final decision.

### 8.7 Demo scenarios and data

Exactly as in the master prompt: **HP** (clean → APPROVED), **E1** fraud ring (passes everything, bank account shared with a REJECTED vendor → REJECTED with graph path), **E2** name mismatch ((a) legal-suffix variation passes; (b) account in director's own name → PENDING with specific request), **E3** missing address proof → PENDING → vendor uploads via portal → APPROVED in the same run, **E4** edited GST certificate (GSTIN differs from registry + editing metadata → REJECTED; staff see why; vendor message reveals nothing).

Synthetic data: mock GST registry, UN + MHA UAPA watchlist snapshot, document generator (PDF/PNG, varied layouts, a few rotated/blurred/edited), pre-seeded graph vendors including rejected ones, ~25 evaluation vendors with a ground-truth file (expected outcome + issue codes). The 5 demo scenarios are part of the 25. A **`reset-demo`** command restores the known starting state (Postgres, Neo4j, generated files).

### 8.8 Evaluation (signature capability 3)

- `python -m eval.run` runs all ~25 vendors and reports decision accuracy, **false-rejection rate** (separately — rejecting a legitimate vendor is the costly error), per-check precision/recall where meaningful, average run time. Results are stored and shown on the dashboard's Evaluation tab.
- **LLM mode for eval (my call):** `--llm live` (real Gemini, throttled to the free-tier rate limit) or `--llm cache` (replays recorded extraction responses). Cache mode lets the rules be re-evaluated in seconds; live mode measures extraction too.

### 8.9 Reliability and host-agnostic constraints

- **`DEMO_CACHE=on`:** LLM responses for the five demo scenarios are recorded and replayed, so rate limits or outages can't break the interview.
- LLM calls have timeouts, retries with exponential back-off on rate-limit errors, and a clear error state in the UI if they ultimately fail.
- A fake LLM provider returns fixed answers so all tests run without a key.
- **Real inputs on the live link (my call):** the process must cope with documents nobody seeded. A GSTIN not in the mock registry → staff-review signal ("not found in registry"), never a rejection. Gemini calls are limited to one at a time across the app, and a run waiting on a rate limit shows "rate-limited, retrying" in its timeline. Because Resend can only deliver to the owner's address, the **vendor portal link is shown to staff on the run page** (the token is a capability; staff UI is already open, so this adds no new exposure beyond what the no-login staff UI already has — noted as a limitation in the README).
- **Host-agnostic (because hosting is deferred):** one Docker image for the API that also serves the built frontend in production; all config from environment variables; **uploaded documents stored in Postgres** (not local disk); Neo4j reached by URI. Docker Compose locally runs api, web (Vite dev), postgres, neo4j.

### 8.10 UI

Submission page (form, uploads, "load demo scenario" dropdown); live run view (vertical stage timeline, expandable checks with evidence, graph panel); run detail (decision, risk breakdown, all checks with evidence and source document, vendor message sent, portal link, staff Approve/Reject with note when awaiting staff review, full timeline); dashboard (all vendors with status filters — PENDING split into awaiting vendor / awaiting staff — counts by status, pending items with wait time, most common stuck reasons, average time to approval measured from submission to final APPROVED whether by rules or by staff, Evaluation tab); vendor portal (plain-language list of what's needed, upload slots, correctable fields, optional note). Staff views show reference values; the portal never does.

### 8.11 How the build proceeds

Phases 0–8 exactly as in the master prompt, each with its "done when" criterion. After each phase: run the tests and show results, explain how to run and see it, update progress and `DECISIONS.md`, then **stop and wait for the owner's go-ahead**. Phase 8 additionally: choose and set up hosting with the owner, and write the video script in `DEMO.md`.

## 9. Left to the builder

- Folder structure, exact table schemas, API route shapes, LangGraph state fields (to be laid out in the implementation plan).
- Python version inside the Docker image (3.11+), dependency tool (pip/uv), lint/format setup.
- Visual design details within the frontend-design guidance.
- Exact fuzzy-match and confidence thresholds, tuned against the evaluation set and recorded in `DECISIONS.md`.
- Document generator layouts and libraries.
