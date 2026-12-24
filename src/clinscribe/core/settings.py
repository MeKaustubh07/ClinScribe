"""Configuration, read from environment variables (prefix CLINSCRIBE_) or a .env file."""

from typing import Any

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLINSCRIBE_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://clinscribe:clinscribe@localhost:5432/clinscribe"
    test_database_url: str = (
        "postgresql+psycopg://clinscribe:clinscribe@localhost:5432/clinscribe_test"
    )

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _name_the_driver(cls, url: str) -> str:
        """Hosted databases hand out addresses as postgresql:// or postgres://. SQLAlchemy
        would take that to mean a driver this project does not install."""
        for plain in ("postgresql://", "postgres://"):
            if url.startswith(plain):
                return "postgresql+psycopg://" + url.removeprefix(plain)
        return url

    registry_base_url: str = "https://clinicaltrials.gov/api/v2"
    registry_user_agent: str = "clinscribe-ingest/0.1"
    # The registry documents no rate limit, so the client limits itself.
    registry_min_interval: float = 1.0
    registry_timeout: float = 60.0
    registry_max_retries: int = 5
    registry_page_size: int = 1000  # the API's maximum

    # Embeddings. "local" runs a small open model on this machine (needs the `local`
    # extra); "bedrock" calls Amazon Titan; "hash" is a stand-in for tests only.
    embedder: str = "local"
    local_embedding_model: str = "BAAI/bge-small-en-v1.5"
    bedrock_embedding_model: str = "amazon.titan-embed-text-v2:0"
    # The reranker is local only: no managed rerank model is offered in this region.
    local_rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    # Drafting models, as Amazon Bedrock names them, and list prices in US dollars per
    # million tokens (input, output). Prices are used for the cost figures and the
    # spending stop; check them against the price list before a large run.
    # The "au." prefix keeps requests inside Australia, where the account lives.
    haiku_model_id: str = "au.anthropic.claude-haiku-4-5-20251001-v1:0"
    haiku_prices: tuple[float, float] = (1.0, 5.0)
    sonnet_model_id: str = "au.anthropic.claude-sonnet-4-6"
    sonnet_prices: tuple[float, float] = (3.0, 15.0)
    # A Bedrock API key. Set it in .env (which is never committed), not here.
    bedrock_api_key: str | None = None
    aws_region: str = "ap-southeast-2"
    # Which service the API server's model calls go to: "bedrock" or "anthropic" (the
    # same two models through their maker's own API, with a key that does not expire).
    # Evaluation commands always use Bedrock, so their results stay comparable.
    llm_provider: str = "bedrock"
    anthropic_api_key: str | None = None  # set it in .env, never here
    anthropic_haiku_model_id: str = "claude-haiku-4-5"
    anthropic_sonnet_model_id: str = "claude-sonnet-4-6"
    model_cache_dir: str = "data/models"

    # The API. The secret signs login tokens: set a long random value in .env. With no
    # secret the API does not start. Users are a JSON object in .env, written by
    # `clinscribe api-user`: {"name": {"roles": ["reviewer"], "password_hash": "scrypt$..."}}
    api_secret: str | None = None
    api_users: dict[str, dict[str, Any]] = {}
    api_token_minutes: int = 480
    # The database role the API works as: it can read and add rows, nothing else.
    api_db_role: str | None = "clinscribe_app"
    api_max_cost_usd: float = 1.0  # spending stop for one draft requested through the API
    api_draft_model: str = "haiku"  # haiku or sonnet
    api_rerank: bool = True  # false saves memory on a small host, at some cost in search
    # Demo mode opens the service to guests without accounts, within these limits.
    demo_mode: bool = False
    demo_daily_usd: float = 2.0  # all guests together, per day
    demo_drafts_per_visitor: int = 3


def get_settings() -> Settings:
    return Settings()
