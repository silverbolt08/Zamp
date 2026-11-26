import logging

from neo4j import AsyncDriver, AsyncGraphDatabase

from vte.config import get_settings

log = logging.getLogger(__name__)

_driver: AsyncDriver | None = None

IDENTIFIER_LABELS = ("BankAccount", "PAN", "GSTIN", "Address", "Phone", "EmailDomain", "Signatory")


def make_driver() -> AsyncDriver:
    s = get_settings()
    return AsyncGraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_user, s.neo4j_password))


def get_driver() -> AsyncDriver:
    """Process-wide driver (lazy; connections open on first use)."""
    global _driver
    if _driver is None:
        _driver = make_driver()
    return _driver


async def close_driver() -> None:
    global _driver
    if _driver is not None:
        await _driver.close()
        _driver = None


async def ensure_constraints(driver: AsyncDriver) -> None:
    """Idempotently create uniqueness constraints (Neo4j 5 syntax)."""
    statements = [
        f"CREATE CONSTRAINT {label.lower()}_unique IF NOT EXISTS "
        f"FOR (n:{label}) REQUIRE (n.dataset, n.value) IS UNIQUE"
        for label in IDENTIFIER_LABELS
    ]
    statements.append(
        "CREATE CONSTRAINT vendor_unique IF NOT EXISTS "
        "FOR (n:Vendor) REQUIRE (n.dataset, n.key) IS UNIQUE"
    )
    for stmt in statements:
        await driver.execute_query(stmt)
