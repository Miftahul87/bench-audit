"""Build wrong solutions from a task's own reference solution."""

from __future__ import annotations

import ast
import copy
from collections.abc import Iterator
from dataclasses import dataclass

from .tasks import Task

ORDERINGS = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
SWAPS: dict[type, tuple[type, ...]] = {
    ast.Eq: (ast.NotEq,),
    ast.NotEq: (ast.Eq,),
    ast.In: (ast.NotIn,),
    ast.NotIn: (ast.In,),
    ast.Add: (ast.Sub,),
    ast.Sub: (ast.Add,),
    ast.Mult: (ast.Add,),
    ast.Div: (ast.Mult,),
    ast.FloorDiv: (ast.Mult,),
    ast.Mod: (ast.FloorDiv,),
    ast.And: (ast.Or,),
    ast.Or: (ast.And,),
    **{op: tuple(o for o in ORDERINGS if o is not op) for op in ORDERINGS},
}


@dataclass(frozen=True)
class Probe:
    kind: str  # "stub", "examples" or "mutant"
    source: str
    line: int = 0
    before: str = ""
    after: str = ""


def _edits(node: ast.AST) -> Iterator[tuple[str, int | None, object]]:
    """(field, index, replacement) for every one-step change to this node."""
    if isinstance(node, ast.Compare):
        for i, op in enumerate(node.ops):
            for new in SWAPS.get(type(op), ()):
                yield "ops", i, new()
    elif isinstance(node, ast.BinOp | ast.BoolOp | ast.AugAssign):
        for new in SWAPS.get(type(node.op), ()):
            yield "op", None, new()
    elif isinstance(node, ast.Constant) and type(node.value) is int:
        yield "value", None, node.value + 1
        yield "value", None, node.value - 1
    elif isinstance(node, ast.Constant) and type(node.value) is bool:
        yield "value", None, not node.value
    elif isinstance(node, ast.If | ast.While | ast.IfExp) and not isinstance(
        node.test, ast.Compare | ast.Constant
    ):
        yield "test", None, ast.UnaryOp(ast.Not(), node.test)


def mutants(task: Task) -> list[Probe]:
    """Every distinct solution that is one small edit away from the reference."""
    tree = ast.parse(task.reference)
    original = ast.unparse(tree)
    seen, found = {original}, []
    for position, node in enumerate(ast.walk(tree)):
        if getattr(node, "lineno", 0) <= task.given_lines:
            continue
        for name, index, value in list(_edits(node)):
            changed = copy.deepcopy(tree)
            target = next(n for i, n in enumerate(ast.walk(changed)) if i == position)
            if index is None:
                setattr(target, name, value)
            else:
                getattr(target, name)[index] = value
            source = ast.unparse(ast.fix_missing_locations(changed))
            if source in seen:
                continue
            seen.add(source)
            pairs = zip(original.splitlines(), source.splitlines(), strict=False)
            before, after = next((a, b) for a, b in pairs if a != b)
            found.append(Probe("mutant", source, node.lineno, before.strip(), after.strip()))
    return found


def stub(task: Task) -> Probe:
    """Returns None for every input."""
    return Probe("stub", f"def {task.entry_point}(*args, **kwargs):\n    return None\n")


def memorised(task: Task) -> Probe | None:
    """Knows the prompt's examples and nothing else."""
    if not task.examples:
        return None
    lines = [f"def {task.entry_point}(*args):"]
    for call, expected in task.examples:
        args = ", ".join(ast.unparse(a) for a in ast.parse(call, mode="eval").body.args)
        lines.append(f"    if args == ({args},):\n        return {expected}")
    return Probe("examples", "\n".join([*lines, "    return None"]) + "\n")


def build_probes(task: Task) -> list[Probe]:
    first = [stub(task)] if task.entry_point else []
    examples = memorised(task) if task.entry_point else None
    return [*first, *([examples] if examples else []), *mutants(task)]
