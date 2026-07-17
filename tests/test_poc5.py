import pytest, psycopg
from poc_common.config import get_settings
from poc_common import db, synth
from pocs.poc5_invalidation import run_invalidation

@pytest.fixture()
def conn():
    s = get_settings()
    try:
        c = db.connect(s.database_url)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable")
    db.bootstrap_schema(c); c.execute("TRUNCATE exact_cache")
    yield c; c.close()

def test_bump_orphans_all_v1(conn):
    inputs = synth.gen_prescription_inputs(50, dup_rate=0.0, seed=9)
    r = run_invalidation(conn, inputs, tenant="t", model="m",
                         old_version="v1", new_version="v2")
    assert r["v1_populated"] == 50
    assert r["v2_hits_before_build"] == 0   # every v2 lookup misses
    assert r["v1_rows_still_present"] == 50  # orphaned, not deleted
