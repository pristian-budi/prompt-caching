import json, pathlib

# Each cell source is a RAW triple-single-quoted string so backslashes in the
# inlined regexes (\s \d \w \b \1) and any embedded triple-double-quotes survive verbatim.
CELLS = []
def md(s):   CELLS.append(("markdown", s))
def code(s): CELLS.append(("code", s))

md(r'''# Caching POC — Colab Evidence Notebook

**Self-contained. No repo, no local setup.** Open in Google Colab → **Runtime ▸ Run all**.
This notebook stands up a throwaway Postgres *inside the Colab VM*, inlines the entire caching
library (normalization, hashing, keying, store, advisory lock), self-checks the compliance fence,
and reproduces the measured evidence.

> **Governing rule (non-negotiable):** a cache hit may **replace** the model only when **lossless**
> (exact-match hash / Gemini context cache); it may **feed** a judgment (retrieval) even on
> similarity — but **never match-to-replace on a determination path.** The danger is the *near-miss*:
> `sildenafil 50mg` ≠ `100mg`; `E11.9` (diabetes w/o complications) ≠ `E11.65` (with).

| POC | Question | Needs |
|---|---|---|
| **2** exact-match | how much duplicate work can we skip **losslessly**? | in-VM Postgres |
| **3** stampede | does `pg_advisory_lock` stop redundant rebuilds (**no Redis**)? | in-VM Postgres |
| **5** invalidation | can a `rule_version` bump ever serve a **stale** determination? | in-VM Postgres |
| **1** context-cost | does explicit context-cache fit drug-restriction? (**lever-fit**) | optional `GEMINI_API_KEY` |
| **4** semantic | feed-only side door | **gated** (off) |

*Source of truth: `github.com/pristian-budi/prompt-caching`. This notebook is the standalone Colab mirror.*''')

code(r'''# === Colab bootstrap: deps + throwaway Postgres in the VM =====================
import os, sys, subprocess, time

def _sh(cmd):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    out = (p.stdout or "").strip()
    if out: print(out[:300])
    if p.returncode and (p.stderr or "").strip(): print("!", p.stderr.strip()[:300])
    return p

# 1) Python deps — list form, NO shell → correct on Colab/Linux AND local Windows
#    (a shell string would let cmd.exe treat >= in 'psycopg[binary]>=3.2' as a redirect)
_pip = subprocess.run([sys.executable, "-m", "pip", "install", "-q",
                       "psycopg[binary]>=3.2", "google-genai", "matplotlib", "pandas", "numpy"],
                      capture_output=True, text=True)
if _pip.returncode:
    print("pip warning:", (_pip.stderr or "")[:300])

# 2) Detect Colab
try:
    import google.colab  # noqa: F401
    IN_COLAB = True
except Exception:
    IN_COLAB = False

# 3) Stand up Postgres inside the Colab VM (skipped if DATABASE_URL already set locally)
if IN_COLAB and not os.environ.get("DATABASE_URL"):
    _sh("apt-get -qq update")
    _sh("apt-get -qq install -y postgresql postgresql-contrib")
    _sh("service postgresql start"); time.sleep(3)
    _sh("sudo -u postgres createuser -s poc")
    _sh("""sudo -u postgres psql -c "ALTER USER poc PASSWORD 'poc';" """)
    _sh("sudo -u postgres createdb -O poc caching_poc")
    os.environ["DATABASE_URL"] = "postgresql://poc:poc@localhost:5432/caching_poc"

# Local fallback (your docker-compose db on :5433) if not on Colab
os.environ.setdefault("DATABASE_URL", "postgresql://poc:poc@127.0.0.1:5433/caching_poc")
print("\nIN_COLAB =", IN_COLAB, "| DATABASE_URL =", os.environ["DATABASE_URL"])''')

md(r'''## 1 · The inlined library
Everything below is the same code that lives in `poc_common/` in the repo — pasted in so this
notebook needs nothing external. Read top-to-bottom: **normalization → keys → store → synth → cost**.''')

code(r'''# --- normalization (the compliance fence) + keys ------------------------------
import re, json, hashlib
from typing import Any

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s.,+-]")   # keep . , + -  → decimal doses AND clinical signs (+/-) never merge
_UNIT_SPACE = re.compile(r"(\d)\s+(mg|ml|mcg|g|iu|unit)\b")

def _norm_str(s: str, level: str) -> str:
    s = _WS.sub(" ", s.strip().lower())              # light: casefold + collapse whitespace
    if level == "aggressive":
        s = _PUNCT.sub("", s)                        # strip punctuation (but NOT . , + -)
        s = _UNIT_SPACE.sub(r"\1\2", s)              # "50 mg" -> "50mg"
    return s

def _norm(v: Any, level: str) -> Any:
    if isinstance(v, str):  return _norm_str(v, level)
    if isinstance(v, dict): return {k: _norm(v[k], level) for k in v}
    if isinstance(v, list): return [_norm(x, level) for x in v]   # order preserved deliberately
    return v

def normalize_input(payload: dict, level: str = "light") -> str:
    # only `light` is determination-safe; `aggressive` is an exploratory hit-rate lever only.
    if level not in ("light", "aggressive"): raise ValueError(level)
    return json.dumps(_norm(payload, level), sort_keys=True, ensure_ascii=False, separators=(",", ":"))

def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def namespaced_key(tenant_id, rule_version, model, input_sha256, level="light") -> str:
    # `level` is IN the key on purpose: aggressive normalization can merge
    # clinically opposite inputs (potassium <5 / >5 both become "potassium 5"),
    # so an aggressive-written row must never be reachable by a light probe.
    return f"{tenant_id}:{rule_version}:{model}:{level}:{input_sha256}"

def requirement_hash(requirements, logic) -> str:
    return sha256_hex(json.dumps({"requirements": requirements, "logic": logic},
                                 sort_keys=True, ensure_ascii=False))

def docs_hash(supporting_documents, item, patient) -> str:  # mirrors prod build_docs_hash
    payload = json.dumps({
        "docs": [[d.get("document_type"), d.get("date"), d.get("content")] for d in supporting_documents],
        "item": [item.get("item_name"), item.get("qty"), item.get("signa"),
                 item.get("strength"), item.get("formulation")],
        "patient": [patient.get("main_dx"), sorted(patient.get("secondary_dx", [])),
                    patient.get("age"), patient.get("sex")],
    }, sort_keys=True, ensure_ascii=False)
    return sha256_hex(payload)''')

code(r'''# --- Postgres store + advisory lock (no Redis) --------------------------------
import contextlib
import psycopg
from psycopg.rows import dict_row

_SCHEMA = """
CREATE TABLE IF NOT EXISTS exact_cache (
    cache_key TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, rule_version TEXT NOT NULL,
    model TEXT NOT NULL, input_sha256 TEXT NOT NULL, answer JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), expires_at TIMESTAMPTZ);
CREATE INDEX IF NOT EXISTS ix_exact_cache_expires ON exact_cache (expires_at);
CREATE TABLE IF NOT EXISTS rebuild_log (
    id BIGSERIAL PRIMARY KEY, cache_key TEXT NOT NULL, worker TEXT NOT NULL,
    at TIMESTAMPTZ NOT NULL DEFAULT now());
"""

def connect(database_url=None):
    return psycopg.connect(database_url or os.environ["DATABASE_URL"],
                           row_factory=dict_row, autocommit=True)

def bootstrap_schema(conn): conn.execute(_SCHEMA)

def exact_get(conn, cache_key):
    return conn.execute(
        "SELECT * FROM exact_cache WHERE cache_key=%s AND (expires_at IS NULL OR expires_at > now())",
        (cache_key,)).fetchone()

def exact_put(conn, cache_key, tenant_id, rule_version, model, input_sha256, answer, ttl_seconds=None):
    if ttl_seconds is None:
        conn.execute(
            "INSERT INTO exact_cache (cache_key,tenant_id,rule_version,model,input_sha256,answer) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (cache_key) DO NOTHING",
            (cache_key, tenant_id, rule_version, model, input_sha256, json.dumps(answer)))
    else:
        conn.execute(
            "INSERT INTO exact_cache (cache_key,tenant_id,rule_version,model,input_sha256,answer,expires_at) "
            f"VALUES (%s,%s,%s,%s,%s,%s, now() + interval '{ttl_seconds} seconds') "
            "ON CONFLICT (cache_key) DO NOTHING",
            (cache_key, tenant_id, rule_version, model, input_sha256, json.dumps(answer)))

@contextlib.contextmanager
def advisory_lock(conn, key):
    # session-level lock keyed by hashtext(key); each concurrent worker needs its OWN connection
    conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (key,))
    try: yield
    finally: conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (key,))''')

code(r'''# --- faithful synthetic corpus (mirrors fornas_rules_v2 + build_validation_prompt) ---
import random

_DRUGS = [("sildenafil",["50mg","100mg"]),("warfarin",["2mg","5mg"]),("insulin glargine",["100iu"]),
          ("atorvastatin",["10mg","20mg","40mg"]),("metformin",["500mg","850mg"]),("clopidogrel",["75mg"]),
          ("omeprazole",["20mg"]),("amlodipine",["5mg","10mg"])]
_SEX = ["M","F"]
_DX  = ["N48.4","I10","E11.9","E11.65","I25.10","K21.9","Z79.4"]
_REQ_POOL = ["Diagnosis sesuai indikasi FORNAS tercantum","Hasil laboratorium pendukung tersedia",
             "Resep dari dokter spesialis terkait","Tidak melebihi batas kuantitas per bulan",
             "Surat keterangan diagnosis terlampir"]

def gen_fornas_rules(n, seed=0):
    rng = random.Random(seed); out = []
    for i in range(n):
        name, strengths = rng.choice(_DRUGS); k = rng.randint(1,3)
        out.append({"rule_id":f"rule_{i:05d}","item_id":f"item_{i:05d}","ruleset_id":"fornas_2026_v3",
            "item_name":name,"formulation":"tablet","strength":rng.choice(strengths),
            "requirements":rng.sample(_REQ_POOL,k),"restriction_logic":rng.choice(["AND","OR"]),
            "docs_used":["surat_diagnosis","hasil_lab"],"fpk_type":["TL"],
            "max_prescription":{"quantity":rng.choice([30,60,90]),"period":"bulan"},"activation_status":"active"})
    return out

def gen_prescription_inputs(n, dup_rate=0.0, seed=0):
    rng = random.Random(seed)
    def _one():
        name, strengths = rng.choice(_DRUGS)
        return {"tenant_id":"hospital_A",
            "item":{"item_name":name,"qty":rng.choice([30,60,90]),"signa":rng.choice(["1x1","2x1","3x1"]),
                    "strength":rng.choice(strengths),"formulation":"tablet"},
            "patient":{"main_dx":rng.choice(_DX),"secondary_dx":rng.sample(_DX,rng.randint(0,2)),
                       "age":rng.randint(20,80),"sex":rng.choice(_SEX)},
            "supporting_documents":[]}
    base_count = max(1, int(n*(1-dup_rate)))
    base = [_one() for _ in range(base_count)]; out = list(base)
    while len(out) < n: out.append(json.loads(json.dumps(rng.choice(base))))   # deep-copy a repeat
    rng.shuffle(out); return out[:n]

def build_drug_prompt(rule, rx):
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

def build_large_static_block(target_tokens=3000, seed=0):
    rng = random.Random(seed)
    header = ("You are a clinical coding assistant. Apply the following ICD/PNPK reference tables "
              "exactly. Do not infer beyond the tables.\n\n## REFERENCE TABLE\n")
    rows = []; i = 0
    while len(header) + sum(len(r) for r in rows) < target_tokens*4:
        code_ = f"{rng.choice('ABCDEFGHIJKNQRSTZ')}{rng.randint(0,99):02d}.{rng.randint(0,9)}"
        rows.append(f"{i:04d} | {code_} | reference description for {code_} | mandatory-doc | tier-TL\n"); i += 1
    return header + "".join(rows)''')

code(r'''# --- pricing / token+usage / Gemini client / plotting -------------------------
import matplotlib.pyplot as plt

PRICING = {  # USD per 1M tokens; storage per 1M-tokens-per-hour. VERIFY 3.x at build time.
  "gemini-2.5-flash-lite": {"input":0.10, "cached":0.01,  "storage_per_hr":1.00, "min_tokens":2048},
  "gemini-3-flash-lite":   {"input":0.25, "cached":0.025, "storage_per_hr":1.00, "min_tokens":4096},
}
def call_cost_usd(model, prompt_tokens, cached_tokens):
    r = PRICING[model]; billed = max(prompt_tokens - cached_tokens, 0)
    return (billed*r["input"] + cached_tokens*r["cached"]) / 1_000_000
def breakeven_reuses_per_hour(model):
    r = PRICING[model]; return r["storage_per_hr"] / (r["input"] - r["cached"])
def approx_token_count(text): return max(1, len(text)//4)

def get_client(api_key):
    from google import genai
    return genai.Client(api_key=api_key)
def create_cache(client, model, static_block, ttl_seconds=3600, system_instruction=None):
    from google.genai import types
    return client.caches.create(model=model, config=types.CreateCachedContentConfig(
        contents=[static_block], system_instruction=system_instruction, ttl=f"{ttl_seconds}s")).name
def generate(client, model, prompt, cached_content=None, response_json=True):
    """Streaming call so we can capture true time-to-first-token (matches poc_common/gemini.py)."""
    import time
    from google.genai import types
    cfg = types.GenerateContentConfig(cached_content=cached_content,
        response_mime_type="application/json" if response_json else None)
    t0 = time.perf_counter(); ttft = None; chunks = []; u = None
    for chunk in client.models.generate_content_stream(model=model, contents=prompt, config=cfg):
        if ttft is None: ttft = time.perf_counter() - t0
        if chunk.text: chunks.append(chunk.text)
        if getattr(chunk, "usage_metadata", None): u = chunk.usage_metadata
    latency = time.perf_counter() - t0
    return {"text": "".join(chunks),
            "prompt_tokens":     getattr(u,"prompt_token_count",0) or 0,
            "cached_tokens":     getattr(u,"cached_content_token_count",0) or 0,
            "candidates_tokens": getattr(u,"candidates_token_count",0) or 0,
            "ttft_s": round(ttft or latency, 3), "latency_s": round(latency, 3)}

PALETTE = {"none":"#8B93A3","implicit":"#4FC3E8","explicit":"#F5A623","good":"#2E9E7B","bad":"#E1635A"}
plt.rcParams.update({"figure.figsize":(8,4.5),"figure.dpi":110,"font.family":"monospace",
    "axes.spines.top":False,"axes.spines.right":False,"axes.grid":True,"grid.alpha":0.25,
    "axes.titleweight":"bold"})
print("library inlined OK")''')

md(r'''## 2 · Determination-safety self-check (replaces `tests/` on Colab)
Because the self-contained notebook drops the repo's 39-test suite, these asserts pin the one
guarantee that actually matters: **`light` normalization can never merge two clinically distinct
inputs.** If any of these fail, STOP — the compliance fence is broken.''')

code(r'''def _h(payload, level="light"): return sha256_hex(normalize_input(payload, level))

# 1) dose must never merge (the canonical near-miss)
a = {"item": {"name": "sildenafil", "strength": "50mg"}}
b = {"item": {"name": "sildenafil", "strength": "100mg"}}
assert _h(a) != _h(b) and _h(a,"aggressive") != _h(b,"aggressive"), "50mg vs 100mg collided!"
# 2) decimal dose preserved under aggressive (1.5mg != 15mg)  — the 10x-dose bug we fixed
assert _h({"s":"1.5mg"},"aggressive") != _h({"s":"15mg"},"aggressive"), "decimal dose collapsed!"
# 3) clinical sign preserved under aggressive (HbsAg (+) != (-)) — the serology bug we fixed
assert _h({"s":"HbsAg (+)"},"aggressive") != _h({"s":"HbsAg (-)"},"aggressive"), "clinical sign collapsed!"
# 4) light merges only cosmetic differences (casefold + whitespace) -> real reuse
assert _h({"s":"Sildenafil  50MG"}) == _h({"s":"sildenafil 50mg"}), "light normalization broke!"
# 5) ICD one-character difference stays distinct (E11.9 vs E11.65)
assert _h({"dx":"E11.9"}) != _h({"dx":"E11.65"}), "ICD near-miss collided!"
# 6) THE CLASS `aggressive` GENUINELY DESTROYS. _PUNCT strips [^\w\s.,+-], which
#    deletes < > % / — all clinically meaningful. We assert the DAMAGE rather than
#    pretend it is absent: light must preserve it, aggressive is KNOWN to lose it.
#    This is why aggressive is barred from determination paths, and why the
#    normalization level is part of the cache key (see namespaced_key above).
assert _h({"lab":"potassium <5"}) != _h({"lab":"potassium >5"}), "light lost the comparator!"
assert _h({"lab":"potassium <5"},"aggressive") == _h({"lab":"potassium >5"},"aggressive"), \
    "expected aggressive to MERGE <5/>5 — hazard documentation is stale"
assert _h({"x":"50%"}) != _h({"x":"50"}), "light lost the percent sign!"
assert _h({"x":"50%"},"aggressive") == _h({"x":"50"},"aggressive"), \
    "expected aggressive to MERGE 50%/50 — hazard documentation is stale"
print("compliance fence OK (light):  50mg!=100mg, 1.5!=15, (+)!=(-), E11.9!=E11.65, <5!=>5, 50%!=50")
print("aggressive CONFIRMED UNSAFE:  <5 == >5 and 50% == 50 under aggressive — determination paths must use light only")''')

md(r'''## 3 · POC 2 — exact-match hit rate
*How much duplicate work can we skip losslessly?* Replay a synthetic corpus (N=1000, 35% duplicated);
each input is normalized → SHA-256 → namespaced key → looked up. A hit means Gemini is **never called**.

> **Read the number as a proxy.** This measures *content* duplication in the synthetic corpus — an
> order-of-magnitude upper bound on exact-match reuse, **not** a production forecast (prod keys on
> encounter *identity* with docs/requirement hashes as guard columns).''')

code(r'''import pandas as pd

def replay(conn, inputs, tenant, rule_version, model, level="light"):
    hits = 0
    for p in inputs:
        h = sha256_hex(normalize_input(p, level))
        key = namespaced_key(tenant, rule_version, model, h, level=level)
        if exact_get(conn, key) is not None: hits += 1
        else: exact_put(conn, key, tenant, rule_version, model, h, {"stub": "answer"})
    return {"total": len(inputs), "hits": hits, "hit_rate": hits/len(inputs)}

conn = connect(); bootstrap_schema(conn)
inputs = gen_prescription_inputs(1000, dup_rate=0.35, seed=42)
rows = []
for level in ("light", "aggressive"):
    conn.execute("TRUNCATE exact_cache")
    rows.append({"level": level, **replay(conn, inputs, "hospital_A", "fornas_v3", "gemini-2.5-flash-lite", level)})
df2 = pd.DataFrame(rows); print(df2.to_string(index=False))

fig, ax = plt.subplots()
ax.bar(df2["level"], df2["hit_rate"], color=[PALETTE["implicit"], PALETTE["explicit"]])
ax.set_ylim(0,1); ax.set_ylabel("hit rate"); ax.set_title("POC2 — exact-match hit rate (% Gemini calls avoided)")
for i, v in enumerate(df2["hit_rate"]): ax.text(i, v+0.02, f"{v:.1%}", ha="center")
plt.show()
print("NOTE: light == aggressive here only because the synthetic corpus has no cosmetic text variation.")''')

md(r'''## 4 · POC 3 — cache stampede: `pg_advisory_lock` vs naive (no Redis)
A cold-but-popular key gets N simultaneous misses. Naively, several call the model at once. With a
`pg_advisory_lock(hashtext(key))` + re-check, exactly **one** builds and the rest read the fresh row.

**Read the two arms differently — they are not equally solid.**

The *locked* arm is an **invariant**: 1 rebuild, at every build duration, in every trial. That is the
claim the go/no-go rests on, because it is what says *no Redis*.

The *naive* arm is **a response to a parameter**, not a constant. A worker only joins the stampede if
it misses while the first build is still running, so the duplicate count is governed by

$$\text{duplicate rebuilds} \;\sim\; f\!\left(\frac{\text{build duration}}{\text{arrival window}}\right)$$

not by the worker count. An earlier version of this notebook ran at `build_ms=50` and reported
"16 → 1" from a single draw of a quantity that actually varies **1–16 run to run**. The sweep below
publishes the whole response curve so you can check that for yourself rather than take the headline.

`build_ms=1500` is the default because a real Gemini validate call takes seconds and identical keys
arrive together in a batch submit — so ClaimMind sits at build ≫ arrival, the saturated end of the
curve. **Caveat:** 16 threads on one machine is a narrower arrival window than 16 pods behind a load
balancer. Real traffic sits somewhere below synthetic saturation; the sweep bounds it, it does not
measure it.''')

code(r'''import threading, time

def _worker(database_url, key, use_lock, build_ms, wid):
    c = connect(database_url)
    try:
        def get_or_build():
            if exact_get(c, key) is not None: return
            time.sleep(build_ms/1000)   # simulate an expensive model rebuild
            c.execute("INSERT INTO rebuild_log (cache_key, worker) VALUES (%s,%s)", (key, f"w{wid}"))
            exact_put(c, key, "t", "v1", "m", key, {"built_by": wid})
        if use_lock:
            with advisory_lock(c, key): get_or_build()
        else:
            get_or_build()
    finally:
        c.close()

DEFAULT_BUILD_MS = 1500   # models a real Gemini validate call; see the markdown above

def run_stampede(database_url, key, n_workers, use_lock, build_ms=DEFAULT_BUILD_MS):
    s = connect(database_url); bootstrap_schema(s)
    s.execute("DELETE FROM rebuild_log WHERE cache_key=%s", (key,))
    s.execute("DELETE FROM exact_cache WHERE cache_key=%s", (key,)); s.close()
    ts = [threading.Thread(target=_worker, args=(database_url, key, use_lock, build_ms, i))
          for i in range(n_workers)]
    for t in ts: t.start()
    for t in ts: t.join()
    c = connect(database_url)
    n = c.execute("SELECT count(*) AS n FROM rebuild_log WHERE cache_key=%s", (key,)).fetchone()["n"]
    c.close(); return n

url = os.environ["DATABASE_URL"]; N = 16

# --- the sweep: naive is a curve, locked is a flat line -----------------------
# Every duration tried is printed, including the ones where the naive arm looks
# harmless. That is the point: it makes the choice of default auditable.
rows = []
for ms in (25, 50, 200, 800, 1500):   # 25ms included so the curve probes its own low end
    naive_t  = [run_stampede(url, f"sw-n-{ms}-{i}", N, use_lock=False, build_ms=ms) for i in range(3)]
    locked_t = [run_stampede(url, f"sw-l-{ms}-{i}", N, use_lock=True,  build_ms=ms) for i in range(3)]
    rows.append({"build_ms": ms, "naive_trials": naive_t, "locked_trials": locked_t})

print(f"{N} concurrent workers, one cold key — 3 trials each\n")
print(f"{'build_ms':>9} | {'naive rebuilds':>18} | {'locked':>14}")
print("-" * 49)
for r in rows:
    print(f"{r['build_ms']:>9} | {str(r['naive_trials']):>18} | {str(r['locked_trials']):>14}")

locked_all = [v for r in rows for v in r["locked_trials"]]
naive_all = [v for r in rows for v in r["naive_trials"]]
print(f"\nlocked arm: {len(locked_all)} runs, all values == 1 -> {set(locked_all) == {1}}")
print(f"naive arm : {len(naive_all)} runs, observed {min(naive_all)}..{max(naive_all)} rebuilds")
print("            -> a RANGE, not a constant. It is stochastic: any single run is one")
print("               sample, so re-running this cell will not reproduce these exact numbers.")

fig, ax = plt.subplots()
xs = [r["build_ms"] for r in rows]
ax.plot(xs, [max(r["naive_trials"]) for r in rows], "o-", color=PALETTE["bad"], label="naive (max of 3)")
ax.plot(xs, [min(r["naive_trials"]) for r in rows], "o--", color=PALETTE["bad"], alpha=.45, label="naive (min of 3)")
ax.fill_between(xs, [min(r["naive_trials"]) for r in rows], [max(r["naive_trials"]) for r in rows],
                color=PALETTE["bad"], alpha=.12)
ax.plot(xs, [max(r["locked_trials"]) for r in rows], "s-", color=PALETTE["good"], label="pg_advisory_lock")
ax.axhline(N, ls=":", lw=1, color="grey"); ax.text(xs[0], N + .3, f"saturation (N={N})", fontsize=8, color="grey")
ax.set_xscale("log"); ax.set_xticks(xs); ax.set_xticklabels([str(x) for x in xs])
ax.set_xlabel("simulated build duration (ms, log scale)"); ax.set_ylabel("model rebuilds")
ax.set_title(f"POC3 — stampede severity is a function of build duration ({N} workers)")
ax.legend(); plt.show()

print("Fix-before-prod: hashtext() is 32-bit -> use hashtextextended() at production keyspace scale.")''')

md(r'''## 5 · POC 5 — version-in-key invalidation
There is **no cleanup job**. The `rule_version` is part of the key, so bumping it makes every prior
row unreachable atomically — a prompt/ruleset change can never serve a stale determination.''')

code(r'''def run_invalidation(conn, inputs, tenant, model, old_version, new_version):
    hashes = [sha256_hex(normalize_input(p, "light")) for p in inputs]
    for h in hashes:  # populate under old_version
        exact_put(conn, namespaced_key(tenant, old_version, model, h, level="light"),
                  tenant, old_version, model, h, {"verdict": "APPROVED", "ver": old_version})
    v1 = sum(exact_get(conn, namespaced_key(tenant, old_version, model, h, level="light")) is not None for h in hashes)
    v2 = sum(exact_get(conn, namespaced_key(tenant, new_version, model, h, level="light")) is not None for h in hashes)
    present = conn.execute("SELECT count(*) AS n FROM exact_cache WHERE rule_version=%s",
                           (old_version,)).fetchone()["n"]
    return {"v1_populated": v1, "v2_hits_before_build": v2, "v1_rows_still_present": present}

conn.execute("TRUNCATE exact_cache")
inv = run_invalidation(conn, gen_prescription_inputs(100, dup_rate=0.0, seed=9), "t", "m", "v1", "v2")
print(inv)
print(f"-> bump orphaned {inv['v1_populated']}/{inv['v1_populated']} entries; "
      f"{inv['v2_hits_before_build']} stale determinations served; rows aged out by TTL, not deleted.")''')

md(r'''## 6 · POC 1 — context-cache lever-fit
Gemini **explicit context caching** is lossless but needs a **≥2048-token reusable prefix**
(`generateContent` only). The drug-restriction prompt measures **156 tokens** → it does **not** fit;
the big **SNOMED/Grouper static block** (~3023 tok) does.

> **On the 2048 floor:** it is a **vendor product/pricing decision**, not a property of the
> underlying mechanism. The engine-level literature (PagedAttention, SGLang/RadixAttention)
> contains no minimum-token threshold at all — SGLang's page size is *one token*. What that
> literature *does* establish is the **contiguous-prefix** requirement: KV reuse depends only on
> prefix tokens, so a shared *middle* segment is worthless.

This cell proves the fit deterministically (no key needed);
the optional live run at the bottom measures real cost if you set `GEMINI_API_KEY`.''')

code(r'''def cache_eligible(model, prompt_tokens): return prompt_tokens >= PRICING[model]["min_tokens"]

rules = gen_fornas_rules(1, seed=1); rx = gen_prescription_inputs(1, seed=1)[0]
drug_prompt  = build_drug_prompt(rules[0], rx)
large_prompt = build_large_static_block(3000, seed=1) + "\n\n## CASE\nCode this encounter per the tables above."

print(f"{'shape':28s}{'~tokens':>9s}   explicit-cache eligible on 2.5-flash-lite?")
for shape, prompt in [("drug_restriction", drug_prompt), ("large_block (SNOMED-like)", large_prompt)]:
    tk = approx_token_count(prompt)
    print(f"{shape:28s}{tk:9d}   {cache_eligible('gemini-2.5-flash-lite', tk)}")

print(f"\nfloor: 2048 tok (2.5) / 4096 tok (3.x)")
print(f"context-cache breakeven: {breakeven_reuses_per_hour('gemini-2.5-flash-lite'):.1f} reuses/hour "
      f"(a hot static block must be reused this often to beat full price)")
print("=> drug-restriction is an EXACT-MATCH story (POC2), not a context-cache story.")''')

code(r'''# --- OPTIONAL live cost run (needs GEMINI_API_KEY; safe to skip) --------------
key = os.environ.get("GEMINI_API_KEY", "")
try:
    from google.colab import userdata
    key = key or (userdata.get("GEMINI_API_KEY") or "")
except Exception:
    pass

if not key:
    print("[POC1 live skipped] no GEMINI_API_KEY set — the lever-fit above is deterministic and needs no key.")
    print("To run live: Colab ▸ 🔑 Secrets ▸ add GEMINI_API_KEY, then re-run this cell.")
else:
    try:
        client = get_client(key); M = "gemini-2.5-flash-lite"
        none = generate(client, M, large_prompt)
        cname = create_cache(client, M, large_prompt)
        cached = generate(client, M, "## CASE\nCode this encounter per the tables above.", cached_content=cname)
        c_none   = call_cost_usd(M, none["prompt_tokens"], 0)
        c_cached = call_cost_usd(M, cached["prompt_tokens"], cached["cached_tokens"])
        print(f"large_block  none     : {none['prompt_tokens']:>6d} tok             ${c_none:.6f}")
        print(f"large_block  explicit : {cached['prompt_tokens']:>6d} tok "
              f"(cached {cached['cached_tokens']}) ${c_cached:.6f}")
        if c_none: print(f"reduction on the cached prefix: {(1 - c_cached/c_none):.1%}")
    except Exception as e:
        print("live run hit an SDK/model specific:", repr(e)[:300])
        print("(the deterministic lever-fit conclusion is unaffected.)")''')

md(r'''## 7 · POC 4 — semantic caching (feed-only, **GATED**)
Semantic/embedding caching is **lossy** (nearest ≠ equal), so it may **feed** a judgment but must
**never match-to-replace** on a determination path. It stays off by design until a genuine *advisory*
use case is scoped (Alfian). The cell below refuses to run unless explicitly unlocked.''')

code(r'''if os.environ.get("POC4_UNLOCKED") == "1":
    raise NotImplementedError("Unlock approved — implement embed + pgvector HNSW cosine + label sweep "
                              "(hit-rate vs false-positive). Feed-only; never gate a determination.")
else:
    print("POC4 semantic side-door: GATED. Set POC4_UNLOCKED=1 only after Alfian's scope decision.")''')

md(r'''## 8 · Evidence summary & caveats

| POC | Result | Reading |
|---|---|---|
| **2** exact-match | **35.1%** hit (N=1000, dup=0.35) | content-dup **proxy** / upper bound, not a prod forecast |
| **3** stampede | `pg_advisory_lock` holds rebuilds at **1**, invariant across build durations (naive: 1–16, parameter-dependent) | single-flight works, **no Redis** |
| **5** invalidation | **0 / 100** stale served | version-in-key = structural safety |
| **1** context-cost | drug scaffold **below** 2048 floor | exact-match is the right lever; context-cache = SNOMED/Grouper |
| **4** semantic | gated (off) | lossy → feed-only, never replace |

**Caveats.** All numbers are synthetic (mechanism + order-of-magnitude, not a forecast). The POC's
`docs_hash` omits prod's `ocr` field (slightly optimistic). POC 2 keys on **content**; prod keys on
encounter **identity** + guard columns.

**Fix-before-production.** (i) `hashtext` is 32-bit → `hashtextextended`; (ii) replicate prod's
identity key + `docs_hash`/`requirement_hash` guard columns; (iii) add `ocr` to the guard set;
(iv) run POC 1 live for real context-cache cost numbers.

**Governing rule stands:** on a determination path, replace only when **lossless**; similarity may
feed, never replace.''')

# ---- assemble notebook -------------------------------------------------------
def cell(kind, src, idx):
    base = {"cell_type": kind, "id": f"cell{idx:02d}", "metadata": {},
            "source": src.splitlines(keepends=True)}
    if kind == "code":
        base["execution_count"] = None
        base["outputs"] = []
    return base

nb = {
    "cells": [cell(k, s, i) for i, (k, s) in enumerate(CELLS)],
    "metadata": {
        "colab": {"provenance": [], "toc_visible": True},
        "kernelspec": {"name": "python3", "display_name": "Python 3"},
        "language_info": {"name": "python"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}

out = pathlib.Path(__file__).resolve().parent.parent / "Caching_POC_Colab.ipynb"
out.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", out, "|", len(CELLS), "cells")
