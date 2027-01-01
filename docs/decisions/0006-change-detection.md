# Deciding what a change touches

**Context.** Comparing file text would flag reformatting and miss changes made through tables
and joins. A broken new version must produce findings, not just a load error.

**Decision.**
- An aggregate metric changed if its compiled SQL or unit changed.
- A question is run if it uses an affected metric or its compiled SQL changed.
- The version under review loads leniently; broken metrics and questions are listed.
- A rename counts only when the new metric says `renamed_from`.

**Trade-off.** An equivalent rewrite of SQL (`a * b` to `b * a`) counts as a change. Running
both versions then shows the answers match.
