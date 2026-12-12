"""Load benchmark tasks into one shape."""

from __future__ import annotations

import ast
import gzip
import json
import warnings
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

# Old benchmark code is full of escapes like "\w" that newer Pythons warn about.
warnings.filterwarnings("ignore", category=SyntaxWarning)


@dataclass(frozen=True)
class Task:
    """A coding task whose tests are Python source.

    ``tests`` runs in the namespace left by the solution and raises if it is wrong.
    ``examples`` are (call, expected) source pairs shown to the model in the prompt.
    The first ``given_lines`` lines of the reference come from the prompt. Nobody is
    asked to write them, so they are never mutated.
    """

    id: str
    entry_point: str
    reference: str
    tests: str
    examples: tuple[tuple[str, str], ...] = ()
    given_lines: int = 0


def _rows(path: Path) -> Iterator[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def doctest_examples(source: str, entry_point: str) -> tuple[tuple[str, str], ...]:
    """Find ``>>> entry_point(...)`` examples followed by a literal result."""
    found = []
    lines = [line.strip() for line in source.splitlines()]
    for line, following in zip(lines, lines[1:], strict=False):
        if not line.startswith(">>>"):
            continue
        call = line[3:].strip()
        try:
            node = ast.parse(call, mode="eval").body
            ast.literal_eval(following)
            for arg in node.args:
                ast.literal_eval(arg)
        except (SyntaxError, ValueError, AttributeError):
            continue
        is_entry = isinstance(node.func, ast.Name) and node.func.id == entry_point
        if is_entry and not node.keywords:
            found.append((call, following))
    return tuple(found)


def load_humaneval(path: Path) -> list[Task]:
    return [
        Task(
            id=row["task_id"],
            entry_point=row["entry_point"],
            reference=row["prompt"] + row["canonical_solution"],
            tests=f"{row['test']}\ncheck({row['entry_point']})\n",
            examples=doctest_examples(row["prompt"], row["entry_point"]),
            given_lines=row["prompt"].count("\n"),
        )
        for row in _rows(path)
    ]


def _called_function(tests: str, defined: set[str]) -> str:
    """The first function the tests call that the solution defines."""
    names = [
        node.func.id
        for node in ast.walk(ast.parse(tests))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]
    return next((n for n in names if n in defined), "")


def load_mbpp(path: Path) -> list[Task]:
    tasks = []
    for row in _rows(path):
        code = row["code"].replace("\r\n", "\n").expandtabs(4)
        tests = "\n".join([row.get("test_setup_code", ""), *row["test_list"]]).replace("\r\n", "\n")
        defined = {n.name for n in ast.walk(ast.parse(code)) if isinstance(n, ast.FunctionDef)}
        tasks.append(Task(f"MBPP/{row['task_id']}", _called_function(tests, defined), code, tests))
    return tasks


def load_jsonl(path: Path) -> list[Task]:
    """Generic format: id, entry_point, reference, tests, and optional examples."""
    return [
        Task(
            id=row["id"],
            entry_point=row["entry_point"],
            reference=row["reference"],
            tests=row["tests"],
            examples=tuple((c, e) for c, e in row.get("examples", [])),
            given_lines=row.get("given_lines", 0),
        )
        for row in _rows(path)
    ]


LOADERS: dict[str, Callable[[Path], list[Task]]] = {
    "humaneval": load_humaneval,
    "mbpp": load_mbpp,
    "jsonl": load_jsonl,
}
