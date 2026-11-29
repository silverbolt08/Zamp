from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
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
    # Asked straight away when the main model is busy, rate-limited or hangs; "" = none.
    gemini_fallback_model: str | None = "gemini-3.5-flash-lite"
    # Each model's limit per call when a backup model is set; then the backup is asked.
    gemini_model_timeout_s: int = 25
    # on: replay recordings; record: always call live and write; fill: replay hits, call live
    # and write on a miss (used to record vendor messages from the demo panel); off: never.
    demo_cache: Literal["off", "on", "record", "fill"] = "on"
    # A replayed (recorded) reading waits this long so demo progress visibly ticks.
    demo_cache_replay_delay_ms: int = 1500
    email_provider: Literal["resend", "console"] = "console"
    resend_api_key: str | None = None
    email_from: str = "onboarding@resend.dev"
    email_to_override: str | None = None
    # Base of portal links in emails. On Render, RENDER_EXTERNAL_URL (set by Render) is used when
    # PUBLIC_BASE_URL is not given.
    public_base_url: str = Field(
        default="http://localhost:5173",
        validation_alias=AliasChoices("PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL"))
    portal_token_ttl_days: int = 14
    # Overall budget for writing the vendor message with the model; then the template is used.
    message_llm_timeout_s: int = 20
    # Appended to a run's dataset wherever the workflow touches Neo4j (tests use "__test" so
    # they never write into the real demo graph).
    graph_dataset_suffix: str = ""
    # Built web app (production image): served at / with a fallback to index.html for app
    # routes. Unset in development, where Vite serves the web app.
    web_dist: str | None = None

    @field_validator("gemini_fallback_model", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v


@lru_cache
def get_settings() -> Settings:
    return Settings()
