from functools import lru_cache
from typing import Any

from sqlalchemy import Connection, create_engine, text

from .config import settings


@lru_cache
def engine():
    return create_engine(
        settings().database_url,
        pool_pre_ping=True,
        pool_size=3,
        max_overflow=2,
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=15000"},
    )


def run(conn: Connection, sql: str, **params: Any):
    return conn.execute(text(sql), params)


def one(conn: Connection, sql: str, **params: Any) -> dict[str, Any] | None:
    row = run(conn, sql, **params).mappings().first()
    return dict(row) if row is not None else None


def many(conn: Connection, sql: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in run(conn, sql, **params).mappings()]
