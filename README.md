# Caching POC Suite

Agnostic, measurement-first proof that caching cuts Gemini spend without altering
a determination. See `docs/plans/2026-07-18-caching-poc-suite.md`.

## Run cold
1. `cp .env.example .env` and fill `GEMINI_API_KEY` (POC 1 only).
2. `docker compose up -d db`
3. `uv sync --group dev`
4. `uv run pytest`
5. `uv run jupyter lab` → run a notebook in `notebooks/`.

Each notebook's first cell adds the project root to `sys.path` so `poc_common`/`pocs`
import cleanly regardless of Jupyter's working directory. If importing `poc_common`
still fails, launch Jupyter from the project root (`uv run jupyter lab` from this
directory, not a subfolder).
