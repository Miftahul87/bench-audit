"""bench-audit FILE: find coding tasks whose tests accept wrong solutions."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .audit import CLEAN, Report, Settings, audit, summarise, to_json
from .tasks import LOADERS

LABELS = {
    "broken_reference": "reference solution fails its own tests",
    "flaky_tests": "same solution gives different results",
    "too_slow": "reference solution ran out of time, so not audited",
    "stub_passes": "a function that returns None passes",
    "examples_pass": "memorising the prompt's examples passes",
    "weak_tests": "a one-edit bug passes",
    "no_defect_found": "no defect found",
}


def describe(report: Report) -> str:
    lines = [f"{report.id}: {LABELS[report.verdict]}"]
    if report.detail:
        lines.append(f"  {report.detail}")
    for f in report.findings[:1]:
        if f.kind == "mutant":
            lines += [f"  line {f.line}:  {f.before}", f"  changed to:  {f.after}"]
        lines.append(f"  {f.call} should be {f.expected}, got {f.actual}")
        lines.append(f"  if that input is allowed, add: assert {f.call} == {f.expected}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench-audit", description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--format", choices=LOADERS, default="jsonl")
    parser.add_argument("--task", action="append", help="audit only this task id; repeatable")
    parser.add_argument("--json", type=Path, help="write the full report here")
    parser.add_argument("--workers", type=int, default=Settings.workers)
    parser.add_argument("--quiet", action="store_true", help="print the summary only")
    args = parser.parse_args(argv)

    tasks = LOADERS[args.format](args.file)
    if args.task:
        tasks = [t for t in tasks if t.id in args.task]
    if not tasks:
        parser.error("no matching tasks")
    reports = audit(tasks, Settings(workers=args.workers))
    if not args.quiet:
        for report in reports:
            if report.verdict != CLEAN:
                print(describe(report), end="\n\n")
    summary = summarise(reports)
    print(f"{summary['tasks']} tasks")
    for verdict, count in summary["verdicts"].items():
        print(f"  {count:5}  {LABELS[verdict]}")
    print(
        f"{summary['mutants']} one-edit bugs tried, {summary['survived']} passed the tests, "
        f"{summary['with_counterexample']} of those have a counterexample"
    )
    if args.json:
        args.json.write_text(to_json(reports))
    return int(any(r.verdict != CLEAN for r in reports))


if __name__ == "__main__":
    sys.exit(main())
