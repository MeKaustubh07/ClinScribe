"""Configuration, read from environment variables (prefix CLINSCRIBE_) or a .env file."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLINSCRIBE_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://clinscribe:clinscribe@localhost:5432/clinscribe"
    test_database_url: str = (
        "postgresql+psycopg://clinscribe:clinscribe@localhost:5432/clinscribe_test"
    )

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
    model_cache_dir: str = "data/models"


def get_settings() -> Settings:
    return Settings()
