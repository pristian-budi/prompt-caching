from poc_common.pricing import call_cost_usd, breakeven_reuses_per_hour, PRICING

def test_cost_discounts_cached_tokens():
    full = call_cost_usd("gemini-2.5-flash-lite", prompt_tokens=1000, cached_tokens=0)
    cached = call_cost_usd("gemini-2.5-flash-lite", prompt_tokens=1000, cached_tokens=900)
    assert cached < full

def test_breakeven_positive():
    assert breakeven_reuses_per_hour("gemini-2.5-flash-lite") > 0

def test_all_models_have_min_tokens():
    for m in PRICING.values():
        assert "min_tokens" in m
