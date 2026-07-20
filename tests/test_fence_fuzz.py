"""Adversarial / property-based fuzzing of the determination fence.

tests/test_normalize.py pins ~6 hand-picked pairs we already knew were
hazardous (<5/>5, 50%/50, etc). That's necessary but can't catch a hazard
nobody thought to enumerate — it can only re-confirm hazards we already wrote
down. This file instead RANDOMLY GENERATES many realistic clinical-value
strings, applies a mutation labelled "cosmetic" (must be safe to merge) or
"meaningful" (must never merge), and checks `light` against the resulting
invariant over a battery an order of magnitude larger than any hand-written
list could practically cover.

No hypothesis/property-testing library dependency on purpose — this repo is
deliberately dependency-light so it stays runnable standalone in Colab. The
generator below is hand-rolled with a seeded stdlib `random.Random`, matching
the existing pattern in poc_common/synth.py.
"""
from __future__ import annotations
import random
import re

from poc_common.normalize import normalize_input

N_TRIALS = 300  # generated pairs per property — an order of magnitude beyond
                # the ~6 hand-picked pairs in test_normalize.py

_LABS = ["potassium", "kreatinin", "hasil lab", "kadar gula darah", "hba1c", "trombosit"]
_UNITS = ["mg", "mg/dl", "meq/l", "mmhg"]
_COMPARATORS = ["<", ">", "<=", ">=", ""]
_SIGNS = ["+", "-"]
_RATIO_RE = re.compile(r"(\d+)/(\d+)")


def _rand_value_string(rng: random.Random) -> str:
    """One randomly-assembled clinical-value string, e.g. 'potassium <5 mg'."""
    lab = rng.choice(_LABS)
    style = rng.choice(("comparator", "percent", "ratio", "sign"))
    if style == "comparator":
        cmp = rng.choice(_COMPARATORS)
        num = rng.randint(1, 200)
        unit = rng.choice(_UNITS)
        return f"{lab} {cmp}{num} {unit}".strip()
    if style == "percent":
        num = rng.randint(1, 100)
        return f"{lab} {num}%"
    if style == "ratio":
        a, b = rng.randint(60, 180), rng.randint(40, 120)
        return f"{lab} {a}/{b}"
    sign = rng.choice(_SIGNS)
    return f"{lab} ({sign})"


def _cosmetic_variant(s: str, rng: random.Random) -> str:
    """A mutation that preserves clinical meaning — light MAY merge this."""
    choice = rng.randint(0, 2)
    if choice == 0:
        return s.upper()
    if choice == 1 and " " in s:
        i = s.index(" ")
        return s[:i] + "  " + s[i + 1:]  # double one space
    return f"  {s}  "  # pad with leading/trailing whitespace


def _meaningful_variant(s: str, rng: random.Random) -> str | None:
    """A mutation that changes clinical meaning — light must NEVER merge this
    with the original. Returns None if no applicable mutation exists for `s`."""
    if "<=" in s:
        return s.replace("<=", ">=")
    if ">=" in s:
        return s.replace(">=", "<=")
    if "<" in s:
        return s.replace("<", ">")
    if ">" in s:
        return s.replace(">", "<")
    if "%" in s:
        return s.replace("%", "")
    m = _RATIO_RE.search(s)  # digit/digit only — a unit like "mg/dl" must not match
    if m:
        a, b = m.groups()
        return s[:m.start()] + f"{a}/{int(b) + 1}" + s[m.end():]
    if "(+)" in s:
        return s.replace("(+)", "(-)")
    if "(-)" in s:
        return s.replace("(-)", "(+)")
    d = re.search(r"\d+", s)
    if d:
        bumped = str(int(d.group(0)) + 1)
        return s[:d.start()] + bumped + s[d.end():]
    return None


def test_fuzz_light_never_merges_meaningful_mutations():
    """The core safety property, over N_TRIALS randomly generated clinical
    strings — not just the hand-picked pairs in test_normalize.py."""
    rng = random.Random(20260720)
    tested = 0
    for _ in range(N_TRIALS):
        seed = _rand_value_string(rng)
        variant = _meaningful_variant(seed, rng)
        if variant is None or variant == seed:
            continue
        tested += 1
        a = normalize_input({"x": seed}, level="light")
        b = normalize_input({"x": variant}, level="light")
        assert a != b, (
            f"LIGHT MERGED a clinically meaningful change: {seed!r} -> {variant!r} "
            f"(both normalized to {a!r})"
        )
    assert tested >= N_TRIALS * 0.8, f"generator produced too few valid mutations ({tested}/{N_TRIALS})"


def test_fuzz_light_may_merge_cosmetic_mutations():
    """Sanity check on the generator itself: cosmetic-only noise (case,
    whitespace) IS safe to merge under light, and does merge for at least
    some of the battery — confirms light isn't accidentally over-strict
    either (which would silently kill the hit rate for no safety benefit)."""
    rng = random.Random(20260720)
    merges = 0
    for _ in range(N_TRIALS):
        seed = _rand_value_string(rng)
        variant = _cosmetic_variant(seed, rng)
        a = normalize_input({"x": seed}, level="light")
        b = normalize_input({"x": variant}, level="light")
        if a == b:
            merges += 1
    assert merges > 0, "expected at least some cosmetic-only variants to merge under light"


def test_fuzz_aggressive_broadly_collapses_meaningful_mutations():
    """Strengthens 'aggressive is unsafe' from a couple of hand-picked examples
    (test_normalize.py) to a MEASURED fraction across a random battery —
    quantifies how broad the hazard actually is, not just that it exists."""
    rng = random.Random(20260720)
    tested = collapsed = 0
    for _ in range(N_TRIALS):
        seed = _rand_value_string(rng)
        variant = _meaningful_variant(seed, rng)
        if variant is None or variant == seed:
            continue
        tested += 1
        a = normalize_input({"x": seed}, level="aggressive")
        b = normalize_input({"x": variant}, level="aggressive")
        if a == b:
            collapsed += 1
    rate = collapsed / tested
    print(f"\naggressive collapsed {collapsed}/{tested} ({rate:.0%}) of meaningful mutations")
    assert rate > 0.15, (
        f"expected aggressive to broadly collapse comparator/percent/ratio/sign "
        f"mutations; only {rate:.0%} collapsed — hazard may be narrower than documented"
    )
