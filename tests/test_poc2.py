import pytest, psycopg
from poc_common.config import get_settings
from poc_common import db, synth
from pocs.poc2_exact_match import replay, run_refill_sweep, REFILL_PARAM_GRID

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


def test_refill_sweep(conn):
    """One call to run_refill_sweep, three properties checked against it —
    the sweep does real per-claim DB round-trips (~5.5ms each measured
    locally), so this avoids re-running it per assertion.

    1. covers every assumption row
    2. hit_rate is EMERGENT, not injected: the de-circularization check.
       hit_rate must not simply echo back chronic_share (the old
       dup_rate-injection bug) — it also depends on how many refills fit in
       the window, a genuinely different function of the stated assumptions.
    3. direction sanity: more chronic patients + shorter refill cycles should
       mean MORE duplication, not less (checks direction, not magnitude).
    """
    rows = run_refill_sweep(conn, "hospital_A", "v1", "gemini-2.5-flash-lite")

    assert len(rows) == len(REFILL_PARAM_GRID)
    for r in rows:
        assert 0.0 <= r["hit_rate"] <= 1.0
        assert r["total"] > 0
        assert abs(r["hit_rate"] - r["chronic_share"]) > 0.01, (
            f"hit_rate ({r['hit_rate']}) suspiciously equals chronic_share "
            f"({r['chronic_share']}) -- generator may have regressed to "
            "direct injection instead of an emergent refill simulation"
        )

    by_label = {r["assumption"]: r["hit_rate"] for r in rows}
    low = by_label["low chronic share (20%), 90d cycle"]
    high = by_label["high chronic share (50%), 14d cycle"]
    assert high > low
