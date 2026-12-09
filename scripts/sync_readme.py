"""Regenerate the sample report in docs/reference.md from the EXAMPLE record. No network access.

    uv run python -m scripts.sync_readme          # rewrite the sample
    uv run python -m scripts.sync_readme --check  # exit 1 if the sample is stale

The sample is summary.md exactly as scripts.decision_tree and scripts.summary write
it for examples/kestrel/, so the README cannot show output the tool no longer
produces. With no arguments it rewrites the sample; `--check` only checks; any other
argument is an error and changes nothing.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from schemas.registry import load_registry
from scripts import decision_tree, summary

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "docs" / "reference.md"
EXAMPLE = ROOT / "examples" / "kestrel" / "decision.yaml"
START = "<!-- sample-summary:start -->"
END = "<!-- sample-summary:end -->"


def sample() -> str:
    with tempfile.TemporaryDirectory() as folder:
        decision_tree.write_reports(decision_tree.run(EXAMPLE, load_registry()), folder)
        text = summary.render(summary.collect(EXAMPLE, folder, load_registry()))
    return "````markdown\n" + text.rstrip("\n") + "\n````"


def current(text: str) -> str | None:
    if START not in text or END not in text:
        return None
    return text.split(START, 1)[1].split(END, 1)[0].strip("\n")


def with_sample(text: str) -> str:
    head, rest = text.split(START, 1)
    tail = rest.split(END, 1)[1]
    return f"{head}{START}\n{sample()}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sync_readme", description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the sample is stale; change nothing")
    check = parser.parse_args(argv).check
    text = README.read_text(encoding="utf-8")
    if check:
        if current(text) != sample():
            print("docs/reference.md sample report is stale: run `uv run python -m scripts.sync_readme`")
            return 1
        return 0
    README.write_text(with_sample(text), encoding="utf-8")
    print("synced: docs/reference.md sample report")
    return 0


if __name__ == "__main__":
    sys.exit(main())
