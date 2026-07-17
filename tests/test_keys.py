# tests/test_keys.py
from poc_common.keys import sha256_hex, namespaced_key, docs_hash, requirement_hash

def test_sha256_stable():
    assert sha256_hex("abc") == sha256_hex("abc")
    assert len(sha256_hex("abc")) == 64

def test_namespaced_key_shape():
    k = namespaced_key("tenantA", "v3", "gemini-2.5-flash-lite", "deadbeef")
    assert k == "tenantA:v3:gemini-2.5-flash-lite:deadbeef"

def test_requirement_hash_order_independent_logic_sensitive():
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
