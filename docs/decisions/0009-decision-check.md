# Decision check

**Context.** A changed number matters more when it changes what someone would do.

**Decision.** The policy file, read from the base commit, can name rules over a single-row saved
question, such as "increase ad spend only if ROAS is at least 3.0". Code applies each rule to both
answers. A flip blocks unless the rule's metric is declared.

**Trade-off.** This is a fixed rule, not an AI agent. The example store's ad spend was raised so
that last quarter's ROAS sits just above 3.0: the crossing in the demo is staged.
