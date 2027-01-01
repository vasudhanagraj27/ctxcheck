# ctxcheck

**A safety check that shows which business answers will change before a metric definition change
goes live.**

Someone changes `revenue` to subtract refunds, and says it will also change average order value.
Return on ad spend, gross margin and the VIP customer list are built on revenue too. `ctxcheck`
runs your saved questions against the old and new definitions and blocks what nobody declared.

## What it looks like

From the report on a [pull request that gets blocked](https://github.com/vasudhanagraj27/ctxcheck/pull/1),
on synthetic data:

> ## ctxcheck: BLOCK
> 21 saved question(s) run, 21 with different answers.
>
> **Decision changed:** Should we increase ad spend? Increase ad spend → Hold ad spend
> (roas 3.08 → 2.92)
>
> | Verdict | Question | Finding | Owner |
> |---|---|---|---|
> | BLOCK | margin-last-quarter | gross_margin changed in 1 row(s), not declared | finance |
> | BLOCK | roas-last-quarter | roas changed in 1 row(s), not declared | marketing |
> | BLOCK | vip-customers-ytd | 11 row(s) left and 0 joined the answer, not declared | leadership |

A [wording-only pull request](https://github.com/vasudhanagraj27/ctxcheck/pull/2) passes.

## Quick start

You need Git, Docker and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/vasudhanagraj27/ctxcheck.git && cd ctxcheck
uv sync --locked --all-packages

docker run -d --name ctxcheck-pg -e POSTGRES_PASSWORD=local-only -e POSTGRES_DB=ctxcheck \
  -p 127.0.0.1:55432:5432 postgres:19
export CTXCHECK_DATABASE_URL=postgresql://postgres:local-only@127.0.0.1:55432/ctxcheck
sleep 10   # give PostgreSQL time to start

uv run python examples/store/generate.py --size demo --out data/demo
uv run python examples/store/load.py data/demo
```

Now make a change. In `examples/store/metrics/revenue.yml`, change the `revenue` expression to
`"gross_revenue - discounts - refunds"`, then:

```bash
git switch -c try-refunds
git commit -am "Revenue excludes refunds"
uv run ctxcheck check --path examples/store --base main
```

The verdict is `BLOCK`, because nothing was declared. To declare what you expect, add
`examples/store/ctxcheck-intent.yml`, commit it and run the check again:

```yaml
version: 1
reason: Finance reports revenue after refunds.
expected_changes:
  - metric: revenue
  - metric: aov
```

Revenue and average order value now only warn. The other effects still block.

When you are done: `docker rm -f ctxcheck-pg`.

## How it works

```
definitions before   definitions after
          \               /
        validate and compare them
                  |
     pick the saved questions affected
                  |
   run both on one read-only snapshot
                  |
       compare rows and values
                  |
   PASS / WARN / NOT_VERIFIED / BLOCK
```

| Verdict | Meaning | Exit code |
|---|---|---|
| PASS | No answer changed | 0 |
| WARN | Declared or low-priority changes; an owner should look | 0 (1 with `--fail-on-warn`) |
| NOT_VERIFIED | Something could not be checked | 2 |
| BLOCK | An undeclared change, or something that stopped working | 1 |
| (invalid files) | The definitions or policy cannot be read | 3 |

- **Code decides the verdict.** No AI is involved in running or judging a check.
- **An incomplete check never passes.** Errors, timeouts and cut-off results are reported.
- **A change cannot soften its own check.** Policy comes from the base commit, and the stricter
  tier and tolerance of the two versions apply.

Commands: `validate`, `diff` (what could be affected, without a database), `check` and `render`.
Use on pull requests, including with your own database: [docs/github-action.md](docs/github-action.md).
Design decisions: [docs/decisions/](docs/decisions/).

## Benchmark

| | ctxcheck | Baseline |
|---|---|---|
| Harmful changes caught, main cases | 10 of 10 | 1 of 10 |
| Harmful changes caught, holdout | 6 of 8 | 0 of 8 |
| Safe changes wrongly blocked, all cases | 1 of 15 | 0 of 15 |

The baseline validates the files and runs one query on each edited metric. The cases are
synthetic, few, and written by the author of the tool, so **they do not show accuracy on real
projects**. Misses are listed in [benchmarks/results.md](benchmarks/results.md).

Reproduce (loads the example store into the database above, replacing those tables):

```bash
uv run python benchmarks/run.py
```

## Limitations

- PostgreSQL only.
- Reads its own YAML format only, not dbt, LookML or other semantic layers.
- A change is only seen if today's data shows it. A new filter that matches no rows yet passes.
- Only saved questions are checked.
- Rewording a saved question counts as editing it and must be declared.
- No web interface, API, approvals or history.
- Tried only on synthetic data. Pull requests from forks have not been tested.

## Security

Definitions contain SQL and may come from an unreviewed pull request. See
[docs/security.md](docs/security.md).

## How it was built

Built with AI coding tools. The checks on that work are in the repository: totals worked by hand
for a 20-order dataset, all 15 example metrics compared with separately written SQL on a real
PostgreSQL, benchmark expectations committed before the first run, and CI on pushes and pull requests.

## Contributing

```bash
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest
```

Database tests need `CTXCHECK_DATABASE_URL` pointing at a throwaway database.

## License

Apache-2.0.
