# ctxcheck

Shows which business answers change before a metric definition change goes live.

## Commands

```
uv sync --locked --all-packages
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
uv run python examples/store/generate.py --size demo --out data/demo
uv run python examples/store/load.py data/demo
uv run ctxcheck validate --path examples/store
uv run ctxcheck check --base main --head HEAD --path examples/store
uv run python benchmarks/run.py
```

The load and database tests read `CTXCHECK_DATABASE_URL`. They drop and recreate the six
store tables, so point it at a throwaway database:

```
docker run -d --name ctxcheck-pg -e POSTGRES_PASSWORD=local-only -e POSTGRES_DB=ctxcheck \
  -p 127.0.0.1:55432:5432 postgres:19
export CTXCHECK_DATABASE_URL=postgresql://postgres:local-only@127.0.0.1:55432/ctxcheck
```

Without it, database tests are skipped locally and fail in CI.

## Conventions

- Python 3.12, strict mypy, Ruff. Money is never a float.
- The core package has no web, queue or AI dependency.
- Generated data goes in `data/`, which is not committed.

## Rules

1. The local spec file is the source of truth. If it is wrong or contradictory, say so and
   propose a fix before coding around it.
2. Build one stage at a time. Show the acceptance checks and their real output, then wait
   for approval.
3. Write tests with the code. A stage is not done while any test fails.
4. Never invent results. Every published number comes from a command anyone can rerun.
5. Never weaken, skip or delete a test to make it pass. Explain the failure instead.
6. Use current stable dependencies, pinned in the lockfile. Check official docs when unsure.
7. Dependencies need an OSI-approved license. No paid services or API keys may be required.
8. Prefer simple code. Do not add features that are not in the spec.
9. Record design decisions in `docs/decisions/`: context, decision, trade-off.
