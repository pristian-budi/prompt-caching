from types import SimpleNamespace
from poc_common.gemini import parse_usage, approx_token_count

def test_parse_usage_maps_four_numbers():
    usage = SimpleNamespace(
        prompt_token_count=1000, cached_content_token_count=800,
        candidates_token_count=120, total_token_count=1120,
    )
    p, c, cand, tot = parse_usage(usage)
    assert (p, c, cand, tot) == (1000, 800, 120, 1120)

def test_parse_usage_handles_missing_cached():
    usage = SimpleNamespace(
        prompt_token_count=500, candidates_token_count=50, total_token_count=550,
    )
    p, c, cand, tot = parse_usage(usage)
    assert c == 0 and p == 500

def test_approx_token_count_positive():
    assert approx_token_count("hello world") >= 1
