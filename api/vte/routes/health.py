from fastapi import APIRouter

router = APIRouter()


async def check_postgres() -> str:
    """Return "ok" or "down"; never raises. Real probe lands in Task 2."""
    return "down"


async def check_neo4j() -> str:
    """Return "ok" or "down"; never raises. Real probe lands in Task 2."""
    return "down"


@router.get("/health")
async def health() -> dict[str, str]:
    postgres = await check_postgres()
    neo4j = await check_neo4j()
    status = "ok" if postgres == "ok" and neo4j == "ok" else "degraded"
    return {"status": status, "postgres": postgres, "neo4j": neo4j}
