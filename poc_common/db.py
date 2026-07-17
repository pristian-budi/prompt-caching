from __future__ import annotations
import contextlib
import json
from typing import Any, Iterator, Optional
import psycopg
from psycopg.rows import dict_row

_SCHEMA = """
CREATE TABLE IF NOT EXISTS exact_cache (
    cache_key    TEXT PRIMARY KEY,
    tenant_id    TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    model        TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    answer       JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_exact_cache_expires ON exact_cache (expires_at);
CREATE TABLE IF NOT EXISTS rebuild_log (
    id BIGSERIAL PRIMARY KEY,
    cache_key TEXT NOT NULL,
    worker TEXT NOT NULL,
    at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def connect(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url, row_factory=dict_row, autocommit=True)


def bootstrap_schema(conn: psycopg.Connection) -> None:
    conn.execute(_SCHEMA)


def exact_get(conn: psycopg.Connection, cache_key: str) -> Optional[dict[str, Any]]:
    cur = conn.execute(
        """SELECT * FROM exact_cache
           WHERE cache_key = %s
             AND (expires_at IS NULL OR expires_at > now())""",
        (cache_key,),
    )
    return cur.fetchone()


def exact_put(
    conn: psycopg.Connection,
    cache_key: str,
    tenant_id: str,
    rule_version: str,
    model: str,
    input_sha256: str,
    answer: dict[str, Any],
    ttl_seconds: Optional[int] = None,
) -> None:
    expires = None if ttl_seconds is None else f"now() + interval '{ttl_seconds} seconds'"
    if expires is None:
        conn.execute(
            """INSERT INTO exact_cache
               (cache_key, tenant_id, rule_version, model, input_sha256, answer)
               VALUES (%s,%s,%s,%s,%s,%s)
               ON CONFLICT (cache_key) DO NOTHING""",
            (cache_key, tenant_id, rule_version, model, input_sha256, json.dumps(answer)),
        )
    else:
        conn.execute(
            f"""INSERT INTO exact_cache
                (cache_key, tenant_id, rule_version, model, input_sha256, answer, expires_at)
                VALUES (%s,%s,%s,%s,%s,%s, {expires})
                ON CONFLICT (cache_key) DO NOTHING""",
            (cache_key, tenant_id, rule_version, model, input_sha256, json.dumps(answer)),
        )


@contextlib.contextmanager
def advisory_lock(conn: psycopg.Connection, key: str) -> Iterator[None]:
    """Session-level advisory lock keyed by hashtext(key). Each concurrent worker
    must use its OWN connection for this to serialize them."""
    conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (key,))
    try:
        yield
    finally:
        conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (key,))
