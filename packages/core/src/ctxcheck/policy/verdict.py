"""Ordinary code decides the verdict. An incomplete check is never a PASS."""

from dataclasses import dataclass
from enum import IntEnum

from ctxcheck.compare.questions import QuestionResult, Results
from ctxcheck.graph.diff import Diff
from ctxcheck.model.config import Intent
from ctxcheck.model.project import Project


class Verdict(IntEnum):  # higher wins
    PASS = 0
    WARN = 1
    NOT_VERIFIED = 2
    BLOCK = 3


@dataclass(frozen=True)
class Finding:
    verdict: Verdict
    kind: str
    message: str
    tier: int
    question: str | None = None
    metric: str | None = None
    path: tuple[str, ...] = ()
    owner: str | None = None


def _by_tier(tier: int) -> Verdict:
    return Verdict.BLOCK if tier <= 2 else Verdict.WARN


class _Context:
    def __init__(self, base: Project, head: Project, diff: Diff, intent: Intent | None) -> None:
        self.base, self.head, self.diff = base, head, diff
        self.declared = {c.metric for c in intent.expected_changes} if intent else set()
        self.removals = set(intent.expected_question_removals) if intent else set()
        self.edits = set(intent.expected_question_changes) if intent else set()
        self.renames = {c.fields[0]: c.name for c in diff.metrics if c.kind == "renamed"}

    def metric_tier(self, name: str) -> int:
        """The more critical of the two versions, so lowering a tier does not help."""
        names = (name, self.renames.get(name, name))
        found = [p.metrics[n] for p in (self.base, self.head) for n in names if n in p.metrics]
        found += [self.head.broken_metrics[n][0] for n in names if n in self.head.broken_metrics]
        return min((m.tier for m in found), default=1)

    def question_tier(self, key: str) -> int:
        found = [p.questions[key] for p in (self.base, self.head) if key in p.questions]
        if key in self.head.broken_questions:
            found.append(self.head.broken_questions[key][0])
        return min((q.tier for q in found), default=1)

    def is_declared(self, metric: str) -> bool:
        return metric in self.declared or self.renames.get(metric) in self.declared


def _answer_findings(context: _Context, result: QuestionResult) -> list[Finding]:
    question = result.question
    key = question.id
    tier = context.question_tier(key)

    def finding(
        verdict: Verdict, kind: str, message: str, metric: str | None = None, at: int = tier
    ) -> Finding:
        path = context.diff.affected.get(metric, ()) if metric else ()
        return Finding(verdict, kind, message, at, key, metric, path, question.owner)

    base, head = result.base, result.head
    # A declared removal is expected to stop working.
    removed = key in context.diff.removed_questions and key in context.removals
    if base is not None and base.status != "ok":
        why = f"the base version could not be checked: {base.message}"
        return [finding(Verdict.NOT_VERIFIED, "unverified", why)]
    if head.status == "error":
        if removed:
            return []
        why = f"does not work with the change: {head.message}"
        return [finding(Verdict.BLOCK, "question_failed", why)]
    if head.status != "ok":
        return [finding(Verdict.NOT_VERIFIED, "unverified", f"not checked: {head.message}")]
    answers = result.answers
    if answers is None:
        return []  # a new question: nothing to compare with

    findings = []
    question_declared = key in context.edits
    for metric in question.metrics:
        count = sum(1 for c in answers.changed if c.metric == metric)
        if not count:
            continue
        at = min(tier, context.metric_tier(metric))
        message = f"{metric} changed in {count} row(s)"
        if question_declared or context.is_declared(metric):
            findings.append(
                finding(Verdict.WARN, "value_changed", f"{message}, as declared", metric, at)
            )
        else:
            findings.append(
                finding(_by_tier(at), "value_changed", f"{message}, not declared", metric, at)
            )

    if answers.added or answers.removed:
        at = min(tier, *(context.metric_tier(m) for m in question.metrics))
        message = f"{len(answers.removed)} row(s) left and {len(answers.added)} joined the answer"
        affected = [m for m in question.metrics if m in context.diff.affected]
        # Declaring a metric does not cover who is in a filtered list.
        declared = question_declared or (
            not question.having and bool(affected) and all(map(context.is_declared, affected))
        )
        cause = affected[0] if affected else None
        verdict = Verdict.WARN if declared else _by_tier(at)
        suffix = "as declared" if declared else "not declared"
        findings.append(finding(verdict, "rows_changed", f"{message}, {suffix}", cause, at))
    return findings


def evaluate(
    base: Project, head: Project, diff: Diff, results: Results, intent: Intent | None
) -> tuple[Verdict, tuple[Finding, ...]]:
    context = _Context(base, head, diff, intent)
    findings: list[Finding] = []

    checked = {r.question.id for r in results.questions}
    for key in diff.selected:
        if key not in checked:  # never let a skipped question look like a success
            findings.append(
                Finding(Verdict.NOT_VERIFIED, "unverified", "was not run", 1, question=key)
            )
    for result in results.questions:
        findings += _answer_findings(context, result)

    for keys, declared, kind, verb in (
        (diff.removed_questions, context.removals, "question_removed", "removed"),
        (diff.edited_questions, context.edits, "question_edited", "edited"),
    ):
        for key in keys:
            verdict = Verdict.WARN if key in declared else Verdict.BLOCK
            how = "as declared" if key in declared else "without being declared"
            findings.append(
                Finding(
                    verdict, kind, f"saved question {verb} {how}", context.question_tier(key), key
                )
            )

    for name, reason in diff.broken_metrics.items():
        findings.append(
            Finding(
                Verdict.BLOCK,
                "metric_broken",
                f"definition no longer works: {reason}",
                context.metric_tier(name),
                metric=name,
                path=diff.affected.get(name, ()),
            )
        )
    known = {r.question.id for r in results.questions}
    for key, reason in diff.broken_questions.items():
        if key not in base.questions and key not in known:
            findings.append(
                Finding(Verdict.BLOCK, "question_failed", reason, context.question_tier(key), key)
            )

    for name in diff.gaps:
        tier = context.metric_tier(name)
        findings.append(
            Finding(
                Verdict.NOT_VERIFIED if tier == 1 else Verdict.WARN,
                "coverage_gap",
                "affected, but no saved question checks it",
                tier,
                metric=name,
                path=diff.affected.get(name, ()),
            )
        )

    ordered = tuple(
        sorted(
            findings,
            key=lambda f: (-f.verdict, f.tier, f.question or "", f.metric or "", f.kind),
        )
    )
    return max((f.verdict for f in ordered), default=Verdict.PASS), ordered
