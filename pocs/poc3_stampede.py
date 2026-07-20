from __future__ import annotations
import threading
import time
from poc_common import db


def _worker(database_url: str, key: str, use_lock: bool, build_ms: int, wid: int) -> None:
    conn = db.connect(database_url)
    try:
        def get_or_build() -> None:
            if db.exact_get(conn, key) is not None:
                return
            time.sleep(build_ms / 1000)  # simulate expensive rebuild
            conn.execute("INSERT INTO rebuild_log (cache_key, worker) VALUES (%s,%s)",
                         (key, f"w{wid}"))
            db.exact_put(conn, key, "t", "v1", "m", key, {"built_by": wid})

        if use_lock:
            with db.advisory_lock(conn, key):
                get_or_build()
        else:
            get_or_build()
    finally:
        conn.close()


# `build_ms` models how long the thing behind the cache takes to produce a value,
# and it — not `n_workers` — is what decides this experiment. A worker only joins
# the stampede if it misses *while the first build is still running*, so the number
# of duplicate rebuilds is governed by
#
#     build duration / arrival window
#
# The old default of 50 ms put the experiment at build ~= arrival window, where only
# a fraction of workers collide and the count swings run to run (measured 1..16 at
# 16 workers). ClaimMind never operates there: a Gemini validate call takes seconds,
# and identical keys arrive together in a batch submit, so build >> arrival. 1500 ms
# models that regime. `run_sweep` publishes the full response curve so this choice
# can be checked rather than trusted.
DEFAULT_BUILD_MS = 1500


def run_stampede(database_url: str, key: str, n_workers: int,
                 use_lock: bool, build_ms: int = DEFAULT_BUILD_MS) -> int:
    """Returns the number of rebuilds that actually happened for `key`."""
    setup = db.connect(database_url)
    db.bootstrap_schema(setup)
    setup.execute("DELETE FROM rebuild_log WHERE cache_key = %s", (key,))
    setup.execute("DELETE FROM exact_cache WHERE cache_key = %s", (key,))
    setup.close()

    threads = [threading.Thread(target=_worker,
               args=(database_url, key, use_lock, build_ms, i))
               for i in range(n_workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    c = db.connect(database_url)
    n = c.execute("SELECT count(*) AS n FROM rebuild_log WHERE cache_key=%s",
                  (key,)).fetchone()["n"]
    c.close()
    return n


def run_sweep(database_url: str, n_workers: int = 16,
              build_ms_values: tuple[int, ...] = (50, 200, 800, 1500),
              trials: int = 3) -> list[dict]:
    """Naive rebuild count vs build duration, with the locked arm as control.

    The point of publishing the whole curve rather than one setting: the naive arm
    is a *response to a parameter*, so a single number can be made to say anything
    by choosing that parameter. Reporting every duration tried — including the ones
    where the naive arm looks harmless — is what makes DEFAULT_BUILD_MS auditable
    instead of merely asserted.

    The naive arm is returned as all `trials` values, never a mean: it is a
    high-variance quantity and an average would hide the spread that is the
    actual finding.
    """
    rows = []
    for ms in build_ms_values:
        naive = [run_stampede(database_url, f"sweep-n-{ms}-{i}", n_workers,
                              use_lock=False, build_ms=ms)
                 for i in range(trials)]
        locked = [run_stampede(database_url, f"sweep-l-{ms}-{i}", n_workers,
                               use_lock=True, build_ms=ms)
                  for i in range(trials)]
        rows.append({"build_ms": ms, "naive": naive, "locked": locked,
                     "n_workers": n_workers})
    return rows
