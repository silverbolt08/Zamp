# Vendor Trust Engine

When a new supplier wants to be paid by your company, someone has to check they are who they say they are: that the GST certificate, PAN card, bank proof and address proof belong to the same real business, that the bank account is the company's own, that the company is not on a terrorism or sanctions list, and that it is not quietly connected to a vendor you already turned away. The Vendor Trust Engine does that check in about ten seconds for the Indian market. It reads the documents, cross-checks them against the form, the GST registry, the UN and MHA watchlists and a graph of every vendor it has seen, and then either approves the vendor, rejects it, asks the vendor for exactly what is missing through a secure upload link, or hands it to a person with the evidence laid out.

**AI reads documents and writes messages. Fixed rules make every decision.** The language model (Gemini) turns each uploaded document into fields, and rewrites the "here is what we still need" email in a friendly tone. It never decides anything: every outcome comes from rules in `api/vte/decision.py` that a reviewer can read, and every rule's wording is shown next to its evidence on the run page.

## What it does

| Step | What happens |
|---|---|
| Identify documents | Each file is read (Gemini, checked against Tesseract OCR) and classified; required documents are confirmed |
| Read fields | Key fields must be read and confirmed by OCR; anything unclear goes to staff |
| Check formats | GSTIN, PAN, IFSC, PIN code and the rest, including the GSTIN checksum and PAN-inside-GSTIN |
| Cross-check details | Form vs documents, the bank account holder vs the company, the GST registry (status and legal name), address proof age |
| Document integrity | Editing software in file metadata (staff review); a GSTIN that differs from the registry's for the same company and address (reject) |
| Watchlist screening | Legal name and signatory against the UN Consolidated List and the MHA UAPA list |
| Links to other vendors | A Neo4j graph of shared bank accounts, PANs, GSTINs, signatories, phones, addresses and email domains |
| Decision, message | One of four outcomes, a message to the vendor (never revealing reference data) and a summary for staff |

Outcomes, in order of precedence:

1. **Rejected**: any hard fail: cancelled or suspended GSTIN, a certificate GSTIN that the registry gives to another company, a watchlist hit, a bank account or PAN shared with a rejected vendor.
2. **Waiting for the vendor**: something only the vendor can fix (missing or stale document, a wrong detail, a bank account in a person's name). The vendor gets a numbered list and a secure link; when they reply, only the affected checks run again, in the same run.
3. **Waiting for staff**: anything uncertain: unreadable documents, partial name matches, editing metadata, a possible watchlist match, links to other vendors, a vendor rejected before. Nothing is ever rejected on uncertainty. Staff approve or reject with a required note.
4. **Approved**: every check passed.

Risk score: the sum of the failing checks' severities, capped at 100. Graph link weights: bank account 1.0, PAN 0.9, GSTIN 0.9, signatory 0.5, phone 0.4, address 0.3 (a known registered-agent address 0.1), email domain 0.2 (free-mail domains ignored).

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

```mermaid
flowchart TD
  intake --> extraction --> format --> consistency --> integrity --> sanctions --> graph --> decision --> communication
  communication -->|PENDING_VENDOR| await_vendor --> apply_vendor_reply --> intake
  communication -->|PENDING_STAFF| await_staff --> finalize --> END
  communication -->|APPROVED / REJECTED| finalize
```

- **Backend** (`api/`): FastAPI, LangGraph with a Postgres checkpointer (a run pauses for the vendor or staff and resumes days later, even after a restart), psycopg 3, Neo4j 5, Tesseract, Gemini via `google-genai`, Resend.
- **Frontend** (`web/`): React, Vite, TypeScript, Tailwind, Cytoscape for the vendor graph. Live progress over Server-Sent Events.
- **Data** (`api/vte/data/`): a mock GST registry, a snapshot of the UN Consolidated List and the MHA UAPA schedules (`watchlist/SOURCES.md`), recorded Gemini readings for the demo (`llm_cache/`). Nothing external is needed at run time except Gemini and email, and both have fallbacks.
- **Synthetic data** (`api/synth/` → `api/synth_out/`): six demo scenarios and 25 evaluation vendors with known right answers, generated as real PDFs and PNGs.

## Run it on a fresh clone (Windows)

Needs Docker Desktop, and for tests Python 3.12, Node 22 and Tesseract (`winget install UB-Mannheim.TesseractOCR`).

```powershell
git clone <repo> vendor-trust-engine
cd vendor-trust-engine
copy .env.example .env
docker compose up -d
```

Open <http://localhost:5173>. With the defaults it needs no API keys: the six demo scenarios replay recorded Gemini readings, other documents are read by a test reader, and emails are printed in the api log (`docker compose logs api`). To use Gemini for your own uploads, set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY` in `.env`, then `docker compose up -d api`.

If port 5432 is taken by a local Postgres, the compose file already maps Postgres to `POSTGRES_HOST_PORT` (5433 in `.env.example`).

## Tests, evaluation, reset

```powershell
cd api
python -m venv .venv; .venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m pytest -q          # ~650 tests, ~13 min (needs the compose databases)
.venv\Scripts\python -m eval.run           # 25 vendors with known answers -> Dashboard > Evaluation
.venv\Scripts\python -m scripts.reset_demo  # delete demo runs, reseed the demo vendor graph
cd ..\web
npm install
npm run e2e                                 # Playwright smoke against the running stack (console email)
```

The evaluation runs every vendor to its first decision and reports accuracy, the false-rejection rate (a good vendor turned away: the costly error), the false-approval rate and precision/recall per issue. Latest result: 25 of 25 correct, 0% false rejections, 0% false approvals. By default (`--llm cache`) the 23 demo documents use recorded Gemini readings and the other 72 use the synthetic answer key, because the free Gemini tier allows only 20 reads a day per model; `--llm live` reads all of them with Gemini.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | local Postgres | runs, documents, checks, events, checkpoints |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` | local Neo4j | vendor graph |
| `LLM_PROVIDER` | `fake` | `gemini` or `fake` (synthetic answer key) |
| `GEMINI_API_KEY` | – | Gemini key |
| `GEMINI_MODEL` / `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash` / `gemini-3.5-flash-lite` | main and backup model |
| `GEMINI_MODEL_TIMEOUT_S` | 25 | per-model timeout before trying the backup |
| `DEMO_CACHE` | `on` | `on` replay recorded readings, `record`, `fill` (record only what is missing), `off` |
| `DEMO_CACHE_REPLAY_DELAY_MS` | 1500 | pause per replayed document so progress is visible |
| `MESSAGE_LLM_TIMEOUT_S` | 20 | after this the vendor message uses the fixed wording |
| `EMAIL_PROVIDER` | `console` | `resend` or `console` |
| `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_TO_OVERRIDE` | – | Resend; the override sends every email to one inbox |
| `PUBLIC_BASE_URL` | `http://localhost:5173` | base of the portal links in emails |
| `PORTAL_TOKEN_TTL_DAYS` | 14 | portal link lifetime |

## Safety properties worth knowing

- Reference values (registry data, watchlist entries, other vendors' details) never reach the vendor: the portal shows only fixed plain-language requests, and every vendor message passes a leak guard that catches reformatted, masked and look-alike-character variants, falling back to fixed wording.
- The portal link is a 32-byte random token stored only as a SHA-256 hash; it is never sent to the language model (the model sees a placeholder), and it is masked in server logs.
- A rejected vendor stays rejected in the graph until a person approves it; a rejected vendor that applies again always goes to staff.
- A server restart never loses a run: paused runs resume from their checkpoint, and runs cut off mid-check are marked Interrupted with a Re-run button.

## Limitations

- No staff login: the staff name on a decision is typed in, not authenticated.
- The GST registry is a mock built from the synthetic data; a real deployment would call the GSTN API.
- Resend runs in sandbox mode with `EMAIL_TO_OVERRIDE`, so every email goes to one inbox.
- Runs execute inside the server process: run one instance (see `DEPLOY.md`).
- The vendor message stored for staff (and its email) contains the portal link with its raw token; the database stores only the hash for lookups.
- Checks skipped because a document could not be read show as passed in the timeline (the run still goes to staff review because the document is flagged as unreadable).

## What I'd build next

Staff accounts and roles; the real GSTN and bank-account (penny-drop) verification APIs; a watchlist refresh job; reminders and escalation for vendors who don't reply; an audit export per decision; tuning the name-match and watchlist thresholds on real data.

## Credits

The owner previously co-built [Udyam Digital](https://github.com/adityamalik24/udyam-digital), a KYC project whose ideas (GSTIN checksum, PAN-from-GSTIN, OCR preprocessing, file-edit forensics) informed this design. No code was copied from it.

See `DECISIONS.md` for every design decision and the alternatives considered, `DEMO.md` for the interview runbook and video script, and `DEPLOY.md` for hosting.
