# Store data model

**Context.** Metrics must stay reachable by the same dimensions after a definition changes,
and metric SQL may not contain subqueries.

**Decision.** Discounts and refunds are recorded per order item. Customers store their first
completed order date and its channel. `channel` means the same thing on orders and ad spend.

**Trade-off.** Order-wide discounts would have to be split across items. The stored first
order columns must be kept consistent with orders, which a test checks.
