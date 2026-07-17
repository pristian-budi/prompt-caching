from __future__ import annotations
from typing import Any, Optional
from poc_common import synth, gemini
from poc_common.pricing import PRICING, call_cost_usd, breakeven_reuses_per_hour

SHAPES = ("large_block", "drug_restriction")
MODES = ("none", "implicit", "explicit")


def build_arms(models: list[str]) -> list[dict[str, str]]:
    return [
        {"shape": s, "mode": m, "model": md}
        for s in SHAPES for m in MODES for md in models
    ]


def cache_eligible(model: str, prompt_tokens: int) -> bool:
    return prompt_tokens >= PRICING[model]["min_tokens"]


def make_prompts(seed: int = 1) -> dict[str, str]:
    rules = synth.gen_fornas_rules(1, seed=seed)
    rx = synth.gen_prescription_inputs(1, dup_rate=0.0, seed=seed)[0]
    return {
        "large_block": synth.build_large_static_block(target_tokens=3000, seed=seed)
        + "\n\n## CASE\nCode this encounter per the tables above.",
        "drug_restriction": synth.build_drug_prompt(rules[0], rx),
    }


def run_arm(client, arm: dict[str, str], prompt: str,
            cached_name: Optional[str] = None) -> dict[str, Any]:
    """Execute one arm against the real API. `cached_name` is passed only for the
    explicit mode on an eligible prompt."""
    use_cache = arm["mode"] == "explicit" and cached_name is not None
    res = gemini.generate(client, arm["model"], prompt,
                          cached_content=cached_name if use_cache else None)
    return {
        **arm,
        "prompt_tokens": res.prompt_tokens,
        "cached_tokens": res.cached_tokens,
        "candidates_tokens": res.candidates_tokens,
        "ttft_s": round(res.ttft_s, 3),
        "cost_usd": call_cost_usd(arm["model"], res.prompt_tokens, res.cached_tokens),
    }
