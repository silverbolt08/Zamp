# Vendor Trust Engine (Zamp PS-2 take-home)

Vendor onboarding checks for the Indian market: a vendor submits company details plus documents (GST certificate, PAN, bank proof, address proof). AI reads the documents and writes vendor messages; fixed rules make every decision (APPROVED / PENDING_VENDOR / PENDING_STAFF / REJECTED).

- Plan and progress: `PLAN.md` (tasks, phases, ground truth, Progress table). Spec: `docs/superpowers/specs/2026-11-27-vendor-trust-engine-design.md`. Decisions: `DECISIONS.md`.
- Build ledger with rulings R1–R40+, carries and deferred minors: `.superpowers/sdd/PLAN/progress.md`; task briefs/reports next to it. Read the ledger before changing behaviour — rulings are binding.
- Branch: `build/vendor-trust-engine` (no remote). Stop at each phase gate for the owner's go-ahead.

## Stack

- `api/`: FastAPI + LangGraph (AsyncPostgresSaver, interrupt/resume for vendor and staff pauses), psycopg3, Neo4j 5 (vendor relationship graph), Gemini via google-genai (`gemini-3.5-flash`, backup `gemini-3.5-flash-lite`), Tesseract OCR, Resend email (console fallback), SSE events.
- `web/`: React + Vite + TypeScript + Tailwind v4 tokens, Cytoscape graph panel. Visual direction: "a well-kept public register" (see DECISIONS).
- `docker compose up -d`: postgres (host port **5433**; a native Postgres holds 5432), neo4j, api (:8000), web (:5173).

## Commands

- Tests (from `api/`): `.venv/Scripts/python.exe -m pytest -q [tests/...]`. Full suite ≈ 10–12 min (OCR corpus test ≈ 3.5 min).
- Web build: `cd web && npm run build`.
- Demo cache check / record: `python -m scripts.record_demo_cache --check` (offline) / `--only SCENARIO/FILE --force` (needs key and quota).
- Demo reset: `POST /api/demo/reset` or `python -m scripts.reset_demo`.

## Rules that bite

- **Never run two test processes at once** — they share one test DB and spoil each other. Run long suites in the background.
- **Never edit or commit `.env`** and never print its secrets. Use one-off env overrides (e.g. `EMAIL_PROVIDER=console`) for live checks.
- **Gemini key is free tier: 20 requests/day per model.** Demo scenarios replay `api/vte/data/llm_cache/` (`DEMO_CACHE=on`). Don't change `PROMPT_VERSION` in `vte/llm/prompts.py` — it is part of every extraction cache key. Messages use their own `MESSAGE_PROMPT_VERSION`.
- **No live emails** without the owner's OK; tests patch Resend.
- Package `vte` must never import `scripts` (R25) — `scripts/` is not in the API image.
- Invariants: the LLM never decides; uncertainty → staff review, never auto-reject; reference values (registry data, other vendors) never reach the vendor (leak guard in `vte/messages.py`); the portal token never goes to the LLM (`[PORTAL_LINK]` placeholder).
- Graph tests use the `__test` dataset suffix; REJECTED is sticky in the graph unless a terminal decision overwrites it.

## Working style (owner preference)

- Do simple and moderate tasks inline. Use implementer/reviewer subagents only for genuinely complex, important tasks — they consume the model quota fast. Prefer sonnet when a subagent is used.
- Explain progress in plain language for a non-specialist reader.
