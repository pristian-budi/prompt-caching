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
# That RATIO argument is mechanism, not assumption, and holds regardless of the
# number below.
#
# DEFAULT_BUILD_MS ITSELF IS AN UNMEASURED ASSUMPTION, NOT A MEASUREMENT. A
# repo-wide search of cm-claim-validator-service (2026-07-20) found no
# persisted, aggregated latency figure for a real drug-restriction Gemini call
# anywhere — real per-call latency IS computed live in that service
# (validation_service.py, `llm_ms`) but only returned in the API response, never
# logged. 1500 is a plausible-sounding round number for "a Gemini call takes
# seconds," not something we measured. Treat it as one illustrative point on
# `run_sweep`'s curve, never as a calibrated default on its own — `run_sweep` is
# the primary artifact; this constant only picks which single number
# `run_stampede` uses when a sweep isn't being run.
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
              build_ms_values: tuple[int, ...] = (25, 50, 200, 800, 1500),
              trials: int = 3) -> list[dict]:
    """THE PRIMARY ARTIFACT for POC 3's naive arm — not DEFAULT_BUILD_MS.

    The naive arm is a *response to a parameter we never measured*, so a
    single number (e.g. "at 1500ms, naive=16") can be made to say anything by
    choosing that parameter, and would misrepresent an assumption as a
    finding. Reporting every duration tried — including the low end, where
    the naive arm looks nearly harmless — is what makes the claim honest:
    read this as "here is the shape of the risk as a function of an
    unmeasured latency," not "here is what will happen in production."

    The locked arm is the opposite kind of claim and is reported the same way
    for a different reason: it is invariant (1, always) at EVERY setting
    tried, which is what makes it a mechanism-tier claim rather than a
    distributional one — no amount of sweeping made it move.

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
