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

code(r'''# --- synthetic corpus (fornas_rules_v2-shaped) + prompt builder ---------------
import random

_DRUGS = [("sildenafil",["50mg","100mg"]),("warfarin",["2mg","5mg"]),("insulin glargine",["100iu"]),
          ("atorvastatin",["10mg","20mg","40mg"]),("metformin",["500mg","850mg"]),("clopidogrel",["75mg"]),
          ("omeprazole",["20mg"]),("amlodipine",["5mg","10mg"])]
_SEX = ["M","F"]
_DX  = ["N48.4","I10","E11.9","E11.65","I25.10","K21.9","Z79.4"]
_REQ_POOL = ["Diagnosis sesuai indikasi FORNAS tercantum","Hasil laboratorium pendukung tersedia",
             "Resep dari dokter spesialis terkait","Tidak melebihi batas kuantitas per bulan",
             "Surat keterangan diagnosis terlampir"]
_DOCTORS = [("dr. Andi Wijaya","Sp.PD"),("dr. Siti Rahmawati","Sp.PD"),("dr. Budi Santoso","Sp.JP"),("dr. Maya Kusuma","Sp.PD")]
_DOC_TYPES = ["surat_diagnosis","hasil_lab","resep_sebelumnya"]
_OCR_SENTENCES = ["Hasil pemeriksaan laboratorium menunjukkan kadar gula darah puasa 180 mg/dL.",
    "HbA1c tercatat 8.2%, di atas target terapi yang direkomendasikan PERKENI.",
    "Pasien didiagnosis dengan komplikasi vaskular terkait penyakit kronis.",
    "Riwayat pengobatan menunjukkan kepatuhan terapi yang konsisten.",
    "Dokter spesialis merekomendasikan lanjutan terapi sesuai indikasi FORNAS."]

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
    """Direct dup_rate injection -- a MECHANISM generator (does replay() find
    duplicates it's told exist?), not a distributional one. See
    gen_prescription_inputs_refill_model for the de-circularized version POC 2
    actually reports its headline from."""
    rng = random.Random(seed)
    def _one():
        name, strengths = rng.choice(_DRUGS); doctor, specialty = rng.choice(_DOCTORS)
        return {"tenant_id":"hospital_A",
            "item":{"item_name":name,"qty":rng.choice([30,60,90]),"signa":rng.choice(["1x1","2x1","3x1"]),
                    "strength":rng.choice(strengths),"formulation":"tablet"},
            "patient":{"main_dx":rng.choice(_DX),"secondary_dx":rng.sample(_DX,rng.randint(0,2)),
                       "age":rng.randint(20,80),"sex":rng.choice(_SEX),"doctor":doctor,"doctor_specialty":specialty},
            "supporting_documents":[]}
    base_count = max(1, int(n*(1-dup_rate)))
    base = [_one() for _ in range(base_count)]; out = list(base)
    while len(out) < n: out.append(json.loads(json.dumps(rng.choice(base))))   # deep-copy a repeat
    rng.shuffle(out); return out[:n]

def gen_prescription_inputs_refill_model(n_pairs, window_days=180, chronic_share=0.3, refill_cycle_days=30, seed=0):
    """A claim corpus from a STATED refill-behavior model, not an injected
    duplication rate. `chronic_share` of (patient, drug) pairs refill the SAME
    payload every `refill_cycle_days` within `window_days`; the rest are
    one-off. Hit rate is EMERGENT -- nobody tells this function what it will
    be. Every parameter is a labelled ASSUMPTION (no real ClaimMind data;
    see the walkthrough doc, Workstream 2b) -- sweep it, never quote one row."""
    rng = random.Random(seed)
    def _one():
        name, strengths = rng.choice(_DRUGS); doctor, specialty = rng.choice(_DOCTORS)
        return {"tenant_id":"hospital_A",
            "item":{"item_name":name,"qty":rng.choice([30,60,90]),"signa":rng.choice(["1x1","2x1","3x1"]),
                    "strength":rng.choice(strengths),"formulation":"tablet"},
            "patient":{"main_dx":rng.choice(_DX),"secondary_dx":rng.sample(_DX,rng.randint(0,2)),
                       "age":rng.randint(20,80),"sex":rng.choice(_SEX),"doctor":doctor,"doctor_specialty":specialty},
            "supporting_documents":[]}
    claims = []
    for _ in range(n_pairs):
        payload = _one()
        if rng.random() < chronic_share:
            n_refills = max(1, window_days // refill_cycle_days)
            start = rng.randint(0, max(refill_cycle_days-1, 0))
            for k in range(n_refills):
                day = start + k*refill_cycle_days
                if day >= window_days: break
                claims.append((day, json.loads(json.dumps(payload))))   # SAME payload each refill
        else:
            claims.append((rng.randint(0, max(window_days-1, 0)), payload))
    claims.sort(key=lambda c: c[0])
    return [p for _, p in claims]

def gen_context_shape(n_historical_sessions=0, n_supporting_docs=0, ocr_paragraphs=0, seed=0):
    """Extra context blocks for the POC 1 shape grid. Counts are a controlled
    sweep axis, not a modelled distribution -- no real claim-shape data exists
    (out of scope, see the walkthrough doc, Workstream 2a)."""
    rng = random.Random(seed)
    hist = []
    for i in range(n_historical_sessions):
        name, strengths = rng.choice(_DRUGS)
        hist.append({"date": f"2026-{max(1,6-i):02d}-15", "doctor": rng.choice(_DOCTORS)[0],
                     "prescriptions": [{"item_name": name, "qty": rng.choice([30,60,90])}]})
    docs = []
    for i in range(n_supporting_docs):
        docs.append({"document_type": _DOC_TYPES[i % len(_DOC_TYPES)], "date": "2026-07-18", "source": "upload",
                    "content": " ".join(rng.choice(_OCR_SENTENCES) for _ in range(3))})
    ocr = {}
    if ocr_paragraphs > 0:
        ocr["surat_diagnosis.pdf"] = " ".join(rng.choice(_OCR_SENTENCES) for _ in range(ocr_paragraphs*5))
    return {"current_prescriptions": [], "historical_prescriptions": hist,
            "supporting_documents": docs, "ocr_texts": ocr}

def build_drug_prompt(rule, rx, current_prescriptions=(), historical_prescriptions=(),
                      supporting_documents=(), ocr_texts=None):
    """Vendored copy of cm-claim-validator-service's build_validation_prompt
    SECTION STRUCTURE (read verbatim 2026-07-20) -- not a live import, so this
    notebook stays standalone. RETRACTION: an earlier version had none of the
    five sections below and measured ~156 tokens against a real minimum of
    ~370 -- see the walkthrough doc, Workstream 1. All sections print even
    when empty (matching production's literal "(tidak ada)"), which is why
    even the emptiest call here is ~2x the old figure."""
    ocr_texts = ocr_texts or {}
    reqs = "\n".join(f"{i}. {r}" for i, r in enumerate(rule["requirements"], 1))
    item, patient = rx["item"], rx["patient"]
    all_rx = "\n".join(f"- {p['item_name']} qty={p['qty']} [{p.get('signa') or ''}]" for p in current_prescriptions)
    hist_text = ""
    for s in historical_prescriptions:
        lines = "\n".join(f"  - {p['item_name']} qty={p['qty']}" for p in s["prescriptions"])
        hist_text += f"\nTanggal {s['date']} (Dokter: {s.get('doctor') or '-'}):\n{lines}"
    docs_text = ""
    for d in supporting_documents:
        src = f", sumber: {d['source']}" if d.get("source") else ""
        docs_text += f"\n[{d['document_type']} — {d.get('date') or '-'}{src}]\n{d['content']}\n"
    ocr_text = ""
    for fn, txt in ocr_texts.items(): ocr_text += f"\n[OCR: {fn}]\n{txt}\n"
    docs_expected = ", ".join(rule.get("docs_used", [])) or "(tidak ditentukan)"
    diag_secondary = ", ".join(patient.get("secondary_dx", []))
    return f"""Kamu adalah validator kepatuhan resep obat terhadap Formularium Nasional (FORNAS) Indonesia.

## Obat yang Divalidasi
Nama obat    : {item['item_name']}
Jumlah (qty) : {item['qty']}
Signa        : {item.get('signa') or '-'}

## Syarat Restriksi FORNAS (dinilai SATU PER SATU)
{reqs}

Dokumen yang diharapkan sebagai bukti: {docs_expected}

## Profil Pasien
Usia              : {patient.get('age') or '-'} tahun
Jenis kelamin     : {patient.get('sex') or '-'}
Dokter            : {patient.get('doctor') or '-'} ({patient.get('doctor_specialty') or '-'})
Diagnosis utama   : {patient.get('main_dx') or '-'}
Diagnosis sekunder: {diag_secondary or '-'}

## Obat Lain dalam Resep (konteks)
{all_rx or '(tidak ada)'}

## Riwayat Resep Sebelumnya
{hist_text or '(tidak ada)'}

## Dokumen Pendukung
{docs_text or '(tidak ada)'}

## Dokumen Pendukung (OCR PDF)
{ocr_text or '(tidak ada)'}

## Instruksi
Nilai SETIAP syarat restriksi di atas secara INDEPENDEN berdasarkan data pasien dan dokumen yang tersedia.
JANGAN menggabungkan syarat, JANGAN memutuskan status akhir obat — hanya nilai per syarat.

Return JSON:
{{
  "requirement_results": [
    {{"requirement_index": 1, "satisfied": true, "reasoning": "penjelasan singkat dalam Bahasa Indonesia"}},
    ...satu entri untuk SETIAP syarat bernomor di atas...
  ],
  "docs_used": ["jenis dokumen yang dipakai sebagai bukti"]
}}

Panduan per syarat:
- satisfied=true : syarat terpenuhi berdasarkan bukti yang tersedia
- satisfied=false: syarat tidak terpenuhi ATAU tidak ada bukti yang membuktikannya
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
print("aggressive CONFIRMED UNSAFE:  <5 == >5 and 50% == 50 under aggressive — determination paths must use light only")
print("(these 6 are hand-picked known hazards; the repo's tests/test_fence_fuzz.py runs 300 randomly")
print(" generated comparator/percent/ratio/sign mutations and measures aggressive collapsing 47% of them)")''')

md(r'''## 3 · POC 2 — exact-match hit rate
*How much duplicate work can we skip losslessly?* Each input is normalized → SHA-256 → namespaced key
→ looked up. A hit means Gemini is **never called**.

> **Retraction — the old "35.1%" number was close to tautological.** It came from a corpus built by
> injecting `dup_rate=0.35` and then measuring `0.351` back out — that's the lookup mechanism proving
> it isn't broken, not evidence about real duplication. The mechanism check still exists
> (`gen_prescription_inputs`, used by the repo's tests) but is no longer the headline.
>
> **This cell instead simulates refill behavior** — a stated fraction of (patient, drug) pairs are
> "chronic" and resubmit the identical claim every N days; the rest are one-off. The resulting hit
> rate is **measured**, not injected: nobody tells the code what it will be. Every parameter below is
> a labelled **assumption** (no real ClaimMind traffic — out of scope, see the walkthrough doc,
> Workstream 2b) — read this as a sensitivity range, not a forecast.''')

code(r'''import pandas as pd

def replay(conn, inputs, tenant, rule_version, model, level="light"):
    hits = 0
    for p in inputs:
        h = sha256_hex(normalize_input(p, level))
        key = namespaced_key(tenant, rule_version, model, h, level=level)
        if exact_get(conn, key) is not None: hits += 1
        else: exact_put(conn, key, tenant, rule_version, model, h, {"stub": "answer"})
    return {"total": len(inputs), "hits": hits, "hit_rate": hits/len(inputs)}

# (label, n_pairs, window_days, chronic_share, refill_cycle_days)
REFILL_PARAM_GRID = [
    ("low chronic share (20%), 90d cycle",    150, 180, 0.20, 90),
    ("moderate chronic share (30%), 30d cycle",150, 180, 0.30, 30),
    ("high chronic share (50%), 30d cycle",   150, 180, 0.50, 30),
    ("high chronic share (50%), 14d cycle",   150, 180, 0.50, 14),
]

conn = connect(); bootstrap_schema(conn)
rows = []
for i, (label, n_pairs, window_days, chronic_share, cycle) in enumerate(REFILL_PARAM_GRID):
    conn.execute("TRUNCATE exact_cache")
    # seed=42+i, NOT hash(label) -- str hash() is randomized per Python process
    # (PYTHONHASHSEED), which would make this sweep silently non-reproducible
    inputs = gen_prescription_inputs_refill_model(n_pairs, window_days, chronic_share, cycle, seed=42 + i)
    r = replay(conn, inputs, "hospital_A", "fornas_v3", "gemini-2.5-flash-lite", "light")
    rows.append({"assumption": label, "chronic_share": chronic_share, "cycle_days": cycle, **r})
df2 = pd.DataFrame(rows); print(df2.to_string(index=False))
print(f"\nmeasured hit rate ranges {df2['hit_rate'].min():.1%} .. {df2['hit_rate'].max():.1%} across these"
      f" assumptions -- report the RANGE, never a single row, as 'the' hit rate.")

fig, ax = plt.subplots()
ax.barh(df2["assumption"], df2["hit_rate"], color=PALETTE["implicit"])
ax.set_xlim(0,1); ax.set_xlabel("measured hit rate"); ax.set_title("POC2 — hit rate is a range, not a point")
for i, v in enumerate(df2["hit_rate"]): ax.text(v+0.01, i, f"{v:.1%}", va="center")
plt.tight_layout(); plt.show()''')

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

**`build_ms` is a labelled assumption, not a measurement.** A repo-wide search of
cm-claim-validator-service found no persisted, aggregated latency figure for a real drug-restriction
Gemini call — real per-call latency IS computed live in that service but only returned in the API
response, never logged. `1500` is a plausible-sounding round number for "a Gemini call takes seconds,"
not something measured. Treat the **sweep below as the primary artifact** — the full curve from 25ms
to 1500ms — not any single point on it. **Caveat:** 16 threads on one machine is also a narrower
arrival window than 16 pods behind a load balancer; the sweep bounds the naive arm, it does not
forecast it.''')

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

DEFAULT_BUILD_MS = 1500   # UNMEASURED assumption, not a measurement -- see the markdown above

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
(`generateContent` only).

> **Retraction — "156 tokens" was measuring the wrong artifact.** The prompt builder that produced it
> omitted five sections the real production prompt always sends (other prescriptions in the claim,
> prior visit history, supporting documents, OCR'd documents, doctor/specialty fields) — even when
> those sections are empty, production prints them. Verified directly against the real prompt builder:
> the **true minimum is ~370 tokens**, not 156. The cell below reports a **shape grid**, not one point —
> claim size is a function of how much history/documentation is attached, and the schema places **no
> bound** on that count.
>
> **On the 2048 floor:** it is a **vendor product/pricing decision**, not a property of the
> underlying mechanism. The engine-level literature (PagedAttention, SGLang/RadixAttention)
> contains no minimum-token threshold at all — SGLang's page size is *one token*. What that
> literature *does* establish is the **contiguous-prefix** requirement: KV reuse depends only on
> prefix tokens, so a shared *middle* segment is worthless.

This cell proves the fit deterministically (no key needed);
the optional live run at the bottom measures real cost if you set `GEMINI_API_KEY`.''')

code(r'''def cache_eligible(model, prompt_tokens): return prompt_tokens >= PRICING[model]["min_tokens"]

# (label, n_historical_sessions, n_supporting_docs, ocr_paragraphs) -- deliberately NESTED
# (each row a superset of the previous) so token count is guaranteed non-decreasing, and
# calibrated by direct measurement: the last row is the smallest OCR volume in this
# progression observed to actually clear the 2048 floor.
SHAPE_GRID = [
    ("minimal (no history/docs/OCR)",              0, 0, 0),
    ("+1 historical session, +1 doc",              1, 1, 0),
    ("+2 historical sessions, +2 docs",            2, 2, 0),
    ("+2 hist/docs, ~1 OCR page",                  2, 2, 3),
    ("+2 hist/docs, ~3 OCR pages",                 2, 2, 8),
    ("+2 hist/docs, ~5 OCR pages",                 2, 2, 16),
    ("+2 hist/docs, ~6 OCR pages (crosses 2048)",  2, 2, 20),
]

rules = gen_fornas_rules(1, seed=1); rx = gen_prescription_inputs(1, seed=1)[0]
print(f"{'shape':45s}{'~tokens':>9s}   clears 2048 floor?")
grid_rows = []
for label, n_hist, n_docs, ocr in SHAPE_GRID:
    shape = gen_context_shape(n_hist, n_docs, ocr, seed=1)
    prompt = build_drug_prompt(rules[0], rx, **shape)
    tk = approx_token_count(prompt)
    eligible = cache_eligible("gemini-2.5-flash-lite", tk)
    grid_rows.append((label, tk, eligible))
    print(f"{label:45s}{tk:9d}   {eligible}")

large_prompt = build_large_static_block(3000, seed=1) + "\n\n## CASE\nCode this encounter per the tables above."
tk_large = approx_token_count(large_prompt)
print(f"{'large_block (SNOMED-like)':45s}{tk_large:9d}   {cache_eligible('gemini-2.5-flash-lite', tk_large)}")

print(f"\nfloor: 2048 tok (2.5) / 4096 tok (3.x)")
print(f"context-cache breakeven: {breakeven_reuses_per_hour('gemini-2.5-flash-lite'):.1f} reuses/hour "
      f"(a hot static block must be reused this often to beat full price)")
print("=> typical-shaped drug-restriction claims are an EXACT-MATCH story (POC2); only the heavy-OCR")
print("   tail approaches context-cache territory, and we have no real data on how common that tail is.")

fig, ax = plt.subplots()
labels = [r[0] for r in grid_rows]; toks = [r[1] for r in grid_rows]
colors = [PALETTE["good"] if not e else PALETTE["bad"] for _, _, e in grid_rows]
ax.barh(labels, toks, color=colors)
ax.axvline(2048, ls=":", color="grey"); ax.text(2048, -0.7, "2048 floor", fontsize=8, color="grey")
ax.set_xlabel("~tokens"); ax.set_title("POC1 — prompt size is a function of claim shape, not a point")
plt.tight_layout(); plt.show()''')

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
| **2** exact-match | **hit rate ranges ~10–85%** across refill-behavior assumptions (chronic share × cycle length) — see §3 | assumption-swept **range**, not a point; no real ClaimMind traffic to calibrate against |
| **3** stampede | `pg_advisory_lock` holds rebuilds at **1**, invariant across build durations (naive: varies with an **unmeasured** build-time assumption) | single-flight works, **no Redis** — the invariant is the real claim |
| **5** invalidation | **0 / 100** stale served | version-in-key = structural safety |
| **1** context-cost | **~370–2300+ tokens** depending on claim shape (history/docs/OCR); minimal claims sit below the 2048 floor, a heavy-OCR tail can cross it | exact-match is the right lever for *typical* claims; the tail is genuinely unverified without real data |
| **4** semantic | gated (off) | lossy → feed-only, never replace |

**Two numbers were retracted this pass** (full detail in each POC's markdown above): the old "156
tokens" measured a prompt builder missing whole production sections (real minimum ~370); the old
"16 → 1" stampede headline was a single draw from a quantity that varies 1–16 depending on an
unmeasured latency assumption. Both replacements are ranges/sweeps, not new point estimates — the
qualitative conclusions (exact-match fits typical claims; single-flight genuinely holds) survive
correction, but neither was as settled as the original numbers implied.

**Caveats.** All numbers are synthetic — no ClaimMind production or Neon access was used anywhere in
this notebook (mechanism + sensitivity range, not a forecast). The POC's `docs_hash` omits prod's
`ocr` field (slightly optimistic). POC 2 keys on **content**; prod keys on encounter **identity** +
guard columns. POC 1's shape-grid weights are a controlled sweep, not a modelled distribution — we
have no data on how common each claim shape actually is.

**Fix-before-production.** (i) `hashtext` is 32-bit → `hashtextextended`; (ii) replicate prod's
identity key + `docs_hash`/`requirement_hash` guard columns; (iii) add `ocr` to the guard set;
(iv) run POC 1 live for real context-cache cost numbers; (v) get real ClaimMind claim-shape and
refill-behavior data to replace POC 1/2's sensitivity ranges with calibrated estimates.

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
