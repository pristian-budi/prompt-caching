from __future__ import annotations
from typing import Any, Optional
from poc_common import synth, gemini
from poc_common.pricing import PRICING, call_cost_usd, breakeven_reuses_per_hour

SHAPES = ("large_block", "drug_restriction")
MODES = ("none", "implicit", "explicit")

# (label, n_historical_sessions, n_supporting_docs, ocr_paragraphs). No real
# frequency data exists for how common each shape is in production (out of
# scope -- no ClaimMind/Neon access, see
# 00-Start-Here-Notebook-Walkthrough.md Workstream 2a). This is a controlled
# sweep axis, not a forecast -- report every row, never collapse into a mean.
#
# Deliberately NESTED (each row is a superset of the previous on every axis)
# so token count is guaranteed non-decreasing -- and calibrated by direct
# measurement, not guessed: the last row is the smallest OCR volume in this
# progression that was actually observed to clear the 2048 floor. Without it,
# "the tail could plausibly clear the floor" would be an assertion no row
# here demonstrated -- the same failure mode as the original 156-token defect.
SHAPE_GRID = (
    ("minimal (no history/docs/OCR)", 0, 0, 0),
    ("+1 historical session, +1 doc", 1, 1, 0),
    ("+2 historical sessions, +2 docs", 2, 2, 0),
    ("+2 hist/docs, ~1 OCR page", 2, 2, 3),
    ("+2 hist/docs, ~3 OCR pages", 2, 2, 8),
    ("+2 hist/docs, ~5 OCR pages", 2, 2, 16),
    ("+2 hist/docs, ~6 OCR pages (crosses 2048)", 2, 2, 20),
)


def build_arms(models: list[str]) -> list[dict[str, str]]:
    return [
        {"shape": s, "mode": m, "model": md}
        for s in SHAPES for m in MODES for md in models
    ]


def cache_eligible(model: str, prompt_tokens: int) -> bool:
    return prompt_tokens >= PRICING[model]["min_tokens"]


def drug_restriction_shape_grid(seed: int = 1) -> list[dict[str, Any]]:
    """POC 1's actual claim: a token-count TABLE across plausible claim shapes,
    not a single point estimate.

    Retraction: an earlier version measured one prompt built by a
    `build_drug_prompt` that omitted whole production sections and reported
    "156 tokens" as though it were representative. The corrected minimum
    (verified against the real production prompt builder) is ~370 -- more
    than double -- and the schema places NO bound on historical-session or
    document count, so the tail is genuinely unverified without real data.
    Every row here is deterministic and reproducible; none is a forecast of
    what's typical.
    """
    rules = synth.gen_fornas_rules(1, seed=seed)
    rx = synth.gen_prescription_inputs(1, dup_rate=0.0, seed=seed)[0]
    rows = []
    for label, n_hist, n_docs, ocr_paras in SHAPE_GRID:
        shape = synth.gen_context_shape(
            n_historical_sessions=n_hist, n_supporting_docs=n_docs,
            ocr_paragraphs=ocr_paras, seed=seed,
        )
        prompt = synth.build_drug_prompt(rules[0], rx, **shape)
        tokens = gemini.approx_token_count(prompt)
        rows.append({
            "shape": label,
            "n_historical_sessions": n_hist, "n_supporting_docs": n_docs,
            "ocr_paragraphs": ocr_paras, "prompt_tokens": tokens,
            "clears_2.5_floor": cache_eligible("gemini-2.5-flash-lite", tokens),
            "clears_3.x_floor": cache_eligible("gemini-3-flash-lite", tokens),
        })
    return rows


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
