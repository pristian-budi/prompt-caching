# tests/test_keys.py
from poc_common.keys import sha256_hex, namespaced_key, docs_hash, requirement_hash

def test_sha256_stable():
    assert sha256_hex("abc") == sha256_hex("abc")
    assert len(sha256_hex("abc")) == 64

def test_namespaced_key_shape():
    k = namespaced_key("tenantA", "v3", "gemini-2.5-flash-lite", "deadbeef")
    assert k == "tenantA:v3:gemini-2.5-flash-lite:light:deadbeef"

def test_key_isolates_normalization_level():
    """A row written under `aggressive` must be unreachable by a `light` probe.

    Without the level segment the two are byte-indistinguishable in exact_cache,
    so a light caller could be served an aggressive-merged verdict (e.g. the
    <5 / >5 collapse in test_normalize).
    """
    light = namespaced_key("t", "v1", "m", "samehash", level="light")
    aggr = namespaced_key("t", "v1", "m", "samehash", level="aggressive")
    assert light != aggr

def test_namespace_completeness_each_component_matters():
    base = dict(tenant_id="t", rule_version="v1", model="m", input_sha256="h", level="light")
    k = namespaced_key(**base)
    for field, other in [("tenant_id", "t2"), ("rule_version", "v2"),
                         ("model", "m2"), ("input_sha256", "h2"), ("level", "aggressive")]:
        assert namespaced_key(**{**base, field: other}) != k, f"{field} does not affect the key"

def test_requirement_hash_stable_and_logic_sensitive():
    a = requirement_hash(["r1", "r2"], "AND")
    b = requirement_hash(["r1", "r2"], "AND")
    c = requirement_hash(["r1", "r2"], "OR")
    assert a == b and a != c

def test_docs_hash_dose_sensitive():
    item_lo = {"item_name": "sildenafil", "qty": 30, "signa": "1x1",
               "strength": "50mg", "formulation": "tab"}
    item_hi = {**item_lo, "strength": "100mg"}
    patient = {"main_dx": "N48.4", "secondary_dx": ["E11"], "age": 55, "sex": "M"}
    assert docs_hash([], item_lo, patient) != docs_hash([], item_hi, patient)

def test_docs_hash_secondary_dx_order_independent():
    item = {"item_name": "x", "qty": 1, "signa": None, "strength": "1mg", "formulation": "tab"}
    p1 = {"main_dx": "A", "secondary_dx": ["E11", "I10"], "age": 40, "sex": "F"}
    p2 = {"main_dx": "A", "secondary_dx": ["I10", "E11"], "age": 40, "sex": "F"}
    assert docs_hash([], item, p1) == docs_hash([], item, p2)
