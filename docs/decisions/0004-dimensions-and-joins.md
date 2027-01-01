# Shared dimensions and join paths

**Context.** `channel` exists on orders, on customers (acquisition) and on ad spend, and a
metric may reach more than one of them.

**Decision.** A metric uses the table with that dimension that is the fewest joins away. A tie
is an error. Only many-to-one and one-to-one joins are followed, so joins cannot multiply rows.
`day`, `week`, `month`, `quarter` and `year` group by each metric's own time dimension.

**Trade-off.** "Fewest joins" is a rule the author has to know: revenue by channel means the
order's channel, while new customers by channel means the acquisition channel.
