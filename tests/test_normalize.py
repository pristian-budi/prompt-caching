# tests/test_normalize.py
from poc_common.normalize import normalize_input

def test_light_collapses_case_and_space():
    a = normalize_input({"drug": "Sildenafil  50 mg"}, level="light")
    b = normalize_input({"drug": "sildenafil 50 mg"}, level="light")
    assert a == b

def test_light_preserves_unit_spacing():
    a = normalize_input({"drug": "sildenafil 50 mg"}, level="light")
    b = normalize_input({"drug": "sildenafil 50mg"}, level="light")
    assert a != b  # light does NOT merge unit spacing

def test_aggressive_merges_unit_spacing():
    a = normalize_input({"drug": "sildenafil 50 mg"}, level="aggressive")
    b = normalize_input({"drug": "sildenafil 50mg"}, level="aggressive")
    assert a == b

def test_dose_safety_invariant_both_levels():
    for lvl in ("light", "aggressive"):
        a = normalize_input({"drug": "sildenafil 50mg"}, level=lvl)
        b = normalize_input({"drug": "sildenafil 100mg"}, level=lvl)
        assert a != b, f"dose collapsed under {lvl}"

def test_dict_key_order_canonical():
    a = normalize_input({"a": "x", "b": "y"}, level="light")
    b = normalize_input({"b": "y", "a": "x"}, level="light")
    assert a == b

def test_list_order_preserved():
    a = normalize_input({"rx": ["a", "b"]}, level="light")
    b = normalize_input({"rx": ["b", "a"]}, level="light")
    assert a != b  # prescription order may be significant — never reorder lists

def test_aggressive_preserves_decimal_dose():
    a = normalize_input({"drug": "sildenafil 1.5mg"}, level="aggressive")
    b = normalize_input({"drug": "sildenafil 15mg"}, level="aggressive")
    assert a != b  # decimal point must survive — 10x dose difference

def test_aggressive_preserves_thousands_separator():
    a = normalize_input({"drug": "amoxicillin 1,500mg"}, level="aggressive")
    b = normalize_input({"drug": "amoxicillin 1500mg"}, level="aggressive")
    assert a != b

def test_aggressive_preserves_sign_lab_result():
    a = normalize_input({"lab": "HbsAg (+)"}, level="aggressive")
    b = normalize_input({"lab": "HbsAg (-)"}, level="aggressive")
    assert a != b  # positive vs negative must never collapse

def test_aggressive_preserves_gram_sign():
    a = normalize_input({"x": "gram +"}, level="aggressive")
    b = normalize_input({"x": "gram -"}, level="aggressive")
    assert a != b

# --- the class `aggressive` genuinely destroys -------------------------------
# normalize.py strips [^\w\s.,+-], which deletes < > % / — all clinically
# meaningful. These tests assert the DAMAGE rather than pretending it is absent:
# `light` must preserve the distinction, `aggressive` is documented to lose it.
# That is precisely why `aggressive` is barred from determination paths and why
# the level is part of the cache key (keys.namespaced_key).

def test_light_preserves_comparators():
    a = normalize_input({"lab": "potassium <5"}, level="light")
    b = normalize_input({"lab": "potassium >5"}, level="light")
    assert a != b  # opposite clinical meaning must survive on the safe level

def test_aggressive_DESTROYS_comparators():
    """Documents the hazard: < and > are stripped, so <5 and >5 merge."""
    a = normalize_input({"lab": "potassium <5"}, level="aggressive")
    b = normalize_input({"lab": "potassium >5"}, level="aggressive")
    assert a == b, "expected aggressive to merge comparators — hazard doc is stale"

def test_light_preserves_percent():
    a = normalize_input({"x": "50%"}, level="light")
    b = normalize_input({"x": "50"}, level="light")
    assert a != b

def test_aggressive_DESTROYS_percent():
    a = normalize_input({"x": "50%"}, level="aggressive")
    b = normalize_input({"x": "50"}, level="aggressive")
    assert a == b, "expected aggressive to merge percent — hazard doc is stale"

def test_light_preserves_slash_ratio():
    a = normalize_input({"bp": "120/80"}, level="light")
    b = normalize_input({"bp": "12080"}, level="light")
    assert a != b
