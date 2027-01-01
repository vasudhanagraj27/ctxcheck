# How questions become SQL

**Context.** Joining order items and refunds before totalling repeats rows, and a group can
have values for one metric but not another.

**Decision.** Total each base metric on its own, collect every group any of them has, then join
the totals. A missing sum or count is zero; a missing min, max or average is NULL. Division by
zero is NULL.

**Trade-off.** More SQL than one joined query, and "zero" for a missing total is a choice:
a change that removes all rows from a group shows as a value becoming 0, not disappearing.
