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

## Render + Neo4j AuraDB Free (the chosen host)

`render.yaml` is a Render Blueprint: one Docker web service built from the root `Dockerfile`, and
a free Postgres 16 database. Neo4j runs on Neo4j AuraDB Free.

1. **Neo4j Aura:** at <https://console.neo4j.io> create a free AuraDB instance. Save the
   connection URI (`neo4j+s://...`), user (`neo4j`) and the generated password.
2. **GitHub:** create a private repository and push this branch to it.
3. **Render:** New → Blueprint → pick the repository. Render reads `render.yaml` and asks for the
   `sync: false` values: the three Neo4j values, `GEMINI_API_KEY`, and optionally the Resend
   values. Apply.
4. Wait for the first deploy (Docker build, about 5 minutes). Open the service URL and check the
   top bar says **Services online**. Portal links use the service's own https URL
   (`RENDER_EXTERNAL_URL`) unless `PUBLIC_BASE_URL` is set.
5. Run HP, E1 and E3 from the demo panel.

Free-tier behaviour to plan the interview around:

- The web service sleeps after 15 minutes without traffic; the first request then takes about a
  minute. Open the link a few minutes before the demo. A run in progress when it sleeps is
  marked Interrupted on wake and can be re-run.
- Free Render Postgres expires 30 days after creation (upgrade or recreate before then).
- AuraDB Free pauses after a few days without use; resume it in the Aura console. Free instances
  also have a node limit far above what the demo needs.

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
