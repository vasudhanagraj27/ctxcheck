"""The one function behind the command line, and later the Action and the worker."""

import tempfile
import time
from pathlib import Path
from typing import Any

from ctxcheck import __version__
from ctxcheck.compare.questions import check_answers
from ctxcheck.graph.diff import compare
from ctxcheck.model import gitsource
from ctxcheck.model.config import INTENT_FILE, load_intent, load_policy
from ctxcheck.model.loader import load_project
from ctxcheck.policy.decisions import decide, validate_decisions
from ctxcheck.policy.verdict import evaluate
from ctxcheck.report.build import FORMAT_VERSION, finding_entry, question_entry
from ctxcheck.runner.run import Limits


def _changed_file(base: Path, head: Path, name: str) -> bool:
    old, new = base / name, head / name
    return new.is_file() and (not old.is_file() or old.read_bytes() != new.read_bytes())


def check(
    repository: Path,
    path: str,
    base_ref: str,
    head_ref: str,
    database_url: str,
    everything: bool = False,
) -> dict[str, Any]:
    started = time.monotonic()
    commits = [gitsource.resolve(repository, ref) for ref in (base_ref, head_ref)]
    with tempfile.TemporaryDirectory() as scratch:
        roots = [Path(scratch) / side for side in ("base", "head")]
        for commit, root in zip(commits, roots, strict=True):
            gitsource.export(repository, commit, path, root)
        policy = load_policy(roots[0])  # always the base version's rules
        base = load_project(roots[0])
        validate_decisions(policy, base)
        head = load_project(roots[1], lenient=True)
        # An intent file left over from an earlier change does not count.
        intent = load_intent(roots[1]) if _changed_file(roots[0], roots[1], INTENT_FILE) else None

    diff = compare(base, head)
    limits = Limits(**policy.limits.model_dump())
    results = check_answers(
        base, head, diff, database_url, limits, everything, policy.default_tolerance
    )
    verdict, findings = evaluate(base, head, diff, results, intent)
    decisions, flips = decide(policy.decisions, results, base, head, diff, intent)
    findings = (*flips, *findings)
    verdict = max([verdict, *(f.verdict for f in flips)])
    entries = [question_entry(r, policy.report) for r in results.questions]
    return {
        "format_version": FORMAT_VERSION,
        "tool_version": __version__,
        "base_commit": commits[0],
        "head_commit": commits[1],
        "snapshot_time": results.snapshot_time,
        "verdict": verdict.name,
        "intent_reason": intent.reason if intent else None,
        "findings": [finding_entry(f) for f in findings],
        "decisions": decisions,
        "could_affect": {name: list(p) for name, p in sorted(diff.affected.items())},
        "coverage_gaps": list(diff.gaps),
        "unverified": sorted(
            {f.question for f in findings if f.kind == "unverified" and f.question}
        ),
        "questions_run": len(results.questions),
        "questions": [e for e in entries if e],
        "query_count": results.query_count,
        "duration_seconds": round(time.monotonic() - started, 3),
    }
