"""Maintainer-only drift guard: does poc_common/synth.py::build_drug_prompt still
match the real cm-claim-validator-service prompt's section structure?

SKIPPED BY DEFAULT. The POC is deliberately dependency-free of the ClaimMind
monorepo (it must run standalone in Colab), so `build_drug_prompt` is a
hand-copied, provenance-stamped vendor of the real prompt's structure, not a
live import. That means it CAN silently drift if production changes — which is
exactly how the original "156 tokens" defect happened (see
00-Start-Here-Notebook-Walkthrough.md Workstream 1 for the retraction).

To run this for real: check out "0. ClaimMind Core Engine" next to this repo
and set CLAIMMIND_MONOREPO_PATH to its root, then `uv run pytest
tests/test_prompt_fidelity_drift.py`. In CI / Colab / a bare checkout of this
repo alone, it skips rather than failing — there is nothing to compare against.
"""
from __future__ import annotations
import os
import re
from pathlib import Path

import pytest

MONOREPO_ENV = "CLAIMMIND_MONOREPO_PATH"
REAL_PROMPT_REL = "services/cm-claim-validator-service/app/prompts/v3/drug_restriction_validation.py"


def _real_prompt_path() -> Path | None:
    root = os.environ.get(MONOREPO_ENV)
    if not root:
        return None
    p = Path(root) / REAL_PROMPT_REL
    return p if p.exists() else None


pytestmark = pytest.mark.skipif(
    _real_prompt_path() is None,
    reason=f"set {MONOREPO_ENV} to a ClaimMind Core Engine checkout to run the fidelity drift guard",
)


def _headers(text: str) -> list[str]:
    """The '## Section' lines, in order — the structural fingerprint we care about."""
    return re.findall(r"^## (.+)$", text, flags=re.M)


def test_vendored_prompt_sections_match_production():
    real_source = _real_prompt_path().read_text(encoding="utf-8")
    m = re.search(r'return f"""(.*?)"""', real_source, flags=re.S)
    assert m, (
        "could not locate the f-string prompt body in the real source — "
        "build_validation_prompt's shape may have changed structurally; "
        "read it by hand and update this test's extraction regex."
    )
    real_headers = _headers(m.group(1))

    from poc_common import synth
    rules = synth.gen_fornas_rules(1, seed=1)
    rx = synth.gen_prescription_inputs(1, dup_rate=0.0, seed=1)[0]
    vendored_headers = _headers(synth.build_drug_prompt(rules[0], rx))

    assert vendored_headers == real_headers, (
        "poc_common/synth.py::build_drug_prompt has drifted from the real "
        f"prompt's section structure.\n  real:     {real_headers}\n  vendored: "
        f"{vendored_headers}\nUpdate build_drug_prompt to match, then bump the "
        "'read verbatim on' date in its docstring."
    )
