# Deploying the Vendor Trust Engine

One container serves the web app and the API on one port (`Dockerfile` at the repository root:
it builds `web/` with Node 22 and serves `web/dist` from FastAPI, with a single-page-app
fallback for every non-`/api` path). It needs a Postgres 16 database and a Neo4j 5 database.

## Build and run anywhere

```powershell
docker build -t vendor-trust-engine .
docker run -p 8000:8000 --env-file .env -e DATABASE_URL=... -e NEO4J_URI=... vendor-trust-engine
```

The container listens on `$PORT` (default 8000) and trusts proxy headers.

## Environment

| Variable | Production value |
|---|---|
| `DATABASE_URL` | the host's Postgres URL |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` | the Neo4j instance |
| `PUBLIC_BASE_URL` | the public https URL of this service (portal links in emails use it) |
| `LLM_PROVIDER` | `gemini` |
| `GEMINI_API_KEY` | the key (secret) |
| `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash`, `gemini-3.5-flash-lite` |
| `DEMO_CACHE` | `on` (demo scenarios replay recorded readings) |
| `EMAIL_PROVIDER` | `resend` or `console` |
| `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_TO_OVERRIDE` | Resend settings (secrets) |

## After the first deploy

- The schema is applied and the demo vendor graph is seeded at startup.
- Reset the demo before an interview: `POST /api/demo/reset`.
- Run the smoke tests against it: `cd web; $env:E2E_BASE_URL="https://..."; npm run e2e`
  (only with `EMAIL_PROVIDER=console`, or the E3 test sends a real email).

## Limits

- **Run one instance.** Workflow runs are background tasks inside the server process, and live
  updates travel over an in-process event bus. A second instance would not see the first one's
  live events. State is in Postgres, so a restart is safe: interrupted runs are marked and can be
  re-run from the run page.
- The free Gemini tier allows 20 document reads a day per model; the demo scenarios use the
  recorded readings and need none.
