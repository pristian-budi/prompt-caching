from pocs.poc1_context_cost import (
    build_arms, cache_eligible, drug_restriction_shape_grid, SHAPE_GRID,
)

def test_arms_cover_matrix():
    arms = build_arms(models=["gemini-2.5-flash-lite", "gemini-3-flash-lite"])
    shapes = {a["shape"] for a in arms}
    modes = {a["mode"] for a in arms}
    assert shapes == {"large_block", "drug_restriction"}
    assert modes == {"none", "implicit", "explicit"}
    assert len(arms) == 2 * 3 * 2  # shapes × modes × models

def test_drug_restriction_not_cache_eligible():
    # real minimal-case prompt is ~370 tok (verified against production); a
    # 400-tok scaffold still sits below the 2048 floor
    assert cache_eligible("gemini-2.5-flash-lite", prompt_tokens=400) is False
    assert cache_eligible("gemini-2.5-flash-lite", prompt_tokens=3000) is True

def test_shape_grid_covers_every_row_and_is_monotonic():
    rows = drug_restriction_shape_grid(seed=1)
    assert len(rows) == len(SHAPE_GRID)
    # SHAPE_GRID is deliberately nested (each row a superset of the previous
    # on every axis), so token count is GUARANTEED non-decreasing -- this
    # pins that structural property, not a coincidence of the current values
    tokens = [r["prompt_tokens"] for r in rows]
    assert tokens == sorted(tokens), "shape grid should be monotonically non-decreasing by design"
    assert len(set(tokens)) == len(tokens), "expect each row to add strictly more content"

def test_shape_grid_minimal_row_below_floor_but_grid_is_not_averaged():
    rows = drug_restriction_shape_grid(seed=1)
    assert rows[0]["clears_2.5_floor"] is False  # minimal case: below the floor
    # the whole point of a grid over a point estimate: at least one plausible
    # shape is allowed to clear the floor, unlike the old single "156 tokens"
    # claim which implied every claim looks like the minimal case
    assert any(r["clears_2.5_floor"] for r in rows), (
        "expected at least one heavier shape (history+docs+OCR) to clear the "
        "2048 floor -- if none does, the sensitivity range needs wider shapes"
    )
