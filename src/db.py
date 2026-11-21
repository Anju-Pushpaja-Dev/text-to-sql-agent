"""The agent's only door to the data. It always connects as the read-only user."""
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from src.config import (
    DATABASE_URL_READONLY,
    ROW_LIMIT,
    STATEMENT_TIMEOUT_MS,
    sqlalchemy_url,
)


class DatabaseUnavailable(RuntimeError):
    """The database could not be reached. Not the LLM's fault, so no correction attempt."""


@lru_cache(maxsize=1)
def get_engine():
    if not DATABASE_URL_READONLY:
        raise RuntimeError("DATABASE_URL_READONLY is empty. Fill it in .env.")
    # pool_pre_ping re-opens the connection if Neon went to sleep in between.
    return create_engine(sqlalchemy_url(DATABASE_URL_READONLY), pool_pre_ping=True)


def run_query(sql: str, max_rows: int = ROW_LIMIT) -> tuple[list[str], list[tuple]]:
    """Run one SELECT and return (column names, rows)."""
    try:
        conn = get_engine().connect()
    except OperationalError as exc:
        raise DatabaseUnavailable(f"Cannot reach the database: {exc.orig}") from exc
    with conn:
        # Third safety layer, after the validator and the role's permissions.
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql(f"SET LOCAL statement_timeout = {int(STATEMENT_TIMEOUT_MS)}")
        # The driver treats % as a placeholder marker, so a literal % (as in
        # LIKE '%jeans%') must be doubled before sending.
        result = conn.exec_driver_sql(sql.replace("%", "%%"))
        columns = list(result.keys())
        rows = [tuple(row) for row in result.fetchmany(max_rows)]
    return columns, rows