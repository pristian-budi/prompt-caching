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
    n = run_stampede(get_settings().database_url, key="k-naive",
                     n_workers=8, use_lock=False, build_ms=50)
    assert n > 1  # stampede

def test_locked_single_rebuild():
    n = run_stampede(get_settings().database_url, key="k-locked",
                     n_workers=8, use_lock=True, build_ms=50)
    assert n == 1  # single-flight
