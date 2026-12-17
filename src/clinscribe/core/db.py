"""Database engine and session factory."""

import re

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.settings import get_settings


def make_session_factory(
    database_url: str | None = None, role: str | None = None
) -> sessionmaker[Session]:
    """`role` makes every connection give up its own rights and work as that database
    role instead. The API passes the restricted application role, which can read and
    add rows and cannot change or delete any (migration 0005)."""
    engine = create_engine(database_url or get_settings().database_url, pool_pre_ping=True)
    if role is not None:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", role):
            raise ValueError(f"not a role name: {role!r}")

        @event.listens_for(engine, "connect")
        def _switch_role(connection, _record) -> None:  # type: ignore[no-untyped-def]
            with connection.cursor() as cursor:
                cursor.execute(f"SET ROLE {role}")
            connection.commit()

    return sessionmaker(engine, expire_on_commit=False)
