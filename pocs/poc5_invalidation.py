from __future__ import annotations
from typing import Any
from poc_common.normalize import normalize_input
from poc_common.keys import sha256_hex, namespaced_key
from poc_common import db


def run_invalidation(conn, inputs: list[dict[str, Any]], tenant: str, model: str,
                     old_version: str, new_version: str) -> dict[str, Any]:
    hashes = [sha256_hex(normalize_input(p, level="light")) for p in inputs]

    # populate under old_version
    for h in hashes:
        db.exact_put(conn, namespaced_key(tenant, old_version, model, h, level="light"),
                     tenant, old_version, model, h, {"verdict": "APPROVED", "ver": old_version})
    v1_populated = sum(
        db.exact_get(conn, namespaced_key(tenant, old_version, model, h, level="light")) is not None
        for h in hashes
    )

    # after bump: every lookup under new_version misses (orphaned by key)
    v2_hits = sum(
        db.exact_get(conn, namespaced_key(tenant, new_version, model, h, level="light")) is not None
        for h in hashes
    )

    v1_present = conn.execute(
        "SELECT count(*) AS n FROM exact_cache WHERE rule_version=%s", (old_version,)
    ).fetchone()["n"]

    return {
        "v1_populated": v1_populated,
        "v2_hits_before_build": v2_hits,
        "v1_rows_still_present": v1_present,
    }
