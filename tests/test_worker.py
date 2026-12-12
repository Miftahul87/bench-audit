import random

import pytest

from bench_audit import worker
from bench_audit.worker import Shape, candidate_inputs, find_witness, forked, run_tests, same


def witness(good, bad, inputs):
    """Searches run in a fork because that is where the timers are installed."""
    return forked(lambda: find_witness(good, bad, "f", inputs), 20)


def variations(values, count=300):
    shape, rng = Shape(values), random.Random(1)
    return [shape.vary(rng.choice(values), rng) for _ in range(count)]


@pytest.mark.parametrize(
    "source, status",
    [
        ("def f(): return 1", "passed"),
        ("def f(): return 2", "failed"),
        ("def f(): raise KeyError", "error"),
        ("def f():\n  while True: pass", "timeout"),
        ("import sys\ndef f(): sys.exit(0)", "error"),
    ],
)
def test_outcomes(source, status):
    assert forked(lambda: run_tests(source, "assert f() == 1"), 1)["status"] == status


def test_a_solution_that_kills_its_process_is_not_a_pass():
    source = "import os\ndef f(): os._exit(0)"
    assert forked(lambda: run_tests(source, "assert f() == 1"), 1) is None


def test_witness_is_the_first_input_that_differs():
    found = witness("def f(a): return a", "def f(a): return min(a, 5)", [(1,), (7,), (9,)])
    assert (found["call"], found["expected"], found["actual"]) == ("f(7)", "7", "5")


def test_equivalent_code_has_no_witness():
    inputs = [(i,) for i in range(50)]
    found = witness("def f(a): return a + a", "def f(a): return 2 * a", inputs)
    assert found == {"status": "none"}


def test_inputs_the_reference_rejects_are_not_used():
    found = witness("def f(a): return 1 // a", "def f(a): return 7", [(0,)])
    assert found == {"status": "none"}


def test_an_unrepeatable_reference_gives_no_witness():
    good = "import random\ndef f(a): return random.random()"
    assert witness(good, "def f(a): return 2", [(1,)]) == {"status": "none"}


def test_a_hang_counts_only_when_the_reference_is_fast():
    hang = "def f(a):\n    while True: pass"
    assert witness("def f(a): return a", hang, [(1,)])["actual"] == "never returns"
    slow = (
        "import time\ndef f(a):\n    end = time.process_time() + 0.1\n"
        "    while time.process_time() < end: pass\n    return a"
    )
    assert witness(slow, hang, [(1,)]) == {"status": "none"}


def test_the_whole_search_has_a_limit():
    hang = "def f(a):\n    while True: pass"
    inputs = [(i,) for i in range(1000)]
    assert forked(lambda: find_witness(hang, hang, "f", inputs), 1) == {"status": "timeout"}


def test_same_tolerates_float_noise_and_nothing_else():
    assert same([0.1 + 0.2], [0.3])
    assert same({"a": 1}, {"a": 1})
    assert not same(1.0, 1.1)
    assert not same([1], (1,))
    assert not same([1], [1, 1])


def test_numbers_stay_in_the_range_the_tests_use():
    assert all(3 <= v <= 9 for v in variations([3, 9]))


def test_sorted_and_distinct_lists_stay_that_way():
    values = [[1, 4, 9], [2, 3], [1, 5, 7, 8]]
    for v in variations(values):
        assert v == sorted(set(v))
        assert 2 <= len(v) <= 4


def test_brackets_stay_balanced():
    assert all(worker.balanced(v) for v in variations(["(())", "()()()"]))


def test_square_grids_stay_square():
    values = [[[1, 2], [3, 4]], [[1, 2, 3], [4, 5, 6], [7, 8, 9]]]
    assert all(worker.grid_shape(v) == 2 for v in variations(values))


def test_length_arguments_follow_the_list():
    calls = [([1, 2, 3], 3), ([4, 5], 2)]
    varied = candidate_inputs(calls, 100)
    assert len(varied) > 10
    assert all(n == len(items) for items, n in varied)


def test_inputs_are_repeatable():
    calls = [([1, 2, 3], "ab"), ([4, 5], "ba")]
    assert candidate_inputs(calls, 50) == candidate_inputs(calls, 50)


def test_reports_hold_no_memory_addresses():
    assert "0x" not in worker.show([object()])
