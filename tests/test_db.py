import json
import pytest
import psycopg
from poc_common.config import get_settings
from poc_common import db

@pytest.fixture()
def conn():
    s = get_settings()
    try:
        c = db.connect(s.database_url)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable — run: docker compose up -d db")
    db.bootstrap_schema(c)
    c.execute("TRUNCATE exact_cache")
    yield c
    c.close()

def test_put_then_get(conn):
    key = "t:v1:m:abc"
    db.exact_put(conn, key, "t", "v1", "m", "abc", {"status": "APPROVED"})
    row = db.exact_get(conn, key)
    assert row is not None
    assert row["answer"] == {"status": "APPROVED"}

def test_get_missing_returns_none(conn):
    assert db.exact_get(conn, "nope") is None

def test_expired_row_is_miss(conn):
    key = "t:v1:m:exp"
    db.exact_put(conn, key, "t", "v1", "m", "exp", {"x": 1}, ttl_seconds=-1)
    assert db.exact_get(conn, key) is None

def test_advisory_lock_roundtrip(conn):
    with db.advisory_lock(conn, "some-key"):
        pass  # acquire + release without error
