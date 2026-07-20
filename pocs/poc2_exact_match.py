from __future__ import annotations
from typing import Any
from poc_common.normalize import normalize_input
from poc_common.keys import sha256_hex, namespaced_key
from poc_common import db


def replay(conn, inputs: list[dict[str, Any]], tenant: str, rule_version: str,
           model: str, level: str = "light") -> dict[str, Any]:
    hits = 0
    for payload in inputs:
        norm = normalize_input(payload, level=level)
        h = sha256_hex(norm)
        # level is part of the key: an aggressive-written row must never be
        # reachable by a light probe (aggressive can merge <5 / >5).
        key = namespaced_key(tenant, rule_version, model, h, level=level)
        if db.exact_get(conn, key) is not None:
            hits += 1
        else:
            db.exact_put(conn, key, tenant, rule_version, model, h, {"stub": "answer"})
    total = len(inputs)
    return {"total": total, "hits": hits, "hit_rate": hits / total if total else 0.0}
