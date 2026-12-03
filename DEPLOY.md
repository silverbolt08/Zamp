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

## Railway + Neo4j AuraDB Free (the chosen host)

Live: <https://vendor-trust-engine-production-f7e3491e.up.railway.app>

The project on Railway has two services: **vendor-trust-engine** (built from the root `Dockerfile`
of the GitHub repository) and a **Postgres** database service. Neo4j runs on Neo4j AuraDB Free.

1. **Neo4j Aura:** at <https://console.neo4j.io> create a free AuraDB instance. Save the
   connection URI (`neo4j+s://...`), user (`neo4j`) and the generated password.
2. **GitHub:** push this branch to the repository (`silverbolt08/Zamp`, branch
   `build/vendor-trust-engine`).
3. **Railway:** New project → Deploy from GitHub repo → pick the repository and branch. Then
   **+ Create → Database → PostgreSQL** in the same project.
4. **Variables** of the app service (Variables tab):
   - `DATABASE_URL`: **New Variable → Add Reference** and pick the Postgres service's
     `DATABASE_URL`. Pick it from the list rather than typing `${{Postgres.DATABASE_URL}}`: a
     reference to a service or variable that does not exist silently becomes an empty string
     (the app then logs "DATABASE_URL is empty").
   - `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`: the Aura values.
   - `PUBLIC_BASE_URL`: the service's public https URL (Settings → Networking → Generate Domain).
   - `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, `DEMO_CACHE=on`, `EMAIL_PROVIDER=console` (or the
     Resend values).
   Only ever add these to the app service, never to the Postgres service: pasting them there
   overwrites the database's own variables.
5. Wait for the deploy (Docker build, about 5 minutes). `GET /api/health` should answer
   `{"status":"ok","postgres":"ok","neo4j":"ok"}`, and the top bar says **Services online**. At
   startup the app keeps retrying Postgres for up to 90 s (`STARTUP_RETRY_S`) while a fresh
   database wakes up.
6. Run HP, E1 and E3 from the demo panel.

Things to plan the interview around:

- Railway bills by usage (the trial credit, then about $5 a month); the service does not sleep.
- AuraDB Free pauses after a few days without use; resume it in the Aura console.
- Deleting a service or volume on Railway is staged: apply it with **Deploy** in the bar at the
  top of the canvas. A volume can only be deleted after the service using it is gone.

`render.yaml` (a Render Blueprint) is kept as an alternative; it is not what serves the live link.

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
