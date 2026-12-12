"""Download the benchmark files used in the README into data/ and check their hashes."""

import hashlib
import urllib.request
from pathlib import Path

PLUS = "https://github.com/evalplus"
FILES = {
    "HumanEval.jsonl.gz": (
        "https://raw.githubusercontent.com/openai/human-eval/master/data/HumanEval.jsonl.gz",
        "b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef",
    ),
    "mbpp.jsonl": (
        "https://raw.githubusercontent.com/google-research/google-research/master/mbpp/mbpp.jsonl",
        "ccf64ceae9c5403bf50a044cb6d505bfd2a2963ee58338ba268fd65beab92a9f",
    ),
    "HumanEvalPlus.jsonl.gz": (
        f"{PLUS}/humanevalplus_release/releases/download/v0.1.10/HumanEvalPlus.jsonl.gz",
        "272720b90ac375502c8ed23cd791c2a93dfb22a911641a494da74a426c09f101",
    ),
    "MbppPlus.jsonl.gz": (
        f"{PLUS}/mbppplus_release/releases/download/v0.2.0/MbppPlus.jsonl.gz",
        "af43697e8791c4c149bdfd6b489d8b5412507551ac20e28a439f650b8225db63",
    ),
}


def main() -> None:
    folder = Path("data")
    folder.mkdir(exist_ok=True)
    for name, (url, expected) in FILES.items():
        path = folder / name
        if not path.exists():
            with urllib.request.urlopen(url) as response:
                path.write_bytes(response.read())
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise SystemExit(f"{path}: sha256 is {actual}, expected {expected}")
        print(f"{path} ok")


if __name__ == "__main__":
    main()
