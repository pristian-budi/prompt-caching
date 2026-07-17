from __future__ import annotations
import os
from typing import Any


def _require_unlock() -> None:
    if os.environ.get("POC4_UNLOCKED") != "1":
        raise RuntimeError(
            "POC 4 (semantic side door) is gated on Alfian's scope decision. "
            "Set POC4_UNLOCKED=1 only after approval. Semantic caching must never "
            "match-to-replace on a determination path."
        )


def run_threshold_sweep(conn, texts: list[str], thresholds: list[float]) -> dict[str, Any]:
    """When unlocked: embed texts, store in pgvector (HNSW cosine), find nearest
    neighbor per query at each threshold, and pair with hand-labels to compute
    hit-rate vs false-positive. Gated until POC4_UNLOCKED=1."""
    _require_unlock()
    # Implementation intentionally deferred until the gate opens; see spec §7 POC4.
    raise NotImplementedError("Unlock approved — implement embed+HNSW+label sweep here.")
