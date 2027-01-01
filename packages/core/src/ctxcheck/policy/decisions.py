"""Whether a fixed business rule gives a different answer after the change. No AI is involved."""

import operator
from decimal import Decimal
from typing import Any

from ctxcheck.compare.questions import Results
from ctxcheck.graph.diff import Diff
from ctxcheck.model.config import POLICY_FILE, Decision, Intent, Policy
from ctxcheck.model.errors import DefinitionError, Problem
from ctxcheck.model.project import Project
from ctxcheck.policy.verdict import Finding, Verdict

_OPERATORS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le}


def validate_decisions(policy: Policy, project: Project) -> None:
    """A rule needs a saved question that answers with exactly one row."""
    problems = []
    for rule in policy.decisions:
        question = project.questions.get(rule.question)
        if question is None:
            why = f"unknown question '{rule.question}'"
        elif rule.metric not in question.metrics:
            why = f"question '{rule.question}' does not ask for '{rule.metric}'"
        elif question.dimensions or question.having:
            why = f"question '{rule.question}' must not have dimensions or having"
        else:
            continue
        problems.append(Problem(POLICY_FILE, 1, f"{rule.id}: {why}"))
    if problems:
        raise DefinitionError(problems)


def _choose(rule: Decision, value: Any) -> str | None:
    if value is None:
        return None
    return rule.then if _OPERATORS[rule.op](Decimal(str(value)), rule.threshold) else rule.otherwise


def _short(value: Any) -> str:
    return format(Decimal(str(value)).quantize(Decimal("0.01")), "f")


def decide(
    rules: tuple[Decision, ...],
    results: Results,
    base: Project,
    head: Project,
    diff: Diff,
    intent: Intent | None,
) -> tuple[list[dict[str, str]], tuple[Finding, ...]]:
    """Report entries and findings for the rules whose question was run."""
    by_id = {r.question.id: r for r in results.questions}
    declared = {c.metric for c in intent.expected_changes} if intent else set()
    entries: list[dict[str, str]] = []
    findings: list[Finding] = []
    for rule in rules:
        result = by_id.get(rule.question)
        # A question that did not complete already has its own finding.
        if result is None or result.base is None or result.answers is None:
            continue
        position = result.question.metrics.index(rule.metric)
        values = [side.rows[0][position] for side in (result.base, result.head)]
        before, after = (_choose(rule, v) for v in values)
        question = base.questions[rule.question]
        tiers = [question.tier]
        tiers += [p.metrics[rule.metric].tier for p in (base, head) if rule.metric in p.metrics]
        tier = min(tiers)

        def finding(
            verdict: Verdict,
            kind: str,
            message: str,
            rule: Decision = rule,
            tier: int = tier,
            owner: str = question.owner,
        ) -> Finding:
            path = diff.affected.get(rule.metric, ())
            return Finding(verdict, kind, message, tier, rule.question, rule.metric, path, owner)

        if before is None or after is None:
            why = f"'{rule.text}' cannot be decided: {rule.metric} has no value"
            findings.append(finding(Verdict.NOT_VERIFIED, "unverified", why))
            continue
        entry = {
            "id": rule.id,
            "text": rule.text,
            "metric": rule.metric,
            "before": before,
            "after": after,
            "before_value": _short(values[0]),
            "after_value": _short(values[1]),
        }
        entries.append(entry)
        if before != after:
            message = f"'{rule.text}' flips from '{before}' to '{after}'"
            if rule.metric in declared:
                verdict, message = Verdict.WARN, f"{message}, and {rule.metric} is declared"
            else:
                verdict = Verdict.BLOCK if tier <= 2 else Verdict.WARN
            findings.append(finding(verdict, "decision_changed", message))
    return entries, tuple(findings)
