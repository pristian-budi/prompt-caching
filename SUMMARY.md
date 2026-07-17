# Caching POC — Evidence Summary (go/no-go)

Generated from the notebooks in `notebooks/`. Charts in `outputs/`.

## The lever-fit map (POC 1)
**PENDING** — awaiting live API run (needs `GEMINI_API_KEY`); notebook authored.
Code (`pocs/poc1_context_cost.py`, `tests/test_poc1.py`) and the notebook
(`notebooks/POC1_context_cost.ipynb`) are complete and cover the full arm matrix
(2 shapes x 3 cache modes x 2 models), including the deterministic
`cache_eligible()` check that the drug-restriction scaffold (~400 tokens) falls
below the 2048-token explicit-cache floor on `gemini-2.5-flash-lite`. The actual
cost-reduction percentages and breakeven-reuses/hour figure require a live Gemini
API key and have not been run -- do not treat any number here as measured.

## Drug-restriction win (POC 2)
- Exact-match hit rate: **35.1%** (light) / **35.1%** (aggressive) on N=1000, dup=0.35.
- -> up to **35.1%** of Gemini validate calls avoided entirely; number mirrors prod
  `drug_validation_cache` key structure.
- **Caveat:** aggressive == light here because the synthetic corpus has no cosmetic
  text variation; the normalization tradeoff only appears on real free-text data.

## Production-safety (POC 3 + POC 5)
- Stampede: 16-way contention -> **16** rebuilds naive vs **1** with `pg_advisory_lock`. No Redis.
  **Caveat:** the advisory-lock key is a 32-bit `hashtext` -- at production keyspace
  scale, guard against hash collisions falsely serializing distinct keys.
- Invalidation: a `rule_version` bump orphaned **100/100** stale entries, **0** served,
  no cleanup job.

## What we deliberately won't do (POC 4)
- Semantic caching stays off determination paths; notebook gated on Alfian.

## Fidelity caveats
- The POC's `docs_hash` omits prod's `ocr` field, so the measured hit-rate above is
  slightly optimistic relative to production (an extra input dimension in prod means
  more ways for two claims to diverge, which would lower the real hit rate somewhat).
- All POC 2/3/5 numbers come from synthetic data (`poc_common/synth.py`), not real
  claim traffic -- they demonstrate mechanism and order-of-magnitude, not a production
  forecast.

## Recommendation
**[GO / NO-GO -- pending POC 1 cost numbers]**
