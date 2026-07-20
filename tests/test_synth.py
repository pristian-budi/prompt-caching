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

def test_drug_prompt_minimal_case_below_floor():
    """The minimal case (no history/docs/OCR) stays under the 2048 floor.

    Retraction: an earlier version of build_drug_prompt omitted whole
    production sections and measured ~156 tokens; the real minimum (verified
    against the live production prompt builder this session) is ~370. This
    pins the CORRECTED minimum, not the old wrong one — a regression back
    toward ~156 means a section went missing again.
    """
    rules = synth.gen_fornas_rules(1, seed=1)
    rx = synth.gen_prescription_inputs(1, dup_rate=0.0, seed=1)[0]
    prompt = synth.build_drug_prompt(rules[0], rx)
    assert "FORNAS" in prompt
    for header in ("Obat Lain dalam Resep", "Riwayat Resep Sebelumnya",
                   "Dokumen Pendukung", "Dokumen Pendukung (OCR PDF)"):
        assert header in prompt, f"missing production section: {header}"
    tokens = approx_token_count(prompt)
    assert 300 <= tokens < 2048, f"expected ~350-450 tok (real minimum ~370), got {tokens}"


def test_drug_prompt_shape_grid_stays_mostly_below_floor_but_ocr_can_clear_it():
    """POC 1's actual claim: a token-count TABLE across claim shapes, not one
    point. No history/docs stays comfortably below the floor; a page of OCR
    text pushes it toward — and can clear — the floor, which is the honest
    version of the old single-number "156, nowhere close" claim."""
    rules = synth.gen_fornas_rules(1, seed=1)
    rx = synth.gen_prescription_inputs(1, dup_rate=0.0, seed=1)[0]

    minimal = synth.build_drug_prompt(rules[0], rx)
    with_history_and_docs = synth.build_drug_prompt(
        rules[0], rx, **synth.gen_context_shape(
            n_historical_sessions=1, n_supporting_docs=1, ocr_paragraphs=0, seed=1))
    with_ocr = synth.build_drug_prompt(
        rules[0], rx, **synth.gen_context_shape(
            n_historical_sessions=1, n_supporting_docs=1, ocr_paragraphs=3, seed=1))

    t_min = approx_token_count(minimal)
    t_hist = approx_token_count(with_history_and_docs)
    t_ocr = approx_token_count(with_ocr)
    assert t_min < t_hist < t_ocr, "token count should grow monotonically with claim shape"
    assert t_min < 2048  # minimal case: below the floor
    # NOT asserting t_ocr < 2048 here on purpose — the schema places no bound on
    # history/doc count, so the tail is genuinely allowed to clear the floor.

def test_large_static_block_clears_floor():
    block = synth.build_large_static_block(target_tokens=3000, seed=1)
    assert approx_token_count(block) >= 2048


def test_refill_model_reproducible():
    a = synth.gen_prescription_inputs_refill_model(
        n_pairs=100, window_days=90, chronic_share=0.3, refill_cycle_days=30, seed=1)
    b = synth.gen_prescription_inputs_refill_model(
        n_pairs=100, window_days=90, chronic_share=0.3, refill_cycle_days=30, seed=1)
    assert a == b  # seeded -> identical


def test_refill_model_chronic_pairs_repeat_identically_acute_pairs_dont():
    """A chronic pair's refills are the SAME payload (byte-identical after
    deep-copy); this is what makes a 2nd+ occurrence a genuine exact-match hit
    rather than an injected one. Acute pairs contribute exactly one claim."""
    claims = synth.gen_prescription_inputs_refill_model(
        n_pairs=50, window_days=180, chronic_share=1.0, refill_cycle_days=30, seed=2)
    # chronic_share=1.0 -> every pair is chronic -> more claims than pairs
    assert len(claims) > 50
    distinct = {synth.canonical(c) for c in claims}
    assert len(distinct) < len(claims)  # repeats are genuinely duplicate content


def test_refill_model_zero_chronic_share_gives_no_repeats():
    claims = synth.gen_prescription_inputs_refill_model(
        n_pairs=100, window_days=180, chronic_share=0.0, refill_cycle_days=30, seed=3)
    assert len(claims) == 100  # every pair is acute -> exactly one claim each
