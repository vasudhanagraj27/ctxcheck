# Threat model

## What is protected

The database and its credentials, the data in reports, and the honesty of the verdict.

## Who might attack

Someone who can open a pull request that changes definitions, questions, intent or policy.

| Threat | Defence | What is left |
|---|---|---|
| Harmful SQL in a definition | Only listed kinds of expression are accepted; column names must be declared. Queries run in a read-only transaction. | Use a `SELECT`-only database user: it is the main protection, and you have to set it up. |
| Expensive queries | Statement timeout, total time budget and row limit, from the base policy. | Queries can still load the database until the limit. |
| Hostile YAML or paths | Safe loader; no aliases or duplicate keys; limits on size, count and depth; links refused. | |
| A change weakening its own check | Policy from the base commit; stricter tier and tolerance; edited and removed questions reported. | Declaring a change is the author's word. Require the owner's review. |
| Changing the workflow or the checker | The example workflow runs the checker from the base branch; `CODEOWNERS`. | A pull request can edit the workflow file. Branch protection must require review. |
| Leaking the database address | Never written to reports; crashes print only the error type. | |
| Data exposed in reports | `report.max_rows` and `report.hide_dimensions`. | Totals are shown, and a database error message may quote a value. |
| Markdown injection in comments | Text from definitions and data is escaped. | |

## Not done yet

No automated scanning of dependencies or the repository for vulnerabilities and secrets.
