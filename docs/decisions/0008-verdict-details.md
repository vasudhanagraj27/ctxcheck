# Verdict choices the spec left open

**Context.** The spec's table does not cover every case met while building it.

**Decision.**
- Naming a question under `expected_question_changes` covers every difference in it.
- A declared rename is applied to the base wording, so the same question is still compared.
- A definition that stops working is BLOCK, even if no saved question uses it.
- A declared question removal excuses the question failing on the new version.
- A question added by the change is run on both versions when both can answer it.
- Policy comes from the base commit. Intent counts only if the change added or edited it.

**Trade-off.** Naming a question is a broad permission, so it relies on the reviewer.
