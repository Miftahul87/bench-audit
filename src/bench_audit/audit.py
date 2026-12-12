"""Run the probes for each task and decide what they show."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .probes import build_probes
from .tasks import Task

WORKER = Path(__file__).with_name("worker.py")

BROKEN = "broken_reference"
FLAKY = "flaky_tests"
SLOW = "too_slow"
STUB = "stub_passes"
EXAMPLES = "examples_pass"
WEAK = "weak_tests"
CLEAN = "no_defect_found"
VERDICTS = (BROKEN, FLAKY, SLOW, STUB, EXAMPLES, WEAK, CLEAN)


@dataclass(frozen=True)
class Settings:
    reference_limit: float = 60.0  # seconds for the reference to pass the tests
    time_limit: float = 5.0  # seconds for a probe, or 4 times the reference if that is longer
    search_limit: float = 120.0  # seconds to look for one witness
    inputs: int = 400  # varied inputs tried per surviving solution
    workers: int = 8


@dataclass(frozen=True)
class Finding:
    """A solution that passes, with an input on which it disagrees with the reference."""

    kind: str
    line: int
    before: str
    after: str
    call: str
    expected: str
    actual: str


@dataclass
class Report:
    id: str
    verdict: str
    mutants: int = 0
    survived: int = 0
    with_counterexample: int = 0
    unfinished: int = 0  # survivors whose search for a counterexample ran out of time
    detail: str = ""
    findings: list[Finding] = field(default_factory=list)


def run_worker(task: Task, probes: list[str], settings: Settings) -> dict | None:
    job = {
        "reference": task.reference,
        "tests": task.tests,
        "entry_point": task.entry_point,
        "probes": probes,
        "reference_limit": settings.reference_limit,
        "limit": settings.time_limit,
        "search_limit": settings.search_limit,
        "inputs": settings.inputs,
    }
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run(
            [sys.executable, "-I", str(WORKER)],
            input=json.dumps(job),
            capture_output=True,
            text=True,
            cwd=folder,
            env={"PYTHONHASHSEED": "0", "PATH": "/usr/bin:/bin"},
        )
    return json.loads(done.stdout) if done.returncode == 0 and done.stdout else None


def audit_task(task: Task, settings: Settings | None = None) -> Report:
    settings = settings or Settings()
    try:
        probes = build_probes(task)
    except SyntaxError as error:
        return Report(task.id, BROKEN, detail=f"SyntaxError: {error.msg}")
    result = run_worker(task, [p.source for p in probes], settings)
    if result is None:
        raise RuntimeError(f"{task.id}: the worker process failed")

    first, second = result["reference"]
    if "timeout" in (first["status"], second["status"]):
        return Report(task.id, SLOW)
    if first["status"] != second["status"]:
        return Report(task.id, FLAKY, detail=f"{first['status']} then {second['status']}")
    if first["status"] != "passed":
        return Report(task.id, BROKEN, detail=first.get("detail", first["status"]))

    passed = [r["status"] == "passed" for r in result["probes"]]
    kinds = {p.kind for p, ok in zip(probes, passed, strict=True) if ok}
    report = Report(
        task.id,
        CLEAN,
        mutants=sum(p.kind == "mutant" for p in probes),
        unfinished=result["unfinished"],
        survived=sum(ok and p.kind == "mutant" for p, ok in zip(probes, passed, strict=True)),
    )
    for index, witness in sorted(result["witnesses"].items(), key=lambda kv: int(kv[0])):
        p = probes[int(index)]
        report.findings.append(
            Finding(p.kind, p.line, p.before, p.after, *(witness[k] for k in
                    ("call", "expected", "actual")))
        )  # fmt: skip
    report.with_counterexample = sum(f.kind == "mutant" for f in report.findings)
    shown = {f.kind for f in report.findings}
    if "stub" in kinds & shown:
        report.verdict = STUB
    elif "examples" in kinds & shown:
        report.verdict = EXAMPLES
    elif "mutant" in shown:
        report.verdict = WEAK
    return report


def audit(tasks: Iterable[Task], settings: Settings | None = None) -> list[Report]:
    settings = settings or Settings()
    with ThreadPoolExecutor(settings.workers) as pool:
        return list(pool.map(lambda t: audit_task(t, settings), tasks))


def summarise(reports: list[Report]) -> dict:
    counts = Counter(r.verdict for r in reports)
    return {
        "tasks": len(reports),
        "verdicts": {v: counts[v] for v in VERDICTS},
        "mutants": sum(r.mutants for r in reports),
        "survived": sum(r.survived for r in reports),
        "unfinished": sum(r.unfinished for r in reports),
        "with_counterexample": sum(r.with_counterexample for r in reports),
    }


def to_json(reports: list[Report]) -> str:
    body = {"summary": summarise(reports), "tasks": [asdict(r) for r in reports]}
    return json.dumps(body, indent=1) + "\n"
