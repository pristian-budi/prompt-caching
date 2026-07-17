import pytest, psycopg
from poc_common.config import get_settings
from poc_common import db, synth
from pocs.poc2_exact_match import replay

@pytest.fixture()
def conn():
    s = get_settings()
    try:
        c = db.connect(s.database_url)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable")
    db.bootstrap_schema(c); c.execute("TRUNCATE exact_cache")
    yield c; c.close()

def test_replay_hit_rate_tracks_dup_rate(conn):
    inputs = synth.gen_prescription_inputs(200, dup_rate=0.4, seed=3)
    r = replay(conn, inputs, tenant="hospital_A", rule_version="v1",
               model="gemini-2.5-flash-lite", level="light")
    assert r["total"] == 200
    assert 0.2 <= r["hit_rate"] <= 0.6  # ~dup_rate, order-shuffled

def test_aggressive_ge_light(conn):
    inputs = synth.gen_prescription_inputs(200, dup_rate=0.2, seed=5)
    light = replay(conn, inputs, "t", "v1", "m", level="light")
    conn.execute("TRUNCATE exact_cache")
    aggr = replay(conn, inputs, "t", "v1", "m", level="aggressive")
    assert aggr["hit_rate"] >= light["hit_rate"]
