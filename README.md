# Caching POC — determination-safe LLM caching

Evidence that caching cuts Gemini spend **without ever changing a clinical/claims
determination**, plus the teaching material built on top of it.

> **The one rule this whole repo serves:** a cache hit may **replace** the model's judgment
> only when the match is **lossless** (exact-match hash / context cache). It may **feed** a
> judgment on similarity (retrieval/RAG) — but on a determination path, similarity may
> **never** match-to-replace. The danger is the *near-miss*: `sildenafil 50mg` vs `100mg`,
> `E11.9` vs `E11.65`.

Canonical spec (formulas, invariants, contracts): `05-Caching-Canonical-Engineering-Spec`
in the Obsidian vault. This repo is its executable half.

---

## Start here

**Just want to see it work?** Open `Caching_POC_Colab.ipynb` in Google Colab →
**Runtime ▸ Run all**. It is fully self-contained: it stands up a throwaway Postgres
*inside the Colab VM*, inlines the whole library, self-checks the safety fence, and runs
every experiment. No clone, no Docker, no API key.

[Open in Colab](https://colab.research.google.com/github/pristian-budi/prompt-caching/blob/main/Caching_POC_Colab.ipynb)

**Want to run it locally instead?**

```bash
docker compose up -d db     # pgvector Postgres on 127.0.0.1:5433
uv sync --group dev
uv run pytest               # 39 tests
```

---

## What's here, and why each piece exists

| Path | Purpose |
|---|---|
| `Caching_POC_Colab.ipynb` | **The artifact.** Self-contained, runnable, narrated end-to-end evidence notebook. |
| `poc_common/` | The library — normalization, keys, store, synth corpus, Gemini client, pricing. Read this to understand *how*. |
| `pocs/` | The experiment bodies, kept as importable modules **so they can be tested**. |
| `tests/` | **39 tests.** The executable proof that the safety fence holds. |
| `tools/build_colab_notebook.py` | Emits the Colab notebook. ⚠️ It **re-declares** the library as string literals rather than deriving it from `poc_common/` — see the drift warning below. |
| `SUMMARY.md` | The go/no-go evidence summary. |

### Why the logic isn't only in the notebook

This is the deliberate design decision, and it's the best-practice lesson of the repo:

**You cannot unit-test code that lives inside notebook cells.** The experiment logic lives
in `pocs/` + `poc_common/` precisely so `tests/` can import it and pin the guarantees that
matter. The fence tests assert that clinically distinct inputs can *never* collide:

```
50mg ≠ 100mg      1.5mg ≠ 15mg      HbsAg (+) ≠ HbsAg (-)      E11.9 ≠ E11.65
```

Two real bugs were caught this way during the build — an `aggressive` normalization pass
that turned `1.5mg` into `15mg` (a 10× dose error) and one that collapsed `(+)`/`(-)`
serology. A notebook alone would have shipped both silently. On a determination path that
is the difference between a cost optimization and a clinical incident.

> ⚠️ **Known defect — the notebook is a second copy, not a derivation.**
> `tools/build_colab_notebook.py` does **not** import `poc_common/`; it re-types the library as
> string literals. So the library genuinely exists **twice** and the two can drift — they already
> have (`generate()` streaming vs non-streaming; a stale token figure). The generator also writes
> its output **unconditionally**, with no `--check` or dry-run, and emits `"outputs": []` — so
> running it **overwrites the committed Run-all evidence**. Treat it as a scaffold, not a source of
> truth, and re-run the notebook after regenerating. Making it derive from `poc_common/` is the
> real fix and is still open.

---

## The experiments

| # | Question | Result |
|---|---|---|
| 1 | Does explicit context caching fit this prompt? | Drug prompt **156 tok** ⇒ *ineligible* (2048 floor); large block **3023 tok** ⇒ eligible. Breakeven **11.1 reuses/hr**. Live \$ figures pending an API key. |
| 2 | How much work is losslessly skippable? | **35.1%** hit rate — a *content-duplication proxy / upper bound*, **not** a production forecast. |
| 3 | Single-flight without Redis? | `pg_advisory_lock` pins rebuilds at **1 — invariant** across every build duration and trial. The naive arm is stochastic and rises with build duration — the notebook's committed sweep observed **5–16** across 25–1500 ms (lower values occur at short builds). It is motivation, not a headline: re-running reproduces the shape, not the numbers. |
| 5 | Can a rule change serve a stale verdict? | **0 / 100**. Version-in-key orphans everything atomically. |
| 4 | Semantic caching | **Gated and deliberately unimplemented** — lossy, so it may feed but never replace. |

**Headline finding:** drug restriction is an **exact-match** problem, not a context-cache
problem. The context-cache lever lives in SNOMED / Medical Grouper, where a large reusable
static block actually clears the token floor.

---

## Before production

1. Key on encounter **identity** (`tenant:encounter_id:item_id`) with `docs_hash` /
   `requirement_hash` as guard columns — not a content hash.
2. Add `ocr` to the guard set (its omission makes the measured hit rate optimistic).
3. `hashtext` is 32-bit → use `hashtextextended`. At \(10^5\) live keys the collision
   probability is ~69%. It costs throughput, not correctness, but fix it.
4. Run experiment 1 live for real context-cache cost numbers.
