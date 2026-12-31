"""One small Postgres connection pool, shared by the whole app."""
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import DATABASE_URL

pool = ConnectionPool(
    DATABASE_URL,
    min_size=0,
    max_size=5,
    max_idle=60,
    timeout=15,
    open=False,
    check=ConnectionPool.check_connection,
    # Supabase's transaction pooler does not support prepared statements.
    kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row, "connect_timeout": 10},
)


def query(sql: str, params=None) -> list[dict]:
    pool.open()
    with pool.connection() as conn:
        cur = conn.execute(sql, params)
        return cur.fetchall() if cur.description else []


def one(sql: str, params=None) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None
