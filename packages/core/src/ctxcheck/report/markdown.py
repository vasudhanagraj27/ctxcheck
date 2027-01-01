"""Markdown for a terminal, a job summary or a pull request comment. All text is escaped."""

from typing import Any


def escape(value: object) -> str:
    text = "NULL" if value is None else str(value)
    text = " ".join(text.split())
    for char in "\\`*_[]<>|#~":
        text = text.replace(char, "\\" + char)
    return text.replace("@", "@\u200b")  # no accidental mentions


def _table(header: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(escape(v) for v in row) + " |" for row in rows]
    return lines


def render(report: dict[str, Any]) -> str:
    lines = [f"## ctxcheck: {escape(report['verdict'])}".replace("\\_", "_"), ""]
    lines.append(
        f"{report['questions_run']} saved question(s) run, "
        f"{len(report['questions'])} with different answers."
    )
    for decision in report.get("decisions", []):
        flipped = decision["before"] != decision["after"]
        lines += [
            "",
            f"**{'Decision changed' if flipped else 'Decision unchanged'}:** "
            f"{escape(decision['text'])} {escape(decision['before'])} → "
            f"{escape(decision['after'])} ({escape(decision['metric'])} "
            f"{escape(decision['before_value'])} → {escape(decision['after_value'])})",
        ]
    if report["could_affect"]:
        lines += ["", "**Could be affected:** "]
        lines[-1] += ", ".join(
            escape(" -> ".join(path)).replace("\\>", ">")
            for path in report["could_affect"].values()
        )
    if report["findings"]:
        lines += ["", "### What needs attention", ""]
        lines += _table(
            ["Verdict", "Question or metric", "Finding", "Owner"],
            [
                [
                    f["verdict"],
                    f["question"] or f["metric"],
                    f["message"],
                    f["owner"] or "",
                ]
                for f in report["findings"]
            ],
        )
    for question in report["questions"]:
        lines += ["", f"### {escape(question['id'])}", "", escape(question["text"])]
        dimensions = question["dimensions"]
        if question["changed"]:
            lines.append("")
            lines += _table(
                [*dimensions, "metric", "before", "after", "difference"], question["changed"]
            )
        for key, title in (("removed", "Rows that left"), ("added", "Rows that joined")):
            if question[f"{key}_total"]:
                lines += ["", f"**{title}: {question[f'{key}_total']}**", ""]
                lines += _table([*dimensions, *question["metrics"]], question[key])
        hidden = question["changed_total"] - len(question["changed"])
        if hidden > 0:
            lines += ["", f"{hidden} more changed value(s) not shown."]
    return "\n".join(lines) + "\n"
