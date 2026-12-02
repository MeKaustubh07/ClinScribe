"""Alembic environment. The database URL comes from settings unless a caller sets it."""

from alembic import context
from sqlalchemy import create_engine

from clinscribe.core.models import Base
from clinscribe.core.settings import get_settings

config = context.config
target_metadata = Base.metadata


def run_migrations() -> None:
    url = config.get_main_option("sqlalchemy.url") or get_settings().database_url
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
