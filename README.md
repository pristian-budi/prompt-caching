# Caching POC Suite

Agnostic, measurement-first proof that caching cuts Gemini spend without altering
a determination. See `docs/plans/2026-07-18-caching-poc-suite.md`.

## Run cold
1. `cp .env.example .env` and fill `GEMINI_API_KEY` (POC 1 only).
2. `docker compose up -d db`
3. `uv sync --group dev`
4. `uv run pytest`
5. `uv run jupyter lab` → run a notebook in `notebooks/`.
