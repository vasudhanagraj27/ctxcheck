# Benchmark results

Reproduce with `uv run python benchmarks/run.py`.

The cases are synthetic, few, and written by the author of the tool. They do not show
accuracy on real projects. Expected verdicts were committed before the first run.
The baseline validates the files and runs one query on each directly edited metric.

## Main cases

| Measure | ctxcheck | Baseline |
|---|---|---|
| bad changes caught | 10 of 10 | 1 of 10 |
| of which NOT_VERIFIED | 0 | 0 |
| safe changes wrongly blocked | 0 of 10 | 0 of 10 |
| median queries per check | 6 | |

| Case | Kind | Expected | ctxcheck | Baseline |
|---|---|---|---|---|
| cancelled-orders-included | bad | BLOCK | BLOCK | PASS |
| count-distinct-to-count | bad | BLOCK | BLOCK | PASS |
| declared-filter | safe | WARN | WARN | PASS |
| declared-question-removal | safe | WARN | WARN | PASS |
| declared-refund-change | safe | WARN | WARN | PASS |
| description-edited | safe | PASS | PASS | PASS |
| equivalent-expression | safe | PASS | PASS | PASS |
| equivalent-sql | safe | PASS | PASS | PASS |
| files-reorganized | safe | PASS | PASS | PASS |
| filter-removed | bad | BLOCK | BLOCK | PASS |
| join-declared-wrongly | bad | BLOCK | BLOCK | PASS |
| label-changed | safe | PASS | PASS | PASS |
| owner-changed | safe | PASS | PASS | PASS |
| question-deleted-to-hide | bad | BLOCK | BLOCK | PASS |
| ratio-swapped | bad | BLOCK | BLOCK | PASS |
| refunds-dated-by-order | bad | BLOCK | BLOCK | PASS |
| revenue-effect-on-roas-undeclared | bad | BLOCK | BLOCK | PASS |
| unit-changed | bad | BLOCK | BLOCK | PASS |
| unused-metric-with-question | safe | PASS | PASS | PASS |
| used-metric-removed | bad | BLOCK | BLOCK | BLOCK |

## Holdout (rules not tuned on these)

| Measure | ctxcheck | Baseline |
|---|---|---|
| bad changes caught | 6 of 8 | 0 of 8 |
| of which NOT_VERIFIED | 0 | 0 |
| safe changes wrongly blocked | 1 of 5 | 0 of 5 |
| median queries per check | 10 | |

| Case | Kind | Expected | ctxcheck | Baseline |
|---|---|---|---|---|
| average-instead-of-sum | bad | BLOCK | BLOCK | PASS |
| channel-means-status | bad | BLOCK | BLOCK | PASS |
| channel-quietly-excluded | bad | BLOCK | BLOCK | PASS |
| declared-units-doubled | safe | WARN | WARN | PASS |
| discounts-ignored | bad | BLOCK | BLOCK | PASS |
| filter-that-matches-nothing-yet | bad | PASS | PASS | PASS |
| minor-metric-filter-removed | bad | WARN | WARN | PASS |
| new-unused-dimension | safe | PASS | PASS | PASS |
| question-wording-fixed | safe | BLOCK | BLOCK | PASS |
| redundant-filter | safe | PASS | PASS | PASS |
| subtract-zero | safe | PASS | PASS | PASS |
| tier-lowered-to-soften | bad | BLOCK | BLOCK | PASS |
| wrong-metric-declared | bad | BLOCK | BLOCK | PASS |

**Missed:**

- `filter-that-matches-nothing-yet`: Large lines are excluded; today's data has none, so no answer moves.
- `minor-metric-filter-removed`: A tier 3 metric loses its filter. The rules only warn.

**Wrongly blocked:**

- `question-wording-fixed`: Only a question's display text changes. Any edit needs declaring.

Seconds per check where this file was made: median 1.2, longest 2.9. Times vary by machine.
