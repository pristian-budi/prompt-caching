from __future__ import annotations
from typing import Any
from poc_common.normalize import normalize_input
from poc_common.keys import sha256_hex, namespaced_key
from poc_common import db, synth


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


# (label, n_pairs, window_days, chronic_share, refill_cycle_days). Every
# setting is a labelled ASSUMPTION about refill behavior, not a measurement —
# we have no real ClaimMind duplication data (out of scope, no production/Neon
# access — see 00-Start-Here-Notebook-Walkthrough.md Workstream 2b). Report
# the whole sweep; never quote one row as "the" hit rate.
#
# n_pairs is deliberately modest (~150, not ~1000): replay() does a real
# per-claim DB round-trip (measured ~5.5ms/claim locally), and the worst-case
# row here (50% chronic, 14d cycle, 180d window -> up to 12 refills/pair) can
# already produce ~1000 claims. This keeps the sweep fast enough to run in a
# test suite while still spanning a clearly distinguishable range.
REFILL_PARAM_GRID = (
    ("low chronic share (20%), 90d cycle", 150, 180, 0.20, 90),
    ("moderate chronic share (30%), 30d cycle", 150, 180, 0.30, 30),
    ("high chronic share (50%), 30d cycle", 150, 180, 0.50, 30),
    ("high chronic share (50%), 14d cycle", 150, 180, 0.50, 14),
)


def run_refill_sweep(
    conn, tenant: str, rule_version: str, model: str,
    param_grid: tuple = REFILL_PARAM_GRID, level: str = "light",
) -> list[dict[str, Any]]:
    """POC 2's actual claim: hit rate as an EMERGENT, measured property of a
    stated refill-behavior model, swept across plausible assumption settings —
    not a single number produced by injecting the answer and reading it back.

    `test_replay_hit_rate_tracks_dup_rate` (tests/test_poc2.py) still uses
    `synth.gen_prescription_inputs(dup_rate=...)` directly — that's a
    legitimate, different, tier-MECHANISM claim ("does replay() correctly find
    duplicates it's told exist"), not a distributional one. This function is
    the distributional replacement: nobody tells it what the hit rate will be,
    only what refill behavior to simulate.
    """
    rows = []
    for i, (label, n_pairs, window_days, chronic_share, cycle) in enumerate(param_grid):
        conn.execute("TRUNCATE exact_cache")
        inputs = synth.gen_prescription_inputs_refill_model(
            n_pairs=n_pairs, window_days=window_days,
            chronic_share=chronic_share, refill_cycle_days=cycle, seed=42 + i,
        )
        r = replay(conn, inputs, tenant, rule_version, model, level=level)
        rows.append({
            "assumption": label, "chronic_share": chronic_share,
            "refill_cycle_days": cycle, "window_days": window_days, **r,
        })
    return rows
