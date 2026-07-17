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


def run_stampede(database_url: str, key: str, n_workers: int,
                 use_lock: bool, build_ms: int = 50) -> int:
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
