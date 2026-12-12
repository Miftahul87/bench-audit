"""Check audit findings against EvalPlus, which the audit itself never reads.

HumanEval+ and MBPP+ (Liu et al., 2023) add input contracts and many more tests.
For each finding this asks whether the witness input is legal under the contract, and
whether the wrong solution also disagrees with the reference on EvalPlus's inputs.
"""

import argparse
import gzip
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from bench_audit import worker
from bench_audit.probes import build_probes
from bench_audit.tasks import LOADERS, Task


def like(value, example):
    """JSON has no tuples or sets. Restore them from an input the original tests use."""
    if isinstance(value, list) and isinstance(example, list | tuple | set):
        inner = next(iter(example), None)
        return type(example)(like(v, inner) for v in value)
    return value


def stronger_tests(task: Task, source: str, row: dict) -> str:
    """ "wrong", "ok" or "unknown" for this solution on every EvalPlus input."""

    def run():
        calls = worker.record_inputs(task.reference, task.tests, task.entry_point)
        inputs = [
            tuple(like(v, e) for v, e in zip(args, calls[0], strict=False))
            for args in row["base_input"] + list(row["plus_input"] or [])
        ]
        found = worker.find_witness(task.reference, source, task.entry_point, inputs)
        return {"status": "wrong" if found["status"] == "found" else "ok"}

    result = worker.forked(run, 60)
    return result["status"] if result and result["status"] in ("wrong", "ok") else "unknown"


def legal(call: str, row: dict) -> bool:
    """Whether the witness input passes the EvalPlus contract, which is a set of asserts."""
    head = row["prompt"] if "def " in row["prompt"] else ""
    body = row["contract"] + row["canonical_solution"]
    if not head:  # MBPP+ keeps whole functions, with the contract as separate asserts
        signature, rest = row["canonical_solution"].split(f"def {row['entry_point']}", 1)
        line, after = rest.split("\n", 1)
        body = f"{signature}def {row['entry_point']}{line}\n{row['contract']}{after}"

    def run():
        eval(call, worker.load(head + body))
        return {"status": "ok"}

    result = worker.forked(run, 10)
    return bool(result) and result["status"] == "ok"


def check(job) -> list[dict]:
    task, report, row = job
    probes = {(p.line, p.before, p.after): p for p in build_probes(task) if p.kind == "mutant"}
    return [
        {
            "task": task.id,
            "legal": legal(f["call"], row),
            "plus": stronger_tests(task, probes[f["line"], f["before"], f["after"]].source, row),
            "finding": f,
        }
        for f in report["findings"]
        if f["kind"] == "mutant"
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("format", choices=["humaneval", "mbpp"])
    parser.add_argument("benchmark", type=Path)
    parser.add_argument("plus", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--show", action="store_true", help="print findings not confirmed")
    args = parser.parse_args()
    tasks = {t.id: t for t in LOADERS[args.format](args.benchmark)}
    with gzip.open(args.plus, "rt") as f:
        plus = {r["task_id"].replace("Mbpp/", "MBPP/"): r for r in map(json.loads, f)}
    reports = json.loads(args.report.read_text())["tasks"]
    jobs = [
        (tasks[r["id"]], r, plus[r["id"]]) for r in reports if r["findings"] and r["id"] in plus
    ]
    with ProcessPoolExecutor(8) as pool:
        rows = [row for result in pool.map(check, jobs) for row in result]
    confirmed = {r["task"] for r in rows if r["plus"] == "wrong"}
    either = {r["task"] for r in rows if r["plus"] == "wrong" or r["legal"]}
    everything = {r["task"] for r in rows}
    summary = {
        "tasks_covered_by_plus": sum(t in plus for t in tasks),
        "tasks_flagged": len(everything),
        "tasks_confirmed_by_stronger_tests": len(confirmed),
        "tasks_with_legal_witness_or_confirmed": len(either),
        "findings": len(rows),
        "findings_with_legal_witness": sum(r["legal"] for r in rows),
        "findings_by_stronger_tests": dict(sorted(Counter(r["plus"] for r in rows).items())),
        "tasks_not_confirmed": sorted(everything - confirmed),
    }
    print(json.dumps(summary, indent=2))
    if args.show:
        for r in rows:
            if r["task"] not in confirmed:
                f = r["finding"]
                status = "legal" if r["legal"] else "illegal"
                print(f"{r['task']} {status} {r['plus']}: {f['before']} -> {f['after']}")
                print(f"    {f['call']} should be {f['expected']}, got {f['actual']}")
    if args.json:
        args.json.write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
