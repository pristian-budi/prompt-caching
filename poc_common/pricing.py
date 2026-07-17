from __future__ import annotations

# USD per 1M tokens. Storage per 1M-tokens-per-hour. VERIFY 3.x rates at build time.
PRICING: dict[str, dict[str, float]] = {
    "gemini-2.5-flash-lite": {"input": 0.10, "cached": 0.01, "storage_per_hr": 1.00, "min_tokens": 2048},
    "gemini-3-flash-lite":   {"input": 0.25, "cached": 0.025, "storage_per_hr": 1.00, "min_tokens": 4096},
}


def call_cost_usd(model: str, prompt_tokens: int, cached_tokens: int) -> float:
    r = PRICING[model]
    billed_full = max(prompt_tokens - cached_tokens, 0)
    return (billed_full * r["input"] + cached_tokens * r["cached"]) / 1_000_000


def breakeven_reuses_per_hour(model: str) -> float:
    r = PRICING[model]
    return r["storage_per_hr"] / (r["input"] - r["cached"])
