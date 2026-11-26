# Decisions

Who decided: **owner** = decided by the owner; **builder call** = proposed by the builder, owner may overturn. Source: design spec sections 7 and 8.

| Decision | Why | Alternative considered |
|---|---|---|
| Run execution: in-process background asyncio task (owner) | Fewest moving parts: one service + Postgres + Neo4j | Separate worker + Redis queue; LangGraph Platform/Server |
| Postgres, not SQLite, for app data and LangGraph checkpoints (owner) | Same effort under Docker; survives hosts that wipe local disk | SQLite |
| Backend: Python, FastAPI, LangGraph with checkpointer, Pydantic schemas (owner) | Owner's stack choice | n/a |
| Graph DB: Neo4j (owner) | Owner's choice; relationship queries are the core capability | n/a |
| LLM: Gemini behind one `llm/` module with provider interface (owner) | Swappable by env var; one place for limits and caching | Calling the SDK directly from nodes |
| OCR: Tesseract via pytesseract as fallback and cross-check (owner) | Independent second reading of each document | LLM vision only |
| Frontend: React + Vite + TypeScript + Tailwind (owner) | Owner's stack; readable by a non-technical buyer | n/a |
| Live updates via SSE (owner) | One-way event stream is enough; replays from stored events | WebSockets |
| Email via Resend with console fallback (owner) | Real delivery when configured, never blocks without a key | Console only |
| Tests: pytest, one e2e per demo scenario, Playwright UI smoke (owner) | Covers rules, validators, engine, graph checks | n/a |
| Staff review via second `interrupt()` with Approve/Reject, note required (owner) | Human decision recorded beside the rule decision | Staff override of rule-made decisions (out of scope) |
| Vendor portal offers upload slots, empty form fields, optional note (owner) | Vendor fixes exactly what was flagged; no reference values prefilled | Single generic upload form |
| Graph visualisation: Cytoscape.js, fixed layout (builder call) | Subgraph stays still and readable while talking over it | Force-directed layout |
| Startup recovery: `running` runs become `interrupted` with re-run action (builder call) | Visible failure rather than a silent hang after restart | Leave runs as `running` |
| Field confidence = model confidence combined with OCR agreement check (builder call) | Self-reported confidence is not trustworthy alone; low-confidence fields never used as hard evidence | Trust model confidence only |
| Evaluation ground truth is the rule decision, not human decisions (builder call) | Rules are deterministic and testable | Include human decisions |
| Vendor identity: same normalised GSTIN + legal name = same vendor (builder call) | Any demo scenario can be rerun without a reset; no duplicate nodes | Always create a new node |
| Graph nodes carry `dataset` (demo/eval); queries scoped to one (builder call) | Eval results independent of run order and demo activity | Single shared dataset |
| Portal link: random 32-byte token, stored hashed, one run, 14-day expiry (builder call) | Token is a capability; a database leak does not expose live links | Signed JWT; no expiry |
| Partial re-check: checks declare document and field dependencies (builder call) | Re-run only what changed; marked "re-checked" in timeline | Re-run every check |
| Eval LLM mode: `--llm live` or `--llm cache` (builder call) | Cache re-evaluates rules in seconds; live also measures extraction | Live only |
| Unseeded real inputs: GSTIN not in registry is a staff signal, not rejection (builder call) | Absence from a mock registry is not evidence of fraud | Reject unknown GSTIN |
| Gemini calls limited to one at a time; "rate-limited, retrying" shown in timeline (builder call) | Stays within free-tier rate limits | Unbounded concurrency |
| Vendor portal link shown to staff on the run page (builder call) | Resend only delivers to the owner's address; no new exposure beyond no-login staff UI (noted in README) | Email-only delivery |
