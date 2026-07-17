# Caching POC Suite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an agnostic, measurement-first POC notebook suite that proves — on real-shaped synthetic data — that caching cuts Gemini spend without altering a determination, producing the go/no-go evidence package for a monorepo-wide rollout.

**Architecture:** A standalone project in `00. Research/` (outside the monorepo, no service env). Pure plumbing lives in `poc_common/` (config, db, keys, normalize, synth, gemini, pricing, plot); experiment logic lives in `pocs/` (one tested module per POC); notebooks in `notebooks/` are thin wrappers that call `pocs.*` and render one chart each. Postgres is the backing store (production parity with Neon) via a `DATABASE_URL` seam — a local `pgvector/pgvector` container by default, real Neon for a fidelity run.

**Tech Stack:** Python 3.12 · `uv` · `google-genai` (AI Studio) · `psycopg[binary]` v3 + Postgres/pgvector · `pytest` · `matplotlib`/`pandas` · Jupyter.

---

## Prerequisites (build-time inputs — resolve as you go)

- A Gemini AI Studio API key in `GEMINI_API_KEY` (POC 1 only; all other POCs run without it).
- Docker available for the local Postgres, OR a `DATABASE_URL` to any reachable Postgres.
- Confirm `MODEL_SECONDARY` id (`gemini-3-flash-lite` assumed; verify it exists on your key — Task 8 has a probe cell).
- Optional real data: if a FORNAS export / anonymized claim log surfaces, drop into `data/real/` and flip the seam (Task 5 leaves the hook).

## File structure

```
00. Research/
├─ pyproject.toml            # deps + pytest config
├─ docker-compose.yml        # local pgvector Postgres on :5433
├─ .env.example              # DATABASE_URL, GEMINI_API_KEY, MODEL_PRIMARY/SECONDARY
├─ .gitignore                # .env, data/real/, outputs/, __pycache__
├─ README.md                 # how to run cold
├─ poc_common/               # PLUMBING ONLY (no CacheManager)
│  ├─ __init__.py
│  ├─ config.py              # get_settings()
│  ├─ normalize.py           # conservative normalization (light/aggressive)
│  ├─ keys.py                # sha256, namespaced_key, docs_hash, requirement_hash
│  ├─ db.py                  # connect, bootstrap_schema, exact_get/put, advisory_lock
│  ├─ synth.py               # gen_fornas_rules, gen_prescription_inputs, build_drug_prompt, build_large_static_block
│  ├─ gemini.py              # client, generate, parse_usage, create_cache
│  ├─ pricing.py             # per-model rates, call_cost_usd, breakeven_reuses_per_hour
│  └─ plot.py                # shared matplotlib styling
├─ pocs/                     # EXPERIMENT LOGIC (tested)
│  ├─ __init__.py
│  ├─ poc1_context_cost.py
│  ├─ poc2_exact_match.py
│  ├─ poc3_stampede.py
│  ├─ poc5_invalidation.py
│  └─ poc4_semantic.py       # GATED
├─ notebooks/                # THIN wrappers → one chart each
│  ├─ POC1_context_cost.ipynb
│  ├─ POC2_exact_match_hitrate.ipynb
│  ├─ POC3_advisory_lock_stampede.ipynb
│  ├─ POC5_version_invalidation.ipynb
│  └─ POC4_semantic_threshold.ipynb   # GATED: DO-NOT-RUN
├─ tests/                    # pytest, mirrors poc_common/ + pocs/
├─ outputs/                  # generated charts (gitignored)
└─ docs/plans/2026-07-18-caching-poc-suite.md
```

**Build order:** Task 0 (scaffold) → 1–7 (plumbing, TDD) → **POC 1** (Task 8, checkpoint here) → **POC 2** (Task 9) → **POC 3 + POC 5** (Tasks 10, 11) → **POC 4** (Task 12, gated scaffold) → SUMMARY (Task 13).

---

### Task 0: Scaffold the project

**Files:**
- Create: `pyproject.toml`, `docker-compose.yml`, `.env.example`, `.gitignore`, `README.md`, `poc_common/__init__.py`, `pocs/__init__.py`, `tests/__init__.py`

- [ ] **Step 1: Init git in `00. Research/`**

Run:
```bash
cd "/d/1. Iannn/2. Work/14. MTA/1. ClaimMind/1. Code/00. Research"
git init
```
Expected: `Initialized empty Git repository`.

- [ ] **Step 2: Create `pyproject.toml`**

```toml
[project]
name = "caching-poc"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "google-genai>=1.0.0",
    "psycopg[binary]>=3.2",
    "pgvector>=0.3.6",
    "matplotlib>=3.9",
    "pandas>=2.2",
    "numpy>=2.0",
    "python-dotenv>=1.0",
]

[dependency-groups]
dev = ["pytest>=8.3", "jupyter>=1.1", "ipykernel>=6.29"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-v"

[tool.uv]
package = false
```

- [ ] **Step 3: Create `docker-compose.yml`**

```yaml
services:
  db:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: poc
      POSTGRES_PASSWORD: poc
      POSTGRES_DB: caching_poc
    ports:
      - "5433:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U poc -d caching_poc"]
      interval: 3s
      timeout: 3s
      retries: 10
volumes:
  pgdata: {}
```

- [ ] **Step 4: Create `.env.example`**

```bash
# Local Postgres (default). For the fidelity run, swap in your Neon URL.
DATABASE_URL=postgresql://poc:poc@127.0.0.1:5433/caching_poc
# POC 1 only:
GEMINI_API_KEY=
MODEL_PRIMARY=gemini-2.5-flash-lite
MODEL_SECONDARY=gemini-3-flash-lite
```

- [ ] **Step 5: Create `.gitignore`**

```gitignore
.env
data/real/
outputs/
__pycache__/
*.pyc
.venv/
.ipynb_checkpoints/
```

- [ ] **Step 6: Create package markers and README stub**

`poc_common/__init__.py`, `pocs/__init__.py`, `tests/__init__.py` — each an empty file.

`README.md`:
```markdown
# Caching POC Suite

Agnostic, measurement-first proof that caching cuts Gemini spend without altering
a determination. See `docs/plans/2026-07-18-caching-poc-suite.md`.

## Run cold
1. `cp .env.example .env` and fill `GEMINI_API_KEY` (POC 1 only).
2. `docker compose up -d db`
3. `uv sync --group dev`
4. `uv run pytest`
5. `uv run jupyter lab` → run a notebook in `notebooks/`.
```

- [ ] **Step 7: Install and verify**

Run:
```bash
uv sync --group dev
uv run python -c "import psycopg, google.genai, matplotlib; print('ok')"
```
Expected: `ok`.

- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "chore: scaffold caching POC suite"
```

---

### Task 1: `config.py` — settings from env

**Files:**
- Create: `poc_common/config.py`
- Test: `tests/test_config.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_config.py
import os
from poc_common.config import get_settings

def test_defaults(monkeypatch):
    for k in ["DATABASE_URL", "GEMINI_API_KEY", "MODEL_PRIMARY", "MODEL_SECONDARY"]:
        monkeypatch.delenv(k, raising=False)
    s = get_settings()
    assert s.model_primary == "gemini-2.5-flash-lite"
    assert s.database_url.startswith("postgresql://")
    assert s.synthetic_dir.name == "synthetic"

def test_env_override(monkeypatch):
    monkeypatch.setenv("MODEL_PRIMARY", "custom-model")
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    s = get_settings()
    assert s.model_primary == "custom-model"
    assert s.database_url == "postgresql://x/y"
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: poc_common.config`.

- [ ] **Step 3: Implement `poc_common/config.py`**

```python
from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    database_url: str
    gemini_api_key: str
    model_primary: str
    model_secondary: str
    data_dir: Path
    synthetic_dir: Path
    real_dir: Path


def get_settings() -> Settings:
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql://poc:poc@127.0.0.1:5433/caching_poc"
        ),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        model_primary=os.environ.get("MODEL_PRIMARY", "gemini-2.5-flash-lite"),
        model_secondary=os.environ.get("MODEL_SECONDARY", "gemini-3-flash-lite"),
        data_dir=_ROOT / "data",
        synthetic_dir=_ROOT / "data" / "synthetic",
        real_dir=_ROOT / "data" / "real",
    )
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_config.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add poc_common/config.py tests/test_config.py
git commit -m "feat: config settings from env"
```

---

### Task 2: `normalize.py` — conservative normalization

**Files:**
- Create: `poc_common/normalize.py`
- Test: `tests/test_normalize.py`

**Why:** Normalization drives exact-match hit rate. It must raise the hit rate without ever merging clinically distinct inputs. Two levels: `light` (case + whitespace) and `aggressive` (also strips punctuation and unit spacing). The **safety invariant**: under *both* levels, `50mg` and `100mg` must hash differently.

- [ ] **Step 1: Write the failing test**

```python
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

def test_aggressive_preserves_decimal_dose():
    a = normalize_input({"drug": "sildenafil 1.5mg"}, level="aggressive")
    b = normalize_input({"drug": "sildenafil 15mg"}, level="aggressive")
    assert a != b  # decimal point must survive — 10x dose difference

def test_aggressive_preserves_thousands_separator():
    a = normalize_input({"drug": "amoxicillin 1,500mg"}, level="aggressive")
    b = normalize_input({"drug": "amoxicillin 1500mg"}, level="aggressive")
    assert a != b

def test_dict_key_order_canonical():
    a = normalize_input({"a": "x", "b": "y"}, level="light")
    b = normalize_input({"b": "y", "a": "x"}, level="light")
    assert a == b

def test_list_order_preserved():
    a = normalize_input({"rx": ["a", "b"]}, level="light")
    b = normalize_input({"rx": ["b", "a"]}, level="light")
    assert a != b  # prescription order may be significant — never reorder lists
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_normalize.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `poc_common/normalize.py`**

```python
from __future__ import annotations
import json
import re
from typing import Any

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s.,+-]")  # keep . , + - so decimal doses AND clinical signs (+/-) never merge; aggressive is exploratory-only, never determination-safe
_UNIT_SPACE = re.compile(r"(\d)\s+(mg|ml|mcg|g|iu|unit)\b")


def _norm_str(s: str, level: str) -> str:
    s = _WS.sub(" ", s.strip().lower())
    if level == "aggressive":
        s = _PUNCT.sub("", s)
        s = _UNIT_SPACE.sub(r"\1\2", s)
    return s


def _norm(v: Any, level: str) -> Any:
    if isinstance(v, str):
        return _norm_str(v, level)
    if isinstance(v, dict):
        return {k: _norm(v[k], level) for k in v}
    if isinstance(v, list):
        return [_norm(x, level) for x in v]  # order preserved deliberately
    return v


def normalize_input(payload: dict[str, Any], level: str = "light") -> str:
    """Canonical string form of a payload. `level`: 'light' | 'aggressive'.
    Numbers are never altered → dose/laterality/with-without always survive."""
    if level not in ("light", "aggressive"):
        raise ValueError(f"unknown level: {level}")
    return json.dumps(
        _norm(payload, level), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_normalize.py -v`
Expected: PASS (6 passed).

- [ ] **Step 5: Commit**

```bash
git add poc_common/normalize.py tests/test_normalize.py
git commit -m "feat: conservative input normalization with dose-safety invariant"
```

---

### Task 3: `keys.py` — hashes mirroring production

**Files:**
- Create: `poc_common/keys.py`
- Test: `tests/test_keys.py`

**Why:** POC 2's number only transfers to prod if the key mirrors the live `drug_validation_cache` structure — `build_docs_hash` (docs+item+patient) and `build_requirement_hash` (requirements+logic) from `cm-claim-validator-service`.

- [ ] **Step 1: Write the failing test**

```python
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_keys.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `poc_common/keys.py`**

```python
from __future__ import annotations
import hashlib
import json
from typing import Any


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def namespaced_key(tenant_id: str, rule_version: str, model: str, input_sha256: str) -> str:
    return f"{tenant_id}:{rule_version}:{model}:{input_sha256}"


def requirement_hash(requirements: list[str], logic: str) -> str:
    payload = json.dumps(
        {"requirements": requirements, "logic": logic},
        sort_keys=True, ensure_ascii=False,
    )
    return sha256_hex(payload)


def docs_hash(
    supporting_documents: list[dict[str, Any]],
    item: dict[str, Any],
    patient: dict[str, Any],
) -> str:
    """Mirrors cm-claim-validator build_docs_hash: docs + mutable item fields +
    core patient profile. secondary_dx sorted (order-independent); dose preserved."""
    payload = json.dumps(
        {
            "docs": [
                [d.get("document_type"), d.get("date"), d.get("content")]
                for d in supporting_documents
            ],
            "item": [
                item.get("item_name"), item.get("qty"), item.get("signa"),
                item.get("strength"), item.get("formulation"),
            ],
            "patient": [
                patient.get("main_dx"),
                sorted(patient.get("secondary_dx", [])),
                patient.get("age"),
                patient.get("sex"),
            ],
        },
        sort_keys=True, ensure_ascii=False,
    )
    return sha256_hex(payload)
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_keys.py -v`
Expected: PASS (5 passed).

- [ ] **Step 5: Commit**

```bash
git add poc_common/keys.py tests/test_keys.py
git commit -m "feat: cache keys mirroring prod docs/requirement hashes"
```

---

### Task 4: `db.py` — Postgres store, get/put, advisory lock

**Files:**
- Create: `poc_common/db.py`
- Test: `tests/test_db.py`

**Note:** These tests need the Postgres from `docker compose up -d db`. They skip cleanly if `DATABASE_URL` is unreachable.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_db.py
import json
import pytest
import psycopg
from poc_common.config import get_settings
from poc_common import db

@pytest.fixture()
def conn():
    s = get_settings()
    try:
        c = db.connect(s.database_url)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable — run: docker compose up -d db")
    db.bootstrap_schema(c)
    c.execute("TRUNCATE exact_cache")
    yield c
    c.close()

def test_put_then_get(conn):
    key = "t:v1:m:abc"
    db.exact_put(conn, key, "t", "v1", "m", "abc", {"status": "APPROVED"})
    row = db.exact_get(conn, key)
    assert row is not None
    assert row["answer"] == {"status": "APPROVED"}

def test_get_missing_returns_none(conn):
    assert db.exact_get(conn, "nope") is None

def test_expired_row_is_miss(conn):
    key = "t:v1:m:exp"
    db.exact_put(conn, key, "t", "v1", "m", "exp", {"x": 1}, ttl_seconds=-1)
    assert db.exact_get(conn, key) is None

def test_advisory_lock_roundtrip(conn):
    with db.advisory_lock(conn, "some-key"):
        pass  # acquire + release without error
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_db.py -v`
Expected: FAIL — `ModuleNotFoundError` (or SKIP if DB down — start it first).

- [ ] **Step 3: Implement `poc_common/db.py`**

```python
from __future__ import annotations
import contextlib
import json
from typing import Any, Iterator, Optional
import psycopg
from psycopg.rows import dict_row

_SCHEMA = """
CREATE TABLE IF NOT EXISTS exact_cache (
    cache_key    TEXT PRIMARY KEY,
    tenant_id    TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    model        TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    answer       JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_exact_cache_expires ON exact_cache (expires_at);
CREATE TABLE IF NOT EXISTS rebuild_log (
    id BIGSERIAL PRIMARY KEY,
    cache_key TEXT NOT NULL,
    worker TEXT NOT NULL,
    at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def connect(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url, row_factory=dict_row, autocommit=True)


def bootstrap_schema(conn: psycopg.Connection) -> None:
    conn.execute(_SCHEMA)


def exact_get(conn: psycopg.Connection, cache_key: str) -> Optional[dict[str, Any]]:
    cur = conn.execute(
        """SELECT * FROM exact_cache
           WHERE cache_key = %s
             AND (expires_at IS NULL OR expires_at > now())""",
        (cache_key,),
    )
    return cur.fetchone()


def exact_put(
    conn: psycopg.Connection,
    cache_key: str,
    tenant_id: str,
    rule_version: str,
    model: str,
    input_sha256: str,
    answer: dict[str, Any],
    ttl_seconds: Optional[int] = None,
) -> None:
    expires = None if ttl_seconds is None else f"now() + interval '{ttl_seconds} seconds'"
    if expires is None:
        conn.execute(
            """INSERT INTO exact_cache
               (cache_key, tenant_id, rule_version, model, input_sha256, answer)
               VALUES (%s,%s,%s,%s,%s,%s)
               ON CONFLICT (cache_key) DO NOTHING""",
            (cache_key, tenant_id, rule_version, model, input_sha256, json.dumps(answer)),
        )
    else:
        conn.execute(
            f"""INSERT INTO exact_cache
                (cache_key, tenant_id, rule_version, model, input_sha256, answer, expires_at)
                VALUES (%s,%s,%s,%s,%s,%s, {expires})
                ON CONFLICT (cache_key) DO NOTHING""",
            (cache_key, tenant_id, rule_version, model, input_sha256, json.dumps(answer)),
        )


@contextlib.contextmanager
def advisory_lock(conn: psycopg.Connection, key: str) -> Iterator[None]:
    """Session-level advisory lock keyed by hashtext(key). Each concurrent worker
    must use its OWN connection for this to serialize them."""
    conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (key,))
    try:
        yield
    finally:
        conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (key,))
```

- [ ] **Step 4: Run to verify it passes**

Run:
```bash
docker compose up -d db
uv run pytest tests/test_db.py -v
```
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add poc_common/db.py tests/test_db.py
git commit -m "feat: postgres exact-cache store + advisory lock"
```

---

### Task 5: `synth.py` — faithful synthetic corpus

**Files:**
- Create: `poc_common/synth.py`
- Test: `tests/test_synth.py`

**Why:** One generator feeds POC 1 (both prompt shapes), POC 2, and POC 4 so they measure a *coherent* corpus. `gen_fornas_rules` matches `fornas_rules_v2` fields; `build_drug_prompt` mirrors `build_validation_prompt` (small static scaffold); `build_large_static_block` produces the SNOMED/Grouper-shaped ≥2k-token static block. `dup_rate` controls how many prescription inputs are exact repeats (drives POC 2). All generation is seeded → reproducible.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_synth.py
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_synth.py -v`
Expected: FAIL — `ModuleNotFoundError` (synth and/or gemini.approx_token_count).

- [ ] **Step 3: Implement `poc_common/synth.py`**

```python
from __future__ import annotations
import json
import random
from typing import Any

_DRUGS = [
    ("sildenafil", ["50mg", "100mg"]), ("warfarin", ["2mg", "5mg"]),
    ("insulin glargine", ["100iu"]), ("atorvastatin", ["10mg", "20mg", "40mg"]),
    ("metformin", ["500mg", "850mg"]), ("clopidogrel", ["75mg"]),
    ("omeprazole", ["20mg"]), ("amlodipine", ["5mg", "10mg"]),
]
_SEX = ["M", "F"]
_DX = ["N48.4", "I10", "E11.9", "E11.65", "I25.10", "K21.9", "Z79.4"]
_REQ_POOL = [
    "Diagnosis sesuai indikasi FORNAS tercantum",
    "Hasil laboratorium pendukung tersedia",
    "Resep dari dokter spesialis terkait",
    "Tidak melebihi batas kuantitas per bulan",
    "Surat keterangan diagnosis terlampir",
]


def gen_fornas_rules(n: int, seed: int = 0) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    rules = []
    for i in range(n):
        name, strengths = rng.choice(_DRUGS)
        k = rng.randint(1, 3)
        rules.append({
            "rule_id": f"rule_{i:05d}",
            "item_id": f"item_{i:05d}",
            "ruleset_id": "fornas_2026_v3",
            "item_name": name,
            "formulation": "tablet",
            "strength": rng.choice(strengths),
            "requirements": rng.sample(_REQ_POOL, k),
            "restriction_logic": rng.choice(["AND", "OR"]),
            "docs_used": ["surat_diagnosis", "hasil_lab"],
            "fpk_type": ["TL"],
            "max_prescription": {"quantity": rng.choice([30, 60, 90]), "period": "bulan"},
            "activation_status": "active",
        })
    return rules


def gen_prescription_inputs(n: int, dup_rate: float = 0.0, seed: int = 0) -> list[dict[str, Any]]:
    rng = random.Random(seed)

    def _one() -> dict[str, Any]:
        name, strengths = rng.choice(_DRUGS)
        return {
            "tenant_id": "hospital_A",
            "item": {
                "item_name": name, "qty": rng.choice([30, 60, 90]),
                "signa": rng.choice(["1x1", "2x1", "3x1"]),
                "strength": rng.choice(strengths), "formulation": "tablet",
            },
            "patient": {
                "main_dx": rng.choice(_DX),
                "secondary_dx": rng.sample(_DX, rng.randint(0, 2)),
                "age": rng.randint(20, 80), "sex": rng.choice(_SEX),
            },
            "supporting_documents": [],
        }

    base_count = max(1, int(n * (1 - dup_rate)))
    base = [_one() for _ in range(base_count)]
    out = list(base)
    while len(out) < n:
        out.append(json.loads(json.dumps(rng.choice(base))))  # deep-copy a repeat
    rng.shuffle(out)
    return out[:n]


def canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def build_drug_prompt(rule: dict[str, Any], rx: dict[str, Any]) -> str:
    """Mirrors cm-claim-validator build_validation_prompt: a small static scaffold
    with per-item variable content interpolated near the top."""
    reqs = "\n".join(f"{i}. {r}" for i, r in enumerate(rule["requirements"], 1))
    item, patient = rx["item"], rx["patient"]
    return f"""Kamu adalah validator kepatuhan resep obat terhadap Formularium Nasional (FORNAS) Indonesia.

## Obat yang Divalidasi
Nama obat    : {item['item_name']}
Jumlah (qty) : {item['qty']}
Signa        : {item['signa']}

## Syarat Restriksi FORNAS (dinilai SATU PER SATU)
{reqs}

## Profil Pasien
Usia              : {patient['age']} tahun
Jenis kelamin     : {patient['sex']}
Diagnosis utama   : {patient['main_dx']}

## Instruksi
Nilai SETIAP syarat restriksi secara INDEPENDEN. Return JSON:
{{"requirement_results": [{{"requirement_index": 1, "satisfied": true, "reasoning": "..."}}]}}
"""


def build_large_static_block(target_tokens: int = 3000, seed: int = 0) -> str:
    """SNOMED/Grouper-shaped static reference: a big system instruction + a long
    reference table. Padded deterministically until it clears target_tokens."""
    rng = random.Random(seed)
    header = (
        "You are a clinical coding assistant. Apply the following ICD/PNPK reference "
        "tables exactly. Do not infer beyond the tables.\n\n## REFERENCE TABLE\n"
    )
    rows = []
    i = 0
    # ~1 token per ~4 chars; loop until we clear the target
    while len(header) + sum(len(r) for r in rows) < target_tokens * 4:
        code = f"{rng.choice('ABCDEFGHIJKNQRSTZ')}{rng.randint(0,99):02d}.{rng.randint(0,9)}"
        rows.append(f"{i:04d} | {code} | reference description for {code} | mandatory-doc | tier-TL\n")
        i += 1
    return header + "".join(rows)
```

- [ ] **Step 4: Add `approx_token_count` to `poc_common/gemini.py`** (needed by tests now; full module in Task 6)

```python
# poc_common/gemini.py  (create with this helper first)
from __future__ import annotations


def approx_token_count(text: str) -> int:
    """Rough offline estimate (~4 chars/token). For billed truth use the SDK in POC 1."""
    return max(1, len(text) // 4)
```

- [ ] **Step 5: Run to verify it passes**

Run: `uv run pytest tests/test_synth.py -v`
Expected: PASS (4 passed).

- [ ] **Step 6: Commit**

```bash
git add poc_common/synth.py poc_common/gemini.py tests/test_synth.py
git commit -m "feat: faithful synthetic corpus + token estimate"
```

---

### Task 6: `gemini.py` — client, generate, usage parsing, cache create

**Files:**
- Modify: `poc_common/gemini.py`
- Test: `tests/test_gemini.py`

**Why:** The real `generate()`/`create_cache()` calls cost money and need a key, so they're exercised manually in POC 1. What we TDD here is the **pure** `parse_usage` — turning an SDK usage object into our four numbers — because that's where accounting bugs hide.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_gemini.py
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_gemini.py -v`
Expected: FAIL — `ImportError: cannot import name 'parse_usage'`.

- [ ] **Step 3: Extend `poc_common/gemini.py`**

```python
from __future__ import annotations
import time
from dataclasses import dataclass
from typing import Any, Optional


def approx_token_count(text: str) -> int:
    return max(1, len(text) // 4)


def parse_usage(usage: Any) -> tuple[int, int, int, int]:
    return (
        getattr(usage, "prompt_token_count", 0) or 0,
        getattr(usage, "cached_content_token_count", 0) or 0,
        getattr(usage, "candidates_token_count", 0) or 0,
        getattr(usage, "total_token_count", 0) or 0,
    )


@dataclass
class CallResult:
    text: str
    prompt_tokens: int
    cached_tokens: int
    candidates_tokens: int
    total_tokens: int
    ttft_s: float
    latency_s: float


def get_client(api_key: str):
    from google import genai
    return genai.Client(api_key=api_key)


def create_cache(client, model: str, static_block: str, ttl_seconds: int = 3600,
                 system_instruction: Optional[str] = None) -> str:
    from google.genai import types
    cache = client.caches.create(
        model=model,
        config=types.CreateCachedContentConfig(
            contents=[static_block],
            system_instruction=system_instruction,
            ttl=f"{ttl_seconds}s",
        ),
    )
    return cache.name


def generate(client, model: str, prompt: str, cached_content: Optional[str] = None,
             response_json: bool = True) -> CallResult:
    """Streaming call so we can capture true time-to-first-token."""
    from google.genai import types
    cfg = types.GenerateContentConfig(
        cached_content=cached_content,
        response_mime_type="application/json" if response_json else None,
    )
    t0 = time.perf_counter()
    ttft = None
    chunks: list[str] = []
    usage = None
    for chunk in client.models.generate_content_stream(model=model, contents=prompt, config=cfg):
        if ttft is None:
            ttft = time.perf_counter() - t0
        if chunk.text:
            chunks.append(chunk.text)
        if getattr(chunk, "usage_metadata", None):
            usage = chunk.usage_metadata
    latency = time.perf_counter() - t0
    p, c, cand, tot = parse_usage(usage) if usage else (0, 0, 0, 0)
    return CallResult("".join(chunks), p, c, cand, tot, ttft or latency, latency)
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_gemini.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add poc_common/gemini.py tests/test_gemini.py
git commit -m "feat: gemini client + usage parsing + explicit cache create"
```

---

### Task 7: `pricing.py` + `plot.py`

**Files:**
- Create: `poc_common/pricing.py`, `poc_common/plot.py`
- Test: `tests/test_pricing.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_pricing.py
from poc_common.pricing import call_cost_usd, breakeven_reuses_per_hour, PRICING

def test_cost_discounts_cached_tokens():
    full = call_cost_usd("gemini-2.5-flash-lite", prompt_tokens=1000, cached_tokens=0)
    cached = call_cost_usd("gemini-2.5-flash-lite", prompt_tokens=1000, cached_tokens=900)
    assert cached < full

def test_breakeven_positive():
    assert breakeven_reuses_per_hour("gemini-2.5-flash-lite") > 0

def test_all_models_have_min_tokens():
    for m in PRICING.values():
        assert "min_tokens" in m
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_pricing.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `poc_common/pricing.py`**

```python
from __future__ import annotations

# USD per 1M tokens. Storage per 1M-tokens-per-hour. VERIFY 3.x rates at build time.
PRICING: dict[str, dict[str, float]] = {
    "gemini-2.5-flash-lite": {"input": 0.10, "cached": 0.01, "storage_per_hr": 1.00, "min_tokens": 2048},
    "gemini-3-flash-lite":   {"input": 0.25, "cached": 0.025, "storage_per_hr": 1.00, "min_tokens": 4096},
}


def call_cost_usd(model: str, prompt_tokens: int, cached_tokens: int) -> float:
    r = PRICING[model]
    billed_full = max(prompt_tokens - cached_tokens, 0)
    return (billed_full * r["input"] + cached_tokens * r["cached"]) / 1_000_000


def breakeven_reuses_per_hour(model: str) -> float:
    r = PRICING[model]
    return r["storage_per_hr"] / (r["input"] - r["cached"])
```

- [ ] **Step 4: Implement `poc_common/plot.py`**

```python
from __future__ import annotations
from pathlib import Path
import matplotlib.pyplot as plt

PALETTE = {"none": "#8B93A3", "implicit": "#4FC3E8", "explicit": "#F5A623",
           "good": "#2E9E7B", "bad": "#E1635A"}


def apply_style() -> None:
    plt.rcParams.update({
        "figure.figsize": (8, 4.5), "figure.dpi": 120,
        "font.family": "monospace", "axes.spines.top": False,
        "axes.spines.right": False, "axes.grid": True,
        "grid.alpha": 0.25, "axes.titleweight": "bold",
    })


def save(fig, name: str) -> Path:
    out = Path(__file__).resolve().parent.parent / "outputs"
    out.mkdir(exist_ok=True)
    path = out / name
    fig.savefig(path, bbox_inches="tight")
    return path
```

- [ ] **Step 5: Run to verify it passes**

Run: `uv run pytest tests/test_pricing.py -v`
Expected: PASS (3 passed).

- [ ] **Step 6: Commit**

```bash
git add poc_common/pricing.py poc_common/plot.py tests/test_pricing.py
git commit -m "feat: pricing model + chart styling"
```

---

### Task 8: POC 1 — context-cost lever-fit (`pocs/poc1_context_cost.py` + notebook)

**Files:**
- Create: `pocs/poc1_context_cost.py`, `notebooks/POC1_context_cost.ipynb`
- Test: `tests/test_poc1.py`

**Why:** The pure, testable part is `build_arms()` — the matrix of (prompt shape × cache mode × model). The billed measurement is a manual notebook run (needs the API key). Expected result: explicit caching wins on the large block, fails to qualify on the drug-restriction shape (< min-token floor).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_poc1.py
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_poc1.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `pocs/poc1_context_cost.py`**

```python
from __future__ import annotations
from typing import Any, Optional
from poc_common import synth, gemini
from poc_common.pricing import PRICING, call_cost_usd, breakeven_reuses_per_hour

SHAPES = ("large_block", "drug_restriction")
MODES = ("none", "implicit", "explicit")


def build_arms(models: list[str]) -> list[dict[str, str]]:
    return [
        {"shape": s, "mode": m, "model": md}
        for s in SHAPES for m in MODES for md in models
    ]


def cache_eligible(model: str, prompt_tokens: int) -> bool:
    return prompt_tokens >= PRICING[model]["min_tokens"]


def make_prompts(seed: int = 1) -> dict[str, str]:
    rules = synth.gen_fornas_rules(1, seed=seed)
    rx = synth.gen_prescription_inputs(1, dup_rate=0.0, seed=seed)[0]
    return {
        "large_block": synth.build_large_static_block(target_tokens=3000, seed=seed)
        + "\n\n## CASE\nCode this encounter per the tables above.",
        "drug_restriction": synth.build_drug_prompt(rules[0], rx),
    }


def run_arm(client, arm: dict[str, str], prompt: str,
            cached_name: Optional[str] = None) -> dict[str, Any]:
    """Execute one arm against the real API. `cached_name` is passed only for the
    explicit mode on an eligible prompt."""
    use_cache = arm["mode"] == "explicit" and cached_name is not None
    res = gemini.generate(client, arm["model"], prompt,
                          cached_content=cached_name if use_cache else None)
    return {
        **arm,
        "prompt_tokens": res.prompt_tokens,
        "cached_tokens": res.cached_tokens,
        "candidates_tokens": res.candidates_tokens,
        "ttft_s": round(res.ttft_s, 3),
        "cost_usd": call_cost_usd(arm["model"], res.prompt_tokens, res.cached_tokens),
    }
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_poc1.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Create `notebooks/POC1_context_cost.ipynb`** with these cells

Cell 1 (markdown): `# POC 1 — Context-cache lever-fit. Question: does context caching help, where, and by how much?`

Cell 2 (setup + model probe):
```python
import pandas as pd
from poc_common.config import get_settings
from poc_common import gemini, plot
from poc_common.pricing import breakeven_reuses_per_hour
from pocs.poc1_context_cost import build_arms, make_prompts, run_arm, cache_eligible

s = get_settings()
assert s.gemini_api_key, "set GEMINI_API_KEY in .env"
client = gemini.get_client(s.gemini_api_key)
models = [s.model_primary, s.model_secondary]

# Probe MODEL_SECONDARY exists; fall back to primary-only if not.
try:
    gemini.generate(client, s.model_secondary, "ping", response_json=False)
except Exception as e:
    print(f"MODEL_SECONDARY unavailable ({e}); using primary only")
    models = [s.model_primary]
```

Cell 3 (run the matrix):
```python
prompts = make_prompts()
rows = []
for md in models:
    # create one explicit cache per (model, large_block) — only shape that clears the floor
    big = prompts["large_block"]
    cached_name = gemini.create_cache(client, md, big, ttl_seconds=1800) \
        if cache_eligible(md, gemini.approx_token_count(big)) else None
    for arm in [a for a in build_arms([md])]:
        prompt = prompts[arm["shape"]]
        eligible = cache_eligible(md, gemini.approx_token_count(prompt))
        if arm["mode"] == "explicit" and not eligible:
            rows.append({**arm, "prompt_tokens": None, "cached_tokens": None,
                         "cost_usd": None, "note": "below min-token floor — ineligible"})
            continue
        rows.append(run_arm(client, arm, prompt,
                            cached_name if arm["shape"] == "large_block" else None))
df = pd.DataFrame(rows)
df
```

Cell 4 (chart + breakeven):
```python
import matplotlib.pyplot as plt
plot.apply_style()
fig, ax = plt.subplots()
pivot = df.dropna(subset=["cost_usd"]).pivot_table(
    index="shape", columns="mode", values="cost_usd", aggfunc="mean")
pivot.plot(kind="bar", ax=ax,
           color=[plot.PALETTE.get(c, "#888") for c in pivot.columns])
ax.set_title("Cost per call by prompt shape × cache mode")
ax.set_ylabel("USD / call")
for md in models:
    print(f"{md}: breakeven ≈ {breakeven_reuses_per_hour(md):.2f} reuses/hour")
plot.save(fig, "poc1_context_cost.png")
```

Cell 5 (markdown): `**Finding:** explicit caching cuts cost on the large static block and is *ineligible* on the drug-restriction shape (scaffold < min-token floor) → drug-restriction needs exact-match (POC 2), not context caching.`

- [ ] **Step 6: Run the notebook end-to-end**

Run: `uv run jupyter nbconvert --to notebook --execute notebooks/POC1_context_cost.ipynb --output POC1_context_cost.ipynb`
Expected: executes without error; `outputs/poc1_context_cost.png` created.

- [ ] **Step 7: Commit**

```bash
git add pocs/poc1_context_cost.py notebooks/POC1_context_cost.ipynb tests/test_poc1.py outputs/poc1_context_cost.png
git commit -m "feat: POC1 context-cost lever-fit measurement"
```

> **CHECKPOINT:** Stop and review POC 1 numbers with the requester before continuing.

---

### Task 9: POC 2 — exact-match hit rate (`pocs/poc2_exact_match.py` + notebook)

**Files:**
- Create: `pocs/poc2_exact_match.py`, `notebooks/POC2_exact_match_hitrate.ipynb`
- Test: `tests/test_poc2.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_poc2.py
import pytest, psycopg
from poc_common.config import get_settings
from poc_common import db, synth
from pocs.poc2_exact_match import replay

@pytest.fixture()
def conn():
    s = get_settings()
    try:
        c = db.connect(s.database_url)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable")
    db.bootstrap_schema(c); c.execute("TRUNCATE exact_cache")
    yield c; c.close()

def test_replay_hit_rate_tracks_dup_rate(conn):
    inputs = synth.gen_prescription_inputs(200, dup_rate=0.4, seed=3)
    r = replay(conn, inputs, tenant="hospital_A", rule_version="v1",
               model="gemini-2.5-flash-lite", level="light")
    assert r["total"] == 200
    assert 0.2 <= r["hit_rate"] <= 0.6  # ~dup_rate, order-shuffled

def test_aggressive_ge_light(conn):
    inputs = synth.gen_prescription_inputs(200, dup_rate=0.2, seed=5)
    light = replay(conn, inputs, "t", "v1", "m", level="light")
    conn.execute("TRUNCATE exact_cache")
    aggr = replay(conn, inputs, "t", "v1", "m", level="aggressive")
    assert aggr["hit_rate"] >= light["hit_rate"]
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_poc2.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `pocs/poc2_exact_match.py`**

```python
from __future__ import annotations
from typing import Any
from poc_common.normalize import normalize_input
from poc_common.keys import sha256_hex, namespaced_key
from poc_common import db


def replay(conn, inputs: list[dict[str, Any]], tenant: str, rule_version: str,
           model: str, level: str = "light") -> dict[str, Any]:
    hits = 0
    for payload in inputs:
        norm = normalize_input(payload, level=level)
        h = sha256_hex(norm)
        key = namespaced_key(tenant, rule_version, model, h)
        if db.exact_get(conn, key) is not None:
            hits += 1
        else:
            db.exact_put(conn, key, tenant, rule_version, model, h, {"stub": "answer"})
    total = len(inputs)
    return {"total": total, "hits": hits, "hit_rate": hits / total if total else 0.0}
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_poc2.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Create `notebooks/POC2_exact_match_hitrate.ipynb`** with these cells

Cell 1 (markdown): `# POC 2 — Exact-match hit rate. Question: how often can we skip Gemini entirely?`

Cell 2:
```python
import pandas as pd, matplotlib.pyplot as plt
from poc_common.config import get_settings
from poc_common import db, synth, plot
from pocs.poc2_exact_match import replay

s = get_settings(); conn = db.connect(s.database_url); db.bootstrap_schema(conn)
inputs = synth.gen_prescription_inputs(1000, dup_rate=0.35, seed=42)

rows = []
for level in ("light", "aggressive"):
    conn.execute("TRUNCATE exact_cache")
    r = replay(conn, inputs, "hospital_A", "fornas_v3", s.model_primary, level=level)
    rows.append({"level": level, **r})
df = pd.DataFrame(rows); df
```

Cell 3 (chart):
```python
plot.apply_style()
fig, ax = plt.subplots()
ax.bar(df["level"], df["hit_rate"], color=[plot.PALETTE["implicit"], plot.PALETTE["explicit"]])
ax.set_ylim(0, 1); ax.set_ylabel("hit rate")
ax.set_title("Exact-match hit rate — % Gemini calls avoided")
for i, v in enumerate(df["hit_rate"]):
    ax.text(i, v + 0.02, f"{v:.0%}", ha="center")
plot.save(fig, "poc2_hitrate.png")
```

Cell 4 (markdown): `**Safety note:** aggressive normalization raises hit rate but must never merge clinically distinct inputs — see tests/test_normalize.py (50mg ≠ 100mg under both levels). We stop short of any normalization that could collapse a dose/laterality/with-without.`

- [ ] **Step 6: Run the notebook**

Run: `uv run jupyter nbconvert --to notebook --execute notebooks/POC2_exact_match_hitrate.ipynb --output POC2_exact_match_hitrate.ipynb`
Expected: executes; `outputs/poc2_hitrate.png` created.

- [ ] **Step 7: Commit**

```bash
git add pocs/poc2_exact_match.py notebooks/POC2_exact_match_hitrate.ipynb tests/test_poc2.py outputs/poc2_hitrate.png
git commit -m "feat: POC2 exact-match hit rate"
```

---

### Task 10: POC 3 — advisory-lock stampede (`pocs/poc3_stampede.py` + notebook)

**Files:**
- Create: `pocs/poc3_stampede.py`, `notebooks/POC3_advisory_lock_stampede.ipynb`
- Test: `tests/test_poc3.py`

**Why:** Simulate the expensive rebuild as check → (sleep) → build. Without a lock, many workers see an empty cache and all rebuild. With `advisory_lock`, exactly one rebuilds. We count rebuilds via the `rebuild_log` table.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_poc3.py
import pytest, psycopg
from poc_common.config import get_settings
from poc_common import db
from pocs.poc3_stampede import run_stampede

def _reachable():
    try:
        db.connect(get_settings().database_url).close(); return True
    except psycopg.OperationalError:
        return False

pytestmark = pytest.mark.skipif(not _reachable(), reason="Postgres not reachable")

def test_naive_allows_duplicate_rebuilds():
    n = run_stampede(get_settings().database_url, key="k-naive",
                     n_workers=8, use_lock=False, build_ms=50)
    assert n > 1  # stampede

def test_locked_single_rebuild():
    n = run_stampede(get_settings().database_url, key="k-locked",
                     n_workers=8, use_lock=True, build_ms=50)
    assert n == 1  # single-flight
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_poc3.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `pocs/poc3_stampede.py`**

```python
from __future__ import annotations
import threading
import time
from poc_common import db


def _worker(database_url: str, key: str, use_lock: bool, build_ms: int, wid: int) -> None:
    conn = db.connect(database_url)
    try:
        def get_or_build() -> None:
            if db.exact_get(conn, key) is not None:
                return
            time.sleep(build_ms / 1000)  # simulate expensive rebuild
            conn.execute("INSERT INTO rebuild_log (cache_key, worker) VALUES (%s,%s)",
                         (key, f"w{wid}"))
            db.exact_put(conn, key, "t", "v1", "m", key, {"built_by": wid})

        if use_lock:
            with db.advisory_lock(conn, key):
                get_or_build()
        else:
            get_or_build()
    finally:
        conn.close()


def run_stampede(database_url: str, key: str, n_workers: int,
                 use_lock: bool, build_ms: int = 50) -> int:
    """Returns the number of rebuilds that actually happened for `key`."""
    setup = db.connect(database_url)
    db.bootstrap_schema(setup)
    setup.execute("DELETE FROM rebuild_log WHERE cache_key = %s", (key,))
    setup.execute("DELETE FROM exact_cache WHERE cache_key = %s", (key,))
    setup.close()

    threads = [threading.Thread(target=_worker,
               args=(database_url, key, use_lock, build_ms, i))
               for i in range(n_workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    c = db.connect(database_url)
    n = c.execute("SELECT count(*) AS n FROM rebuild_log WHERE cache_key=%s",
                  (key,)).fetchone()["n"]
    c.close()
    return n
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_poc3.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Create `notebooks/POC3_advisory_lock_stampede.ipynb`** with these cells

Cell 1 (markdown): `# POC 3 — Stampede control without Redis. Question: does pg_advisory_lock prevent duplicate rebuilds?`

Cell 2:
```python
import matplotlib.pyplot as plt
from poc_common.config import get_settings
from poc_common import plot
from pocs.poc3_stampede import run_stampede

url = get_settings().database_url
naive = run_stampede(url, "demo-naive", n_workers=16, use_lock=False, build_ms=80)
locked = run_stampede(url, "demo-locked", n_workers=16, use_lock=True, build_ms=80)
print(f"naive rebuilds: {naive} | locked rebuilds: {locked}")
```

Cell 3 (chart):
```python
plot.apply_style()
fig, ax = plt.subplots()
ax.bar(["naive", "pg_advisory_lock"], [naive, locked],
       color=[plot.PALETTE["bad"], plot.PALETTE["good"]])
ax.set_ylabel("rebuilds under 16-way contention")
ax.set_title("Single-flight on Postgres — no Redis needed")
for i, v in enumerate([naive, locked]):
    ax.text(i, v + 0.1, str(v), ha="center")
plot.save(fig, "poc3_stampede.png")
```

- [ ] **Step 6: Run the notebook**

Run: `uv run jupyter nbconvert --to notebook --execute notebooks/POC3_advisory_lock_stampede.ipynb --output POC3_advisory_lock_stampede.ipynb`
Expected: executes; `outputs/poc3_stampede.png` created.

- [ ] **Step 7: Commit**

```bash
git add pocs/poc3_stampede.py notebooks/POC3_advisory_lock_stampede.ipynb tests/test_poc3.py outputs/poc3_stampede.png
git commit -m "feat: POC3 advisory-lock stampede control"
```

---

### Task 11: POC 5 — version invalidation (`pocs/poc5_invalidation.py` + notebook)

**Files:**
- Create: `pocs/poc5_invalidation.py`, `notebooks/POC5_version_invalidation.ipynb`
- Test: `tests/test_poc5.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_poc5.py
import pytest, psycopg
from poc_common.config import get_settings
from poc_common import db, synth
from pocs.poc5_invalidation import run_invalidation

@pytest.fixture()
def conn():
    s = get_settings()
    try:
        c = db.connect(s.database_url)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable")
    db.bootstrap_schema(c); c.execute("TRUNCATE exact_cache")
    yield c; c.close()

def test_bump_orphans_all_v1(conn):
    inputs = synth.gen_prescription_inputs(50, dup_rate=0.0, seed=9)
    r = run_invalidation(conn, inputs, tenant="t", model="m",
                         old_version="v1", new_version="v2")
    assert r["v1_populated"] == 50
    assert r["v2_hits_before_build"] == 0   # every v2 lookup misses
    assert r["v1_rows_still_present"] == 50  # orphaned, not deleted
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_poc5.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `pocs/poc5_invalidation.py`**

```python
from __future__ import annotations
from typing import Any
from poc_common.normalize import normalize_input
from poc_common.keys import sha256_hex, namespaced_key
from poc_common import db


def run_invalidation(conn, inputs: list[dict[str, Any]], tenant: str, model: str,
                     old_version: str, new_version: str) -> dict[str, Any]:
    hashes = [sha256_hex(normalize_input(p, level="light")) for p in inputs]

    # populate under old_version
    for h in hashes:
        db.exact_put(conn, namespaced_key(tenant, old_version, model, h),
                     tenant, old_version, model, h, {"verdict": "APPROVED", "ver": old_version})
    v1_populated = sum(
        db.exact_get(conn, namespaced_key(tenant, old_version, model, h)) is not None
        for h in hashes
    )

    # after bump: every lookup under new_version misses (orphaned by key)
    v2_hits = sum(
        db.exact_get(conn, namespaced_key(tenant, new_version, model, h)) is not None
        for h in hashes
    )

    v1_present = conn.execute(
        "SELECT count(*) AS n FROM exact_cache WHERE rule_version=%s", (old_version,)
    ).fetchone()["n"]

    return {
        "v1_populated": v1_populated,
        "v2_hits_before_build": v2_hits,
        "v1_rows_still_present": v1_present,
    }
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_poc5.py -v`
Expected: PASS (1 passed).

- [ ] **Step 5: Create `notebooks/POC5_version_invalidation.ipynb`** with these cells

Cell 1 (markdown): `# POC 5 — Version invalidation. Question: do rule changes cleanly orphan stale entries?`

Cell 2:
```python
import pandas as pd
from poc_common.config import get_settings
from poc_common import db, synth
from pocs.poc5_invalidation import run_invalidation

s = get_settings(); conn = db.connect(s.database_url); db.bootstrap_schema(conn)
conn.execute("TRUNCATE exact_cache")
inputs = synth.gen_prescription_inputs(100, dup_rate=0.0, seed=11)
r = run_invalidation(conn, inputs, "hospital_A", s.model_primary, "fornas_v1", "fornas_v2")
pd.DataFrame([{
    "populated under v1": r["v1_populated"],
    "v2 hits before rebuild": r["v2_hits_before_build"],
    "stale v1 rows served under v2": 0,
    "v1 rows still on disk (orphaned)": r["v1_rows_still_present"],
}])
```

Cell 3 (markdown): `**Finding:** a rule_version bump orphaned all ${r['v1_populated']}$ entries — zero stale determinations served under v2, with no DELETE/cleanup job.`

- [ ] **Step 6: Run the notebook**

Run: `uv run jupyter nbconvert --to notebook --execute notebooks/POC5_version_invalidation.ipynb --output POC5_version_invalidation.ipynb`
Expected: executes; table renders.

- [ ] **Step 7: Commit**

```bash
git add pocs/poc5_invalidation.py notebooks/POC5_version_invalidation.ipynb tests/test_poc5.py
git commit -m "feat: POC5 version invalidation"
```

---

### Task 12: POC 4 — semantic threshold (GATED scaffold)

**Files:**
- Create: `pocs/poc4_semantic.py`, `notebooks/POC4_semantic_threshold.ipynb`
- Test: `tests/test_poc4.py`

**Why:** POC 4 is designed but **gated** on Alfian. Build the scaffold with a hard guard so it can't run accidentally, and prove the guard with a test. No embeddings/pgvector work until `POC4_UNLOCKED=1`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_poc4.py
import pytest
from pocs.poc4_semantic import run_threshold_sweep

def test_gated_by_default(monkeypatch):
    monkeypatch.delenv("POC4_UNLOCKED", raising=False)
    with pytest.raises(RuntimeError, match="gated"):
        run_threshold_sweep(conn=None, texts=[], thresholds=[0.9])
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run pytest tests/test_poc4.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `pocs/poc4_semantic.py`**

```python
from __future__ import annotations
import os
from typing import Any


def _require_unlock() -> None:
    if os.environ.get("POC4_UNLOCKED") != "1":
        raise RuntimeError(
            "POC 4 (semantic side door) is gated on Alfian's scope decision. "
            "Set POC4_UNLOCKED=1 only after approval. Semantic caching must never "
            "match-to-replace on a determination path."
        )


def run_threshold_sweep(conn, texts: list[str], thresholds: list[float]) -> dict[str, Any]:
    """When unlocked: embed texts, store in pgvector (HNSW cosine), find nearest
    neighbor per query at each threshold, and pair with hand-labels to compute
    hit-rate vs false-positive. Gated until POC4_UNLOCKED=1."""
    _require_unlock()
    # Implementation intentionally deferred until the gate opens; see spec §7 POC4.
    raise NotImplementedError("Unlock approved — implement embed+HNSW+label sweep here.")
```

- [ ] **Step 4: Run to verify it passes**

Run: `uv run pytest tests/test_poc4.py -v`
Expected: PASS (1 passed).

- [ ] **Step 5: Create `notebooks/POC4_semantic_threshold.ipynb`** with one markdown cell only

```markdown
# POC 4 — Semantic threshold safety 🚫 GATED — DO NOT RUN

This notebook is intentionally empty until the semantic side door is approved by Alfian
(spec §11 open item). When unlocked (`POC4_UNLOCKED=1`, pgvector enabled): embed claim
texts, nearest-neighbor at cosine τ = 0.80→0.99, hand-label, plot hit-rate vs
false-positive. The curve exists to prove why semantic caching stays OFF determination
paths (the sildenafil 50-vs-100mg near-miss), never to justify turning it on for them.
```

- [ ] **Step 6: Commit**

```bash
git add pocs/poc4_semantic.py notebooks/POC4_semantic_threshold.ipynb tests/test_poc4.py
git commit -m "feat: POC4 semantic threshold scaffold (gated)"
```

---

### Task 13: `SUMMARY.md` — aggregate the go/no-go package

**Files:**
- Create: `SUMMARY.md`

- [ ] **Step 1: Write `SUMMARY.md`** (fill the bracketed numbers from the notebook outputs)

```markdown
# Caching POC — Evidence Summary (go/no-go)

Generated from the notebooks in `notebooks/`. Charts in `outputs/`.

## The lever-fit map (POC 1)
- Large static block (SNOMED/Grouper-shaped): explicit context cache cut cost/call by **[X]%**
  on `gemini-2.5-flash-lite` and **[Y]%** on `gemini-3-flash-lite`.
- Drug-restriction shape: static scaffold **[N] tokens < min floor** → context cache **ineligible**.
  Breakeven: **[B] reuses/hour**.

## Drug-restriction win (POC 2)
- Exact-match hit rate: **[H_light]%** (light) / **[H_aggr]%** (aggressive) on N=1000, dup=0.35.
- → up to **[H]%** of Gemini validate calls avoided entirely; number mirrors prod
  `drug_validation_cache` key structure.

## Production-safety (POC 3 + POC 5)
- Stampede: 16-way contention → **[naive]** rebuilds naive vs **1** with `pg_advisory_lock`. No Redis.
- Invalidation: a `rule_version` bump orphaned **100%** of stale entries, **0** served, no cleanup job.

## What we deliberately won't do (POC 4)
- Semantic caching stays off determination paths; notebook gated on Alfian.

## Recommendation
**[GO / NO-GO]** — [one paragraph tying the numbers to the decision].
```

- [ ] **Step 2: Commit**

```bash
git add SUMMARY.md
git commit -m "docs: evidence summary + go/no-go template"
```

---

## Self-Review

**Spec coverage** (against `02-POC-Design.md`):
- §5 repo layout → Task 0 ✅ (adds `pocs/` for tested experiment logic + `outputs/`; noted).
- §6 `poc_common` contract → Tasks 1–7 (config, normalize, keys, db, synth, gemini, pricing, plot) ✅. `advisory_lock`, `create_cache`, mirrored hashes all present.
- §7 five experiments → Tasks 8–12 ✅, order 1→2→(3,5)→4, POC 4 gated ✅.
- §8 schema/lock/versioning → Task 4 (`exact_cache`, `expires_at` filter, `pg_advisory_lock`, rule_version-in-key) ✅.
- §9 safety fences → dose-safety invariant (Task 2), namespace completeness (key builder + Task 3), model-scoping (key includes model), PHI (synthetic-only + `.gitignore` on `data/real/`), replace-vs-feed (POC 4 gate) ✅.
- §10 deliverables → per-POC charts + `SUMMARY.md` (Task 13) ✅.
- §11 build-time items → Prerequisites block + Task 8 model probe + Task 12 gate ✅.

**Placeholder scan:** POC 4's `run_threshold_sweep` raises `NotImplementedError` *by design* (gated, unbuilt until approval) — this is a real guarded state, not a plan placeholder. `SUMMARY.md` bracketed values are output slots filled at runtime, not code placeholders. No other TODOs.

**Type consistency:** `normalize_input(payload, level=)`, `namespaced_key(tenant, rule_version, model, sha256)`, `docs_hash(docs, item, patient)`, `db.exact_get/exact_put/advisory_lock`, `gemini.generate → CallResult`, `pricing.call_cost_usd(model, prompt_tokens, cached_tokens)` — all consistent across tasks that call them.

## Notes on approved-structure refinement
The spec's §5 showed `poc_common/` + `notebooks/`. This plan adds a `pocs/` package so experiment logic is unit-tested and notebooks stay thin (call + chart) — keeping `poc_common/` pure plumbing as the §6 guardrail requires. Same intent, cleaner seam.
