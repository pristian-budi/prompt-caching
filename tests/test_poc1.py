from pocs.poc1_context_cost import build_arms, cache_eligible

def test_arms_cover_matrix():
    arms = build_arms(models=["gemini-2.5-flash-lite", "gemini-3-flash-lite"])
    shapes = {a["shape"] for a in arms}
    modes = {a["mode"] for a in arms}
    assert shapes == {"large_block", "drug_restriction"}
    assert modes == {"none", "implicit", "explicit"}
    assert len(arms) == 2 * 3 * 2  # shapes × modes × models

def test_drug_restriction_not_cache_eligible():
    # ~400-token scaffold cannot use explicit cache on a 2048-floor model
    assert cache_eligible("gemini-2.5-flash-lite", prompt_tokens=400) is False
    assert cache_eligible("gemini-2.5-flash-lite", prompt_tokens=3000) is True
