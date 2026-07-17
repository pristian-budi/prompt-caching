from __future__ import annotations
import json
import re
from typing import Any

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s.,+-]")   # keep . , + - so decimal doses AND clinical signs (+/-, gram±, Rh±) never merge
_UNIT_SPACE = re.compile(r"(\d)\s+(mg|ml|mcg|g|iu|unit)\b")


def _norm_str(s: str, level: str) -> str:
    s = _WS.sub(" ", s.strip().lower())
    if level == "aggressive":
        s = _PUNCT.sub("", s)
        s = _UNIT_SPACE.sub(r"\1\2", s)
    return s


def _norm(v: Any, level: str) -> Any:
    if isinstance(v, str):
        return _norm_str(v, level)
    if isinstance(v, dict):
        return {k: _norm(v[k], level) for k in v}
    if isinstance(v, list):
        return [_norm(x, level) for x in v]  # order preserved deliberately
    return v


# NOTE: only `light` normalization is safe on a determination path. `aggressive`
# strips other punctuation (e.g. < > % /) that can be clinically meaningful, so it
# is an EXPLORATORY hit-rate lever only — never gate a determination on it.
def normalize_input(payload: dict[str, Any], level: str = "light") -> str:
    """Canonical string form of a payload. `level`: 'light' | 'aggressive'.
    Numbers are never altered → dose/laterality/with-without always survive."""
    if level not in ("light", "aggressive"):
        raise ValueError(f"unknown level: {level}")
    return json.dumps(
        _norm(payload, level), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
