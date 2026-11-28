import logging

from neo4j import AsyncDriver, AsyncGraphDatabase

from vte.config import get_settings

log = logging.getLogger(__name__)

_driver: AsyncDriver | None = None
_available: AsyncDriver | None = None  # set by the lifespan once Neo4j answered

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


def set_available(driver: AsyncDriver | None) -> None:
    """Called by the app lifespan: the driver workflow nodes may use, or None if Neo4j is down."""
    global _available
    _available = driver


def available_driver() -> AsyncDriver | None:
    """The process driver if Neo4j was reachable at startup, else None (nodes never open their
    own driver)."""
    return _available


def graph_dataset(dataset: str) -> str:
    """The Neo4j dataset a run's dataset maps to (suffixed in tests)."""
    return f"{dataset}{get_settings().graph_dataset_suffix}"


async def close_driver() -> None:
    global _driver
    set_available(None)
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
