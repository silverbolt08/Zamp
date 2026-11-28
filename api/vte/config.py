from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

_API_DIR = Path(__file__).resolve().parent.parent
_ROOT_DIR = _API_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_ROOT_DIR / ".env", _API_DIR / ".env"),
        extra="ignore",
    )

    database_url: str = "postgresql://vte:vte-dev-password@localhost:5432/vte"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "vte-dev-password"
    llm_provider: Literal["gemini", "fake"] = "fake"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash"
    demo_cache: Literal["off", "on", "record"] = "on"
    email_provider: Literal["resend", "console"] = "console"
    resend_api_key: str | None = None
    email_from: str = "onboarding@resend.dev"
    email_to_override: str | None = None
    public_base_url: str = "http://localhost:5173"
    portal_token_ttl_days: int = 14
    # Appended to a run's dataset wherever the workflow touches Neo4j (tests use "__test" so
    # they never write into the real demo graph).
    graph_dataset_suffix: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
