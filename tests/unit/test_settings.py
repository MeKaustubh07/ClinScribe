"""Settings accept what a hosted database hands out."""

import pytest

from clinscribe.core.settings import Settings


@pytest.mark.parametrize("scheme", ["postgresql", "postgres", "postgresql+psycopg"])
def test_a_hosted_database_address_works_as_given(scheme):
    rest = "://user:pass@host.example/db?sslmode=require&channel_binding=require"
    settings = Settings(database_url=scheme + rest, _env_file=None)
    assert settings.database_url == "postgresql+psycopg" + rest
