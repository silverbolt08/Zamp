"""Demo scenarios: canned vendor submissions from the synthetic build."""
import json
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from vte.demo_reset import reseed_graph, reset_demo
from vte.routes.runs import create_and_start, pool_or_503
from vte.routes.uploads import validate_upload

router = APIRouter()

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "synth_out" / "scenarios"

SCENARIOS: list[dict[str, str]] = [
    {"id": "HP", "title": "Clean vendor",
     "description": "An Indian spice exporter whose documents, bank account and GST "
                    "registration all line up. Should be approved automatically."},
    {"id": "E1", "title": "Fraud ring — shares a bank account with a rejected vendor",
     "description": "Looks perfect on paper, but its bank account belongs to a vendor we "
                    "already rejected. Should be rejected."},
    {"id": "E2A", "title": "Same company, name written differently",
     "description": "The form says \"Pvt Ltd\", the documents say \"PRIVATE LIMITED\". "
                    "A harmless difference that should still be approved."},
    {"id": "E2B", "title": "Bank account in the director's own name",
     "description": "Payments would go to a person, not the company. The vendor is asked "
                    "for an account held in the company's name."},
    {"id": "E3", "title": "Address proof missing",
     "description": "The vendor forgot one required document. They are asked to upload it "
                    "through the vendor portal."},
    {"id": "E4", "title": "Impostor using a real company's identity",
     "description": "Borrows a real business's name and address with a different GST number, "
                    "on an edited PDF. Should be rejected."},
]
_IDS = {s["id"] for s in SCENARIOS}


@router.get("/demo/scenarios")
async def list_scenarios() -> list[dict[str, str]]:
    return SCENARIOS


@router.post("/demo/scenarios/{scenario_id}/run", status_code=202)
async def run_scenario(
    request: Request, scenario_id: str, as_of: date | None = None
) -> dict[str, str]:
    if scenario_id not in _IDS:
        raise HTTPException(404, f"Unknown demo scenario '{scenario_id}'.")
    pool = pool_or_503(request)
    folder = SCENARIOS_DIR / scenario_id
    submission = json.loads((folder / "submission.json").read_text(encoding="utf-8"))
    names = submission.pop("documents")
    uploads = [validate_upload(n, (folder / n).read_bytes()) for n in names]
    run_id = await create_and_start(pool, submission, uploads, scenario_id=scenario_id,
                                    as_of=as_of.isoformat() if as_of else None)
    return {"run_id": str(run_id)}


@router.post("/demo/reset")
async def reset(request: Request) -> dict[str, int]:
    """Delete demo runs and rebuild the demo graph from the seed vendors."""
    pool = pool_or_503(request)
    driver = getattr(request.app.state, "driver", None)
    if driver is None:
        raise HTTPException(503, "The vendor graph (Neo4j) is not available.")
    counts = await reset_demo(pool)
    seeded = await reseed_graph(driver)
    return {"deleted_runs": counts["runs"], "seeded_vendors": seeded}
