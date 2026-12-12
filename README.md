# bench-audit

[![CI](https://github.com/Miftahul87/bench-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/Miftahul87/bench-audit/actions/workflows/ci.yml)

Finds coding benchmark tasks whose tests accept wrong solutions. For each one it prints the wrong solution and an input that exposes it.

It needs no model and no API key. It takes the task's own reference solution, makes one small change, and runs the task's own tests. If the tests still pass, it searches for an input where the changed solution and the reference disagree.

## Results

| Benchmark | Tasks | Tasks that accept a wrong solution |
|---|---|---|
| [HumanEval](https://github.com/openai/human-eval) | 164 | **32** (20%) |
| [MBPP](https://github.com/google-research/google-research/tree/master/mbpp) | 974 | **217** (22%) |

For example, HumanEval/31 is `is_prime`. Its tests never ask about 2:

```
HumanEval/31: a one-edit bug passes
  line 20:  if n < 2:
  changed to:  if n <= 2:
  is_prime(2) should be True, got False
  if that input is allowed, add: assert is_prime(2) == True
```

- **HumanEval/34** (`unique`) tests only the example already shown in the prompt, so a solution that memorises that example passes.
- **MBPP/180 and MBPP/493** fail with their own reference solution on my machine (macOS, Python 3.12). The logic is fine: the tests compare floats with `==`, and the last digits differ.

Weak tests in these two benchmarks are not news. [EvalPlus](https://github.com/evalplus/evalplus) showed it in 2023 by adding many more tests. This tool is for checking a new task set before anyone relies on it. The full reports are in [`results/`](results).

## Are the findings real?

I checked them against HumanEval+ and MBPP+, the EvalPlus versions with stronger tests and written input rules. The audit never reads those files.

| Tasks flagged for a one-edit bug | HumanEval | MBPP |
|---|---|---|
| Flagged, and covered by EvalPlus | 31 | 62 |
| EvalPlus inputs also expose a reported bug | 28 | 49 |
| Either that, or a reported input is legal under the EvalPlus rules | 30 (97%) | 51 (82%) |

- **The other 11 MBPP tasks and 1 HumanEval task are probably false alarms.** The tool found an input the task's author may never have meant to allow.
- **Single findings are less reliable than flagged tasks.** The reported input was legal for 74 of 88 findings on HumanEval and 127 of 221 on MBPP. Read the input before adding it as a test.
- **MBPP+ covers 378 of the 974 MBPP tasks.** The other findings have no such check.
- **The check was not blind.** I improved how inputs are generated after reading some of these results.

## Use it

```
pip install git+https://github.com/Miftahul87/bench-audit
bench-audit tasks.jsonl
```

Each line of the file is one task. `tests` is Python that raises when the solution is wrong:

```json
{"id": "shop/discount", "entry_point": "price", "reference": "def price(total): ...", "tests": "assert price(50) == 50"}
```

Optional fields:
- `examples`: `[call, expected]` pairs shown in the prompt
- `given_lines`: how many lines at the top of `reference` come from the prompt, so they are not changed

[`examples/tasks.jsonl`](examples/tasks.jsonl) has three small tasks to try. The exit code is 1 if anything is found, so it can gate a CI job. Use `--json report.json` for the full report, and `--format humaneval` or `--format mbpp` for those files.

> [!WARNING]
> This runs the code in the task file. Each solution gets its own process and a time limit, which contains crashes and hangs but not malicious code. Use a container for tasks you do not trust. It needs `fork`, so macOS or Linux.

## How it works

1. **Reference.** Run it against the tests twice. Failing means a broken task, and two different results mean flaky tests.
2. **Wrong solutions.** Try a function that returns `None`, one that memorises the prompt's examples, and every one-step change to the reference: a swapped operator, a number off by one, a flipped condition.
3. **Counterexample.** For each one that passes, try the inputs the tests use and up to 400 variations of them. Variations keep to what the tests show: number ranges, lengths, sorted lists, balanced brackets, square grids, and arguments that hold a list's length.
4. **Report.** A solution that passes without a counterexample is counted but not reported. It may be a correct rewrite.

| Verdict | Meaning |
|---|---|
| `broken_reference` | The reference fails its own tests |
| `flaky_tests` | The same solution gets different results |
| `too_slow` | The reference ran out of time, so the task was not audited |
| `stub_passes` | A function that returns `None` passes |
| `examples_pass` | Memorising the prompt's examples passes |
| `weak_tests` | A one-edit bug passes |
| `no_defect_found` | None of the above |

## Limits

- `no_defect_found` does not mean the tests are good. Only small bugs are tried, and an argument that has the same value in every test is never varied.
- The reference is taken as correct. If it is wrong, so is the expected value in the report.
- Only Python tasks with one main function are supported.

## Reproduce

```
git clone https://github.com/Miftahul87/bench-audit && cd bench-audit
pip install -e ".[dev]"
python scripts/download.py
bench-audit data/HumanEval.jsonl.gz --format humaneval --json results/humaneval.json
bench-audit data/mbpp.jsonl --format mbpp --json results/mbpp.json
python scripts/validate.py humaneval data/HumanEval.jsonl.gz data/HumanEvalPlus.jsonl.gz results/humaneval.json
python scripts/validate.py mbpp data/mbpp.jsonl data/MbppPlus.jsonl.gz results/mbpp.json
```

Two runs on the same machine gave the same verdict and the same findings for every task. Very slow tasks depend on time limits, so another machine may differ slightly.

The code is under the MIT license. The reports quote single lines from HumanEval (MIT) and MBPP (Google Research); the benchmarks themselves are downloaded, not included.
