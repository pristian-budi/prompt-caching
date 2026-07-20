import pytest, psycopg
from poc_common.config import get_settings
from poc_common import db
from pocs.poc3_stampede import run_stampede

def _reachable():
    try:
        db.connect(get_settings().database_url).close(); return True
    except psycopg.OperationalError:
        return False

pytestmark = pytest.mark.skipif(not _reachable(), reason="Postgres not reachable")

def test_naive_allows_duplicate_rebuilds():
    """The stampede exists — but only in the regime where build >> arrival window.

    build_ms is 800 rather than the old 50 on purpose: at 50ms the naive count is a
    coin flip (measured 1..16 across trials at 16 workers), so `n > 1` was an
    assertion about scheduler luck. At 800ms every worker reliably misses while the
    first build is still running, so this pins the MECHANISM (a stampede is real
    once build time dominates) — it is not a claim about how long a real Gemini
    call actually takes, which we have not measured. See
    poc3_stampede.DEFAULT_BUILD_MS for why that number is a labelled assumption.
    """
    n = run_stampede(get_settings().database_url, key="k-naive",
                     n_workers=8, use_lock=False, build_ms=800)
    assert n > 1  # stampede

def test_locked_single_rebuild():
    n = run_stampede(get_settings().database_url, key="k-locked",
                     n_workers=8, use_lock=True, build_ms=800)
    assert n == 1  # single-flight

@pytest.mark.parametrize("build_ms", [50, 200, 800])
def test_locked_is_one_regardless_of_build_duration(build_ms):
    """The load-bearing claim: single-flight holds at EVERY build duration.

    This is the invariant the go/no-go rests on ("no Redis"). The naive arm varies
    with build_ms; this one must not. If it ever does, `pg_advisory_lock` is not
    giving us single-flight and the recommendation changes.
    """
    n = run_stampede(get_settings().database_url, key=f"k-inv-{build_ms}",
                     n_workers=8, use_lock=True, build_ms=build_ms)
    assert n == 1
