from bench_audit.probes import build_probes, memorised, mutants
from bench_audit.tasks import Task, doctest_examples


def task(reference, **extra):
    return Task("t", "f", reference, "", **extra)


def test_each_mutant_is_one_distinct_edit():
    found = mutants(task("def f(a, b):\n    return a < b\n"))
    assert {m.after for m in found} == {"return a <= b", "return a > b", "return a >= b"}
    assert {m.line for m in found} == {2}


def test_the_original_is_never_a_mutant():
    source = "def f(n):\n    return n * 2 + 1\n"
    assert all(m.before != m.after for m in mutants(task(source)))


def test_line_numbers_are_those_of_the_original_file():
    source = "def f(a):\n    # a comment\n\n    return a + 1\n"
    assert {m.line for m in mutants(task(source))} == {4}


def test_code_given_in_the_prompt_is_not_mutated():
    source = "def helper(a):\n    return a + 1\ndef f(a):\n    return a - 1\n"
    assert {m.line for m in mutants(task(source, given_lines=3))} == {4}


def test_memorised_solution_knows_only_the_examples():
    probe = memorised(task("", examples=(("f(2)", "4"), ("f([1], 'x')", "None"))))
    space = {}
    exec(probe.source, space)
    assert space["f"](2) == 4
    assert space["f"](3) is None


def test_no_examples_probe_without_examples():
    kinds = [p.kind for p in build_probes(task("def f(a):\n    return a\n"))]
    assert kinds == ["stub"]


def test_doctest_examples_skip_anything_that_is_not_a_literal():
    text = """
    >>> f(1, 2)
    3
    >>> f(x)
    4
    >>> g(1)
    5
    >>> f(6)
    """
    assert doctest_examples(text, "f") == (("f(1, 2)", "3"),)
