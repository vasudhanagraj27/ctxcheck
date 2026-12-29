# Synthetic data in three sizes

**Context.** The checks need reproducible data with known awkward cases, including ad spend
alongside sales.

**Decision.** A hand-written 20-order set with totals worked by hand, and a seeded generator
for about 10,000 (demo) and 100,000 (speed) orders.

**Trade-off.** We wrote both the data and the tool, so passing tests do not show it works on
a real company's data. Return on ad spend here is blended: there is no attribution.
