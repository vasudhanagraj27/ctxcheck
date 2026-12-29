# Closing gaps in the verdict rules

**Context.** A change author can edit the same files that hold tiers and tolerances, and a
declared metric can still move rows in or out of a filtered list unnoticed.

**Decision.**
- Use the stricter tier and tolerance from the base and head versions.
- Declaring a metric covers changed values, not changed membership of a `having` list. The
  question must be declared too, under `expected_question_changes`.
- Metrics can have filters. A change of unit is a change to the metric.

**Trade-off.** Authors declare more. Deliberately loosening a tolerance takes effect only
after it has merged.

Status: agreed, to be built in Stage 1.
