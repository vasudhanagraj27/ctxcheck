# Using ctxcheck on pull requests

## With your own PostgreSQL database

You need definitions in your repository (`tables/`, `metrics/`, `questions/`, optionally
`ctxcheck.yml`) and a database user that can only read the tables they name. See
`examples/store/readonly_role.sql`. Store its address as the secret `CTXCHECK_DATABASE_URL`.

```yaml
on: pull_request            # never pull_request_target
permissions:
  contents: read
  pull-requests: write      # only for the comment
jobs:
  definitions:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: OWNER/ctxcheck/action@FULL_COMMIT_HASH
        with:
          path: path/to/definitions
        env:
          CTXCHECK_DATABASE_URL: ${{ secrets.CTXCHECK_DATABASE_URL }}
```

Replace `OWNER` and pin `FULL_COMMIT_HASH`. The database must be reachable from the runner.

Reports contain query results. Anyone who can read the repository can read them, so set
`report.hide_dimensions` and `report.max_rows` in `ctxcheck.yml`.

## Results

| Verdict | Job |
|---|---|
| PASS, WARN | succeeds (`fail-on-warn: true` fails on WARN) |
| BLOCK, NOT_VERIFIED, invalid definitions | fails |

A blocked change moves forward by fixing it, or by declaring it in `ctxcheck-intent.yml` with a
reason. Declaring does not approve it: the metric's owner still reviews it.

## Protecting the rules

1. Add a `CODEOWNERS` entry for definitions, policy and workflows.
2. Protect the main branch: require review from code owners and require this job to pass.
3. If the workflow is limited with `paths:`, a required check stays pending on other pull
   requests. Remove the filter if you make it required.

## Forks

Pull requests from forks get no secrets and a read-only token, so the comment cannot be posted and
a check against your own database cannot connect (it reports NOT_VERIFIED or fails). The report
still goes to the job summary. **This has not been tested with a real fork.**
