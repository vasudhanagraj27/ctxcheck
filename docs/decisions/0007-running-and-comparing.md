# Running both versions

**Context.** A difference must come from the definition change, not from data changing between
runs, and an unfinished run must never look like "no difference".

**Decision.** All queries run in one `REPEATABLE READ READ ONLY` transaction, one after another,
each in a savepoint. A lost connection restarts all of them on a new snapshot. Errors, timeouts,
cut-off results and budget overruns are recorded as such and are never compared. With no
tolerance set, numbers must match exactly.

**Trade-off.** Running one query at a time is slower than in parallel, but simpler. A long run
keeps one transaction open on the database.
