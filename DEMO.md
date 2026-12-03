# Demo runbook

How to show the Vendor Trust Engine live in the interview, and the script for the 5-minute video.

## Pre-flight (10 minutes before)

1. Open the hosted link, <https://vendor-trust-engine-production-f7e3491e.up.railway.app> (or `docker compose up -d` locally). Check **Services online** in the top bar.
2. `.env` has `DEMO_CACHE=on`: the six demo scenarios replay recorded Gemini readings, so they work even if Gemini is slow or out of quota. `EMAIL_PROVIDER=console` unless you want to show a real email (then `resend` with `EMAIL_TO_OVERRIDE` set to your own inbox).
3. Reset: `cd api; .venv\Scripts\python -m scripts.reset_demo` (deletes demo runs, reseeds the vendor graph). On the hosted link: `Invoke-RestMethod -Method Post https://vendor-trust-engine-production-f7e3491e.up.railway.app/api/demo/reset`.
4. Warm up: run **Clean vendor** once and open its page (wakes the host, Neo4j and the browser cache). Reset again.
5. Run `python -m eval.run` once so **Dashboard › Evaluation** has a fresh result.
6. Open two browser windows: the app, and an empty one for the vendor's portal link.

## Live walkthrough (order and what to say)

Each scenario starts from **Submit › Run a prepared demo scenario**. Every run takes about ten seconds; the timeline ticks through the documents one by one ("recorded AI reading").

| # | Scenario | Click | Say |
|---|---|---|---|
| 1 | **Clean vendor** (HP) | Run; open *Identify documents*, then any check's **Evidence** | "Nine stages. The AI only read the documents; every check is a fixed rule, and each one shows its rule and evidence. Approved in ten seconds, risk 0." |
| 2 | **Same company, name written differently** (E2A) | Run | "'Pvt Ltd' on the form, 'PRIVATE LIMITED' on the documents. The rules normalise company names, so a harmless difference doesn't bother a human." |
| 3 | **Bank account in the director's name** (E2B) | Run; show the decision, then **Messages** | "Payments would go to a person. Only the vendor can fix that, so they get a numbered request and a secure link. Note the message never mentions what the registry says." |
| 4 | **Fraud ring** (E1) | Run; the *Links to other vendors* graph opens | "Perfect documents, but the bank account belongs to Apex Global Traders, a vendor we rejected. The graph remembers every vendor; a shared bank account with a rejected vendor rejects outright." |
| 5 | **Address proof missing** (E3) | Run; **Open the vendor's link** in the second window; upload `api/synth_out/scenarios/E3/reply/address_proof_electricity.pdf`; **Send to us**; switch back | "This is the vendor's view: plain language, no internal data. The same run picks up where it paused, re-checks only what the new document affects, and approves." |
| 6 | **Impostor using a real company's identity** (E4) | Run; open the integrity stage and the evidence; then **Messages** | "A real company's name and address with a different GSTIN, on a PDF saved in Photoshop. Staff see the registry's real GSTIN and the editing signs; the vendor is told only that we can't proceed." |
| 7 | **Dashboard › Evaluation** | Open the tab | "25 vendors with known right answers: 25 correct, no good vendor rejected, no bad vendor approved. The false-rejection rate is the number I watch most: turning away a good supplier is the expensive mistake." |

Optional, if asked about people in the loop: submit eval vendor V25 (partial registry name match) from the form, then **Approve** with a note on its run page: "Rules can't decide everything; staff decide with the evidence in front of them, and the note is never shown to the vendor."

## If something goes wrong

| Problem | What to do |
|---|---|
| Gemini down or slow | Nothing: demo scenarios replay recorded readings (`DEMO_CACHE=on`). For your own uploads the app falls back to the backup model, then to staff review. |
| Email not arriving | Use the **Open the vendor's link** button on the run page: the portal link is always there for staff. |
| Hosted link down | `docker compose up -d` locally and run from <http://localhost:5173>. |
| Server restarted mid-run | The run shows **Interrupted** with a **Re-run this check** button. Paused runs (waiting for vendor or staff) are unaffected. |
| A run looks stuck | Reload the page: it replays the whole history from the database. |
| Messy state | Reset (pre-flight step 3) takes a few seconds. |

## 5-minute video script

| Time | On screen | Narration |
|---|---|---|
| 0:00–0:30 | Submit page | "Onboarding a supplier in India means matching a GST certificate, PAN card, bank proof and address proof to one real business, and making sure it isn't on a watchlist or linked to someone you already turned away. Done by hand, that's hours per vendor. This does it in about ten seconds, and it is built so a human can audit every decision: AI reads documents and writes messages; fixed rules make every decision." |
| 0:30–2:00 | Clean vendor, live | Run it. Point at documents ticking through ("each document read by Gemini, checked against OCR"), the nine stages, then open one check's evidence: "every check shows the rule in words and the evidence it used". Land on **Approved, risk 0**. Quick cut: E2A approved despite "Pvt Ltd" vs "PRIVATE LIMITED". |
| 2:00–3:00 | Fraud ring | Run E1. The graph panel: "this vendor's bank account is the same as Apex Global Traders', a vendor we rejected. A relationship graph of every vendor catches what a document check never would. Shared bank account with a rejected vendor: rejected." |
| 3:00–4:15 | Address proof missing | Run E3: "only the vendor can fix this, so it pauses". Show the vendor's email in Messages, open the link: "the vendor sees plain requests, never our internal data". Upload the bill, switch back: "the same run resumes, re-checks only what changed, approved." Mention: a run can wait days and survive restarts; staff can approve or reject with a note when rules can't decide. |
| 4:15–4:45 | Dashboard › Evaluation | "25 test vendors with known answers: 25 right, zero false rejections, zero false approvals, and precision and recall for every kind of issue. The AI/rules split is why this is testable: the rules are deterministic, so they can be measured." |
| 4:45–5:00 | Run page footer | "Built with FastAPI, LangGraph, Postgres, Neo4j and Gemini. Next: real GSTN and penny-drop APIs, staff accounts, and tuning thresholds on real data. Thanks." |
