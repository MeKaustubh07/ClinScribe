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


def get_settings() -> Settings:
    return Settings()
