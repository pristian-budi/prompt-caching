from poc_common import synth
from poc_common.gemini import approx_token_count

def test_rules_shape():
    rules = synth.gen_fornas_rules(5, seed=1)
    assert len(rules) == 5
    r = rules[0]
    for f in ("rule_id", "item_name", "requirements", "restriction_logic", "max_prescription"):
        assert f in r
    assert r["restriction_logic"] in ("AND", "OR")

def test_prescriptions_reproducible_and_have_dupes():
    a = synth.gen_prescription_inputs(100, dup_rate=0.3, seed=7)
    b = synth.gen_prescription_inputs(100, dup_rate=0.3, seed=7)
    assert a == b  # seeded → identical
    distinct = {synth.canonical(x) for x in a}
    assert len(distinct) < 100  # duplicates present

def test_drug_prompt_is_small_scaffold():
    rules = synth.gen_fornas_rules(1, seed=1)
    rx = synth.gen_prescription_inputs(1, dup_rate=0.0, seed=1)[0]
    prompt = synth.build_drug_prompt(rules[0], rx)
    assert "FORNAS" in prompt
    assert approx_token_count(prompt) < 2048  # below explicit-cache floor — the whole point

def test_large_static_block_clears_floor():
    block = synth.build_large_static_block(target_tokens=3000, seed=1)
    assert approx_token_count(block) >= 2048
