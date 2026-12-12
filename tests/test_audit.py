import gzip
import json
from pathlib import Path

import pytest

from bench_audit import audit as a
from bench_audit.cli import main
from bench_audit.tasks import Task, load_humaneval, load_jsonl, load_mbpp

EXAMPLES = Path(__file__).parents[1] / "examples" / "tasks.jsonl"
ADD = "def f(a, b):\n    return a + b\n"


def verdict(reference, tests, **extra):
    return a.audit_task(Task("t", "f", reference, tests, **extra)).verdict


def test_strong_tests_have_no_defect():
    assert verdict(ADD, "assert f(1, 2) == 3\nassert f(5, 1) == 6") == a.CLEAN


def test_weak_tests_come_with_a_counterexample():
    tests = "assert f(0, 0) == 0\nassert f(7, 0) == 7\nassert abs(f(1, 5)) > 3"
    report = a.audit_task(Task("t", "f", ADD, tests))
    assert report.verdict == a.WEAK
    finding = report.findings[0]
    assert (finding.line, finding.after) == (2, "return a - b")
    space = {}
    exec(ADD, space)
    assert repr(eval(finding.call, space)) == finding.expected != finding.actual


def test_tests_that_check_nothing_accept_a_stub():
    assert verdict(ADD, "f(1, 2)") == a.STUB


def test_tests_that_repeat_the_examples_accept_memorisation():
    tests = "assert f(1, 2) == 3\nassert f(1, 5) == 6"
    examples = (("f(1, 2)", "3"), ("f(1, 5)", "6"))
    assert verdict(ADD, tests, examples=examples) == a.EXAMPLES


def test_broken_reference():
    assert verdict(ADD, "assert f(1, 2) == 4") == a.BROKEN
    assert verdict("def f(:", "f()") == a.BROKEN


def test_a_slow_reference_is_not_called_broken():
    task = Task("t", "f", "def f():\n    while True: pass\n", "f()")
    assert a.audit_task(task, a.Settings(reference_limit=0.5)).verdict == a.SLOW


def test_flaky_tests():
    """Passes only when no marker file exists, so the second run fails."""
    tests = "import os\nassert not os.path.exists('seen')\nopen('seen', 'w').close()"
    assert verdict(ADD, tests) == a.FLAKY


def test_survivor_without_counterexample_is_counted_but_not_reported():
    reference = "def f(a):\n    return a if a >= 0 else -a\n"
    report = a.audit_task(Task("t", "f", reference, "assert f(3) == 3\nassert f(-3) == 3"))
    assert report.survived > 0
    assert all("a > 0" not in f.after for f in report.findings)


def test_cli_on_the_example_file(capsys, tmp_path):
    out = tmp_path / "report.json"
    assert main([str(EXAMPLES), "--json", str(out)]) == 1
    verdicts = {t["id"]: t["verdict"] for t in json.loads(out.read_text())["tasks"]}
    assert verdicts == {
        "shop/discount": a.WEAK,
        "shop/discount-fixed": a.CLEAN,
        "shop/no-assert": a.STUB,
    }
    assert "price(100) should be 90" in capsys.readouterr().out


def test_cli_exit_code_is_zero_when_clean():
    assert main([str(EXAMPLES), "--task", "shop/discount-fixed"]) == 0


def test_cli_rejects_an_unknown_task():
    with pytest.raises(SystemExit):
        main([str(EXAMPLES), "--task", "nope"])


def test_loaders(tmp_path):
    prompt = 'def f(a):\n    """Double it.\n    >>> f(2)\n    4\n    >>> f(6)\n    12\n    """\n'
    row = {
        "task_id": "H/0",
        "entry_point": "f",
        "prompt": prompt,
        "canonical_solution": "    return a * 2\n",
        "test": "def check(g):\n    assert g(2) == 4\n    assert g(6) == 12\n",
    }
    path = tmp_path / "h.jsonl.gz"
    with gzip.open(path, "wt") as f:
        f.write(json.dumps(row) + "\n")
    (task,) = load_humaneval(path)
    assert task.examples == (("f(2)", "4"), ("f(6)", "12"))
    assert task.given_lines == 7
    assert a.audit_task(task).verdict == a.EXAMPLES

    code = "def g(x):\r\n\treturn x\r\ndef f(x):\r\n\treturn g(x) + 1"
    path = tmp_path / "m.jsonl"
    path.write_text(json.dumps({"task_id": 3, "code": code, "test_list": ["assert f(1) == 2"]}))
    (task,) = load_mbpp(path)
    assert (task.id, task.entry_point) == ("MBPP/3", "f")
    assert len(load_jsonl(EXAMPLES)) == 3
