"""Child process that runs one task's code. Started by runner.py, never imported by it.

Every solution runs in its own fork with a time limit, so a hang, a crash or a
call to exit() is recorded as a failure and cannot reach the next solution. This
contains accidents. It is not a security sandbox.
"""

import copy
import itertools
import json
import math
import os
import random
import re
import resource
import signal
import sys
import time

CALL_LIMIT = 0.5  # CPU seconds for one call while looking for a counterexample
MAX_SLOW_CALLS = 10  # give up on a search when the reference itself is this slow this often
HANG_FACTOR = 20  # a probe only "never returns" if the reference was this much faster


class Timeout(BaseException):
    """Not an Exception, so a solution's own except clause cannot swallow it."""


class CallTimeout(BaseException):
    """One call ran too long. Separate, so it is not confused with the whole run's limit."""


def _alarm(signum, frame):
    raise Timeout


def _call_alarm(signum, frame):
    raise CallTimeout


def forked(function, limit):
    """Run function in a fork and return its JSON result, or None if it never finished."""
    read, write = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(read)
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        cpu = math.ceil(limit) + 1
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        signal.signal(signal.SIGALRM, _alarm)
        signal.signal(signal.SIGVTALRM, _call_alarm)
        signal.setitimer(signal.ITIMER_REAL, limit)
        try:
            result = json.dumps(function())
        except Timeout:
            result = json.dumps({"status": "timeout"})
        except BaseException as error:
            kind = "failed" if isinstance(error, AssertionError) else "error"
            result = json.dumps({"status": kind, "detail": type(error).__name__})
        signal.setitimer(signal.ITIMER_REAL, 0)
        with os.fdopen(write, "w") as pipe:
            pipe.write(result)
        os._exit(0)
    os.close(write)
    with os.fdopen(read) as pipe:
        text = pipe.read()
    os.waitpid(pid, 0)
    return json.loads(text) if text else None


def load(source):
    namespace = {"__name__": "solution"}
    exec(compile(source, "<solution>", "exec"), namespace)
    return namespace


def run_tests(source, tests):
    random.seed(0)
    namespace = load(source)
    exec(compile(tests, "<tests>", "exec"), namespace)
    return {"status": "passed"}


def record_inputs(source, tests, entry_point):
    """Arguments of every outermost call the tests make to the entry point."""
    namespace, calls, depth = load(source), [], [0]
    function = namespace[entry_point]

    def recorder(*args, **kwargs):
        if depth[0] == 0 and not kwargs:
            calls.append(copy.deepcopy(args))
        depth[0] += 1
        try:
            return function(*args, **kwargs)
        finally:
            depth[0] -= 1

    namespace[entry_point] = recorder
    exec(compile(tests, "<tests>", "exec"), namespace)
    unique = {repr(c): c for c in calls}
    return list(unique.values())


def balanced(text):
    """Whether every bracket in the text is closed in order."""
    pairs, stack = {")": "(", "]": "[", "}": "{", ">": "<"}, []
    for c in text:
        if c in pairs.values():
            stack.append(c)
        elif c in pairs and (not stack or stack.pop() != pairs[c]):
            return False
    return not stack


def grid_shape(value):
    """2 for a square list of rows, 1 for a rectangular one, 0 for anything else."""
    if not isinstance(value, (list, tuple)) or not value:
        return 0
    if not all(isinstance(row, (list, tuple)) for row in value):
        return 0
    widths = {len(row) for row in value}
    return 0 if len(widths) > 1 else 2 if widths == {len(value)} else 1


class Shape:
    """What the tests show about one argument. New values stay inside it.

    A benchmark rarely writes down which inputs are legal. Staying close to the
    inputs its authors used keeps the search from "finding" bugs on illegal ones.
    """

    def __init__(self, values):
        self.values = values
        flat = [x for v in values for x in self._leaves(v)]
        numbers = [x for x in flat if type(x) in (int, float)]
        self.low = min(numbers, default=0)
        self.high = max(numbers, default=0)
        self.alphabet = sorted({c for x in flat if isinstance(x, str) for c in x})
        sized = [v for v in values if isinstance(v, (list, tuple, str))]
        self.shortest = min(map(len, sized), default=0)
        self.longest = max(map(len, sized), default=0)
        texts = [x for x in flat if isinstance(x, str)]
        self.balanced = any(set(x) & set("([{<") for x in texts) and all(map(balanced, texts))
        self.grid = min(map(grid_shape, values), default=0)
        lists = [v for v in values if isinstance(v, (list, tuple)) and len(v) > 1]
        self.ordered = bool(lists) and all(self._is_sorted(v) for v in lists)
        self.distinct = bool(lists) and all(len({repr(x) for x in v}) == len(v) for v in lists)

    @classmethod
    def _leaves(cls, value):
        if isinstance(value, (list, tuple, set)):
            for item in value:
                yield from cls._leaves(item)
        elif isinstance(value, dict):
            for key, item in value.items():
                yield from cls._leaves(key)
                yield from cls._leaves(item)
        else:
            yield value

    @staticmethod
    def _is_sorted(value):
        try:
            return all(a <= b for a, b in itertools.pairwise(value))
        except TypeError:
            return False

    def vary(self, value, rng):
        new = self._vary(value, rng)
        if isinstance(value, (list, tuple, str)) and not self.shortest <= len(new) <= self.longest:
            return value
        if self.balanced and isinstance(new, str) and not balanced(new):
            return value
        if grid_shape(new) < self.grid:
            return value
        if isinstance(value, (list, tuple)):
            if self.ordered:
                try:
                    new = type(value)(sorted(new))
                except TypeError:
                    return value
            if self.distinct and len({repr(x) for x in new}) != len(new):
                return value
        return new

    def _vary(self, value, rng):
        if type(value) is bool:
            return rng.random() < 0.5
        if type(value) is int:
            near = value + rng.choice((-2, -1, 1, 2))
            new = near if rng.random() < 0.6 else rng.randint(int(self.low), int(self.high))
            return min(max(new, math.ceil(self.low)), math.floor(self.high))
        if type(value) is float:
            new = value + rng.choice((-1, -0.5, 0.5, 1))
            return min(max(new, self.low), self.high)
        if isinstance(value, str) and self.alphabet:
            return "".join(self._vary_sequence(list(value), rng, lambda: rng.choice(self.alphabet)))
        if isinstance(value, (list, tuple)) and value:
            items = self._vary_sequence(list(value), rng, None)
            return type(value)(items)
        return value

    def _vary_sequence(self, items, rng, fresh):
        for _ in range(rng.randint(1, 3)):
            move = rng.choice(("change", "drop", "repeat", "swap"))
            if not items:
                break
            i, j = rng.randrange(len(items)), rng.randrange(len(items))
            if move == "change":
                items[i] = fresh() if fresh else self._vary(items[i], rng)
            elif move == "drop":
                del items[i]
            elif move == "repeat":
                items.insert(j, items[i])
            else:
                items[i], items[j] = items[j], items[i]
        return items


def length_links(calls):
    """Pairs (i, j) where argument i is the length of argument j in every call."""
    places = range(len(calls[0]))
    return [
        (i, j)
        for i in places
        for j in places
        if all(
            type(c[i]) is int and isinstance(c[j], (list, tuple, str)) and c[i] == len(c[j])
            for c in calls
        )
    ]


def candidate_inputs(calls, count):
    """The tests' own inputs, then seeded variations of them."""
    rng = random.Random(0)
    seen = {repr(c) for c in calls}
    result = list(calls)
    arity = {len(c) for c in calls}
    if len(arity) != 1 or not calls[0]:
        return result
    links = length_links(calls)
    shapes = [Shape([c[i] for c in calls]) for i in range(len(calls[0]))]
    for _ in range(count * 5):
        if len(result) >= count + len(calls):
            break
        base = list(rng.choice(calls))
        for i in rng.sample(range(len(base)), rng.randint(1, len(base))):
            base[i] = shapes[i].vary(copy.deepcopy(base[i]), rng)
        for i, j in links:
            base[i] = len(base[j])
        if repr(base) not in seen and repr(tuple(base)) not in seen:
            seen.add(repr(tuple(base)))
            result.append(tuple(base))
    return result


def same(a, b):
    """Equality as a test would see it, with a tolerance for floats."""
    if (
        isinstance(a, float)
        and isinstance(b, (int, float))
        or isinstance(b, float)
        and isinstance(a, int)
    ):
        return a == b or (a != a and b != b) or math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)
    if isinstance(a, (list, tuple)) and type(a) is type(b):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return bool(a == b)


def call(function, args):
    """("returned", value), ("raised", name) or ("hung", None)."""
    signal.setitimer(signal.ITIMER_VIRTUAL, CALL_LIMIT)
    try:
        return "returned", function(*copy.deepcopy(args))
    except CallTimeout:
        return "hung", None
    except Exception as error:
        return "raised", type(error).__name__
    finally:
        signal.setitimer(signal.ITIMER_VIRTUAL, 0)


OPAQUE = re.compile(r"<[\w.]+ object|<function|<generator")


def show(value):
    """repr without memory addresses, so two runs give the same report."""
    return re.sub(r" at 0x[0-9a-f]+", "", repr(value))


def find_witness(reference, probe, entry_point, inputs):
    """The first input on which the probe is wrong and the reference is repeatable."""
    good, bad = load(reference)[entry_point], load(probe)[entry_point]
    slow_calls = 0
    for args in inputs:
        started = time.process_time()
        outcome, expected = call(good, args)
        slow = (time.process_time() - started) * HANG_FACTOR > CALL_LIMIT
        slow_calls += outcome == "hung"
        if slow_calls >= MAX_SLOW_CALLS:
            return {"status": "timeout"}
        if outcome != "returned" or OPAQUE.search(repr(expected)):
            continue
        again, repeated = call(good, args)
        if again != "returned" or not same(expected, repeated):
            continue
        outcome, actual = call(bad, args)
        if outcome == "returned" and same(expected, actual):
            continue
        if outcome == "hung" and slow:
            continue
        shown = {"returned": show(actual), "raised": f"raises {actual}", "hung": "never returns"}
        return {
            "status": "found",
            "call": f"{entry_point}({', '.join(map(show, args))})",
            "expected": show(expected),
            "actual": shown[outcome],
        }
    return {"status": "none"}


def main():
    job = json.load(sys.stdin)
    reference, tests, entry = job["reference"], job["tests"], job["entry_point"]
    crashed = {"status": "error", "detail": "process died"}
    results, seconds = [], 0.0
    for _ in range(2):
        started = time.monotonic()
        result = forked(lambda: run_tests(reference, tests), job["reference_limit"])
        results.append(result or crashed)
        seconds = max(seconds, time.monotonic() - started)
    out = {"reference": results, "probes": [], "witnesses": {}, "unfinished": 0}
    if any(r["status"] != "passed" for r in results):
        json.dump(out, sys.stdout)
        return
    # Relative to the reference, so a busy machine does not turn slow into wrong.
    limit = max(job["limit"], 4 * seconds)
    out["probes"] = [
        forked(lambda p=p: run_tests(p, tests), limit) or crashed for p in job["probes"]
    ]
    survivors = [i for i, r in enumerate(out["probes"]) if r["status"] == "passed"]
    if entry:
        for i in survivors:

            def search(probe=job["probes"][i]):
                inputs = candidate_inputs(record_inputs(reference, tests, entry), job["inputs"])
                return find_witness(reference, probe, entry, inputs)

            found = forked(search, job["search_limit"])
            if found and found["status"] == "found":
                out["witnesses"][str(i)] = found
            elif not found or found["status"] == "timeout":
                out["unfinished"] += 1
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    sys.setrecursionlimit(5000)
    main()
