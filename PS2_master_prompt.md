# Master Prompt — PS-2 Vendor Onboarding (ASA Case Study)

> Paste everything below into Claude Code in plan mode, with `ASA_Case_Study___Candidate_Guide.pdf` attached.

---

## Who I am and what this is

I'm building a take-home case study for an **AI Solutions Analyst** placement round. The attached PDF is the official candidate guide. Read it fully before planning. I've picked **PS-2: Vendor onboarding — from submission to approval**.

I have **one week**. The deliverable must be a **live, runnable process** (not a mockup) with:
- an intuitive UI,
- a **live run view** that shows each stage as it runs, and
- a **dashboard** with history, status and outputs across runs.

I'll demo it live in an interview: the happy path plus 4 edge cases. **Demo reliability matters more than feature count.** A process that handles a few scenarios deeply beats one that half-handles many.

Many other candidates are building the same problem statement. Most will submit "LLM reads a form → if-statements → status badge." Mine needs to stand out through **three signature capabilities**, built deeply and reliably.

---

## The product: "Vendor Trust Engine" (working name)

A procurement team receives vendor onboarding submissions. The system checks each one and returns **APPROVED / PENDING / REJECTED**, with every reason visible and linked to evidence. For anything not approved, it tells the vendor exactly what's needed and **continues automatically when the vendor replies**.

### Signature capability 1 — Fraud checks across vendors (vendor relationship graph)
- Every submission is written to **Neo4j** as nodes: `Vendor`, `BankAccount`, `PAN`, `GSTIN`, `Address`, `Phone`, `EmailDomain`, `Signatory`, linked by relationships (`PAYS_TO`, `REGISTERED_AT`, `SIGNED_BY`, ...).
- Before deciding, the process runs graph queries: does this vendor share a bank account, PAN, phone, address or signatory with any existing vendor, **especially one that's REJECTED or under review**?
- Shared identifiers produce a risk signal with a **visible path** (e.g. `NewVendor → BankAccount ****4417 ← RejectedVendor`).
- The UI shows that subgraph visually (react-force-graph, Cytoscape or similar) on the run page.
- Not every link is fraud. Treat a shared registered-agent address or a shared corporate email domain from a parent group as lower severity than a shared bank account. Use explicit, documented severity weights.

### Signature capability 2 — Pause and resume with the vendor
- When the outcome is PENDING, the system writes a **specific, actionable request** for each issue. It names the document and the exact problem, and **never reveals the registry or reference values** (a fraudster shouldn't learn what the document should say).
- The request goes out by **real email** (SMTP or Resend, set by env var, with a console/log fallback so the demo never depends on email working) and includes a **unique vendor portal link**.
- The vendor portal lets the vendor upload the missing or corrected document(s).
- The workflow is a **LangGraph graph with a checkpointer** (SQLite or Postgres saver), using an interrupt/human-input pattern. When the vendor resubmits, the **same run continues**, re-checks only what's affected, and updates the status.
- The run history shows the full timeline: submitted → pending (reasons) → request sent → vendor replied → re-checked → approved.

### Signature capability 3 — Decisions you can check and measure
- **A clear split, stated in the UI:** the AI reads messy documents and writes vendor messages. **Fixed rules make every decision.** The LLM never decides approve/reject.
- Every check produces a structured result: `{check_id, status: pass|warn|fail, severity, evidence: {document, field, extracted_value, reference_value (staff only)}, rule_text}`.
- Staff can click any check to see the evidence and the source document.
- **Evaluation harness:** a set of ~25 synthetic vendors, each with a known correct outcome and known issue codes. A command (`make eval` or `python -m eval.run`) runs them all and reports:
  - decision accuracy,
  - **false-rejection rate** (rejecting a legitimate vendor is the costly error; measure it separately),
  - per-check precision/recall where meaningful,
  - average run time.
- The dashboard has an "Evaluation" tab showing the latest results.

---

## Pipeline stages (each one shows live in the run view)

1. **Intake.** Structured form fields (company name, legal name, country, PAN, GSTIN, bank account number, IFSC, account-holder name, address, phone, email, signatory name) plus uploaded documents (GST certificate, PAN card, cancelled cheque or bank letter, address proof). Accept PDF and images. Identify document type from content, not file name.
2. **Extraction.** A vision LLM extracts fields from each document into a fixed schema (structured output / tool call), with a **confidence score per field**. Use Tesseract OCR as a fallback or cross-check. Low-confidence fields are flagged, not trusted.
3. **Format validation (fixed rules).** GSTIN checksum, PAN structure, and the PAN-inside-GSTIN match; IFSC format; Indian phone and pincode format. Include **one non-Indian path** (EU VAT format or IBAN check digits) to cover the brief's "tax ID format wrong for the country they claim to be in."
4. **Consistency checks (fixed rules + fuzzy matching).**
   - Form vs documents: does every form field match what's printed on the documents?
   - **Account-holder name vs legal name**, using normalised fuzzy matching (strip Pvt/Ltd/Private/Limited, punctuation, case; token-set ratio). "Sharma Traders Pvt Ltd" ≈ "SHARMA TRADERS PRIVATE LIMITED" should pass. A bank account in a person's own name for a company vendor → PENDING with a specific request.
   - Registry lookup against a **mock GST registry** (CSV/SQLite I create): status (Active/Cancelled/Suspended), legal name, address.
   - Document age, e.g. an address proof older than 90 days.
5. **Document integrity signals.** File metadata showing editing software, or a PDF modified after creation. These are **review signals for staff**; on their own they never reject. A **GSTIN that differs from the registry** for the same trade name and address is a hard reject.
6. **Sanctions screening.** Fuzzy match the vendor and signatory names against a local snapshot of the public US sanctions list (OFAC SDN CSV, bundled in the repo, not fetched live during the demo).
7. **Graph check** (capability 1).
8. **Decision engine.** Turns all check results into APPROVED / PENDING / REJECTED using explicit, documented rules. REJECTED needs hard evidence (cancelled GSTIN, registry mismatch, sanctions hit, shared bank account with a rejected vendor). Anything uncertain → PENDING, never auto-reject. Output a **risk score with an itemised breakdown**.
9. **Communication.** Writes the vendor-facing message (LLM wording around fixed facts; issue codes come from the rules) plus a staff-facing summary. Sends it and pauses (capability 2).

---

## Demo scenarios (must work every time; build seed data for each)

| # | Scenario | Expected outcome | What it shows |
|---|---|---|---|
| HP | Clean vendor, all documents consistent | APPROVED | Basic path end to end |
| E1 | **Fraud ring:** passes every single check, but its bank account matches a previously REJECTED vendor | REJECTED, graph path shown | Signature capability 1 |
| E2 | **Name mismatch:** (a) legal-suffix variation → passes; (b) bank account in the director's own name → PENDING with a specific request | Mixed | Judgment: not every mismatch is fraud |
| E3 | **Missing/stale document → vendor replies:** address proof missing → PENDING → vendor uploads it through the portal → run continues → APPROVED | PENDING → APPROVED | Signature capability 2 |
| E4 | **Edited document:** the GSTIN printed on the certificate differs from the registry record for that business (+ editing-software metadata) | REJECTED; staff see the reason, the vendor message doesn't reveal the registry value | Document integrity |

Also generate **~25 synthetic vendors** for the evaluation set: realistic documents (generated PDFs/PNGs with varied layouts; a few rotated or slightly blurred), a mock GST registry, some pre-existing vendors already in the graph (including rejected ones), and a ground-truth file of expected outcome + issue codes per vendor. Include a **"reset demo"** command that restores a known starting state.

---

## UI requirements

- **Submission page:** a form plus document uploads, and a "load demo scenario" dropdown for the interview.
- **Live run view:** a vertical stage timeline. Each stage shows pending → running → pass/warn/fail as it happens (SSE or WebSocket), with the duration and a one-line result. Expanding a stage shows its checks and evidence. The graph panel shows during the graph stage.
- **Run detail page:** final decision, risk score breakdown, all checks with evidence, the vendor message sent, the full timeline including vendor replies.
- **Dashboard:** all vendors with status filters; counts by status; pending items with how long they've waited; the most common reasons vendors get stuck; average time to approval; an evaluation tab.
- **Vendor portal:** a minimal page reached by a unique token link. It shows what's needed in plain language and accepts uploads.
- Clean, professional, readable by a non-technical procurement buyer. Use the frontend-design skill. Avoid a generic AI dashboard look.

---

## Suggested stack (keep it unless you have a strong reason; tell me if you change it)

- **Backend:** Python 3.11+, FastAPI, LangGraph (with checkpointer), Pydantic schemas everywhere.
- **Graph:** Neo4j (Docker locally; Neo4j AuraDB Free for the hosted version).
- **App DB:** SQLite or Postgres for runs, checks, events and messages.
- **LLM:** provider set by env var (Gemini or Claude), vision-capable, structured output only. Put all LLM calls behind one module so the provider can be swapped.
- **OCR:** Tesseract (pytesseract) as fallback/cross-check.
- **Frontend:** React + Vite + TypeScript + Tailwind.
- **Live updates:** SSE.
- **Email:** Resend or SMTP via env var, with a console/log fallback.
- **Deploy:** Docker Compose locally; a hosted deploy (Render/Railway/Fly + AuraDB) so the submission link is live.
- **Tests:** pytest for rules, validators, decision engine and the graph checks; one end-to-end test per demo scenario; Playwright smoke test for the UI.

### Prior work I may reuse (with credit)
I co-built **Udyam Digital** (https://github.com/adityamalik24/udyam-digital) at a hackathon. Its `core/kyc/` module has a GSTIN checksum, PAN-from-GSTIN, Tesseract OCR preprocessing (deskew, blur detection), registry cross-checks, file-edit forensics and a three-verdict design. Where it helps, **adapt ideas or small functions from it with a credit comment and a note in the README**. Don't copy it wholesale; this project has a different domain and architecture. Ask me before reusing anything larger than a single function.

---

## Non-negotiables

1. **The LLM never makes the decision.** It reads documents and writes messages. Rules decide. Every decision traces back to named checks.
2. **Nothing auto-rejects on uncertainty.** Low confidence → PENDING + human review.
3. **The vendor never sees reference values** (registry data, other vendors' details). Staff do.
4. **The demo must not depend on flaky externals.** Sanctions list and registry are local. Email has a fallback. LLM calls have retries, timeouts and a cached-response mode for the five demo scenarios (`DEMO_CACHE=on`), so a rate limit during the interview can't break the run.
5. **Assumptions are written down.** Keep a `DECISIONS.md` table (decision | why | alternative considered) and update it as you go. I'll use it in the interview.
6. **Implement exactly what's specified in each phase.** No unrequested refactors or extra features. If you think something should change, propose it and wait.
7. **No secrets in the repo.** Use `.env.example`.

---

## How I want you to work

### In plan mode, first:
1. Read the attached guide and this prompt.
2. Ask me **up to 5 clarifying questions** where a wrong guess would be expensive (e.g. LLM provider, hosting target, email provider). Make reasonable defaults for everything else and list them as assumptions.
3. Write the plan to `PLAN.md`: architecture diagram (Mermaid), data model (SQL tables + Neo4j schema), LangGraph state and node list, API endpoints, folder structure, and the phases below with **acceptance criteria per phase**.
4. Stop and wait for my approval before writing any code.

### Then build phase by phase. After each phase:
- run the tests and show me the results,
- tell me how to run and see what was built,
- update `PLAN.md` progress and `DECISIONS.md`,
- **stop and wait for my go-ahead** before the next phase.

### Phases

**Phase 0 — Scaffold.** Repo structure, Docker Compose (api, web, neo4j), env config, LLM wrapper module, DB schema/migrations, CI running pytest. *Done when:* `docker compose up` brings everything up and a health check passes.

**Phase 1 — Synthetic data.** Mock GST registry, OFAC snapshot, document generator (PDF/PNG, varied layouts, some rotated/blurred/edited), seed vendors for the graph (including rejected ones), the 5 demo scenarios, the ~25-vendor evaluation set with ground truth, and a `reset-demo` command. *Done when:* I can open the generated documents and they look realistic.

**Phase 2 — Happy path end to end (backend).** Intake → extraction → validation → consistency → decision → result, as a LangGraph workflow, through the API, with every check result stored. No graph, no pause/resume, minimal UI. *Done when:* the HP scenario returns APPROVED with all checks visible through the API, and unit tests cover every validator and the decision rules.

**Phase 3 — Live run view + run detail UI.** SSE stage events, timeline UI, check evidence drill-down, submission page with the demo scenario loader. *Done when:* I can submit HP in the browser and watch each stage complete live.

**Phase 4 — Vendor relationship graph.** Neo4j writes, link queries, severity weights, graph stage in the workflow, graph view in the UI. *Done when:* E1 is REJECTED with the linking path shown visually, and E2(a) still passes.

**Phase 5 — Pause and resume with the vendor.** Checkpointer, pause on PENDING, message writing, email + fallback, token-linked vendor portal, resume on upload, partial re-check, timeline. *Done when:* E3 goes PENDING → (upload via portal) → APPROVED in the same run, and E2(b) produces the correct specific request.

**Phase 6 — Document integrity + sanctions.** Metadata/edit signals, registry-mismatch hard reject, OFAC fuzzy screening. *Done when:* E4 is REJECTED with the right staff-only evidence, and the vendor message reveals no reference values.

**Phase 7 — Dashboard + evaluation.** Dashboard metrics and filters; evaluation runner and Evaluation tab. *Done when:* `make eval` runs all ~25 vendors and the dashboard shows accuracy and false-rejection rate.

**Phase 8 — Hardening + deploy + demo prep.** `DEMO_CACHE` mode, retries/timeouts, error states in the UI, Playwright smoke test, hosted deploy, README (setup, architecture, decisions, limitations, what I'd build next), and `DEMO.md`: the exact order of scenarios to run, what to say at each step, and a recovery plan if something fails live. *Done when:* a fresh clone + documented commands reproduces the full demo, and the hosted link works.

Start now: read the guide, ask your clarifying questions, then write `PLAN.md`.
