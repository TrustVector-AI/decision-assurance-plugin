"""Copy references/guardrails.md, word for word, into every SKILL.md and docs/reference.md.
No network access. With no arguments it rewrites the blocks; `--check` only checks; any
other argument is an error and changes nothing.

    uv run python -m scripts.sync_guardrails          # rewrite the blocks
    uv run python -m scripts.sync_guardrails --check  # exit 1 if any block differs

The block sits between the two marker comments in each file.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "references" / "guardrails.md"
START = "<!-- guardrails:start -->"
END = "<!-- guardrails:end -->"


def skill_files() -> list[Path]:
    return sorted((ROOT / "skills").glob("*/SKILL.md"))


def target_files() -> list[Path]:
    """Every file that carries the block: the skills, and the reference manual."""
    reference = ROOT / "docs" / "reference.md"
    return skill_files() + ([reference] if reference.is_file() else [])


def block() -> str:
    return SOURCE.read_text(encoding="utf-8").strip("\n")


def current_block(text: str) -> str | None:
    if START not in text or END not in text:
        return None
    return text.split(START, 1)[1].split(END, 1)[0].strip("\n")


def with_block(text: str) -> str:
    head, rest = text.split(START, 1)
    tail = rest.split(END, 1)[1]
    return f"{head}{START}\n{block()}\n{END}{tail}"


def out_of_sync() -> list[Path]:
    return [p for p in target_files() if current_block(p.read_text(encoding="utf-8")) != block()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sync_guardrails", description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if any block differs; change nothing")
    if parser.parse_args(argv).check:
        stale = out_of_sync()
        for path in stale:
            print(f"guardrails differ or are missing: {path.relative_to(ROOT)}")
        return 1 if stale else 0
    for path in target_files():
        text = path.read_text(encoding="utf-8")
        if current_block(text) is None:
            print(f"skipped (no markers): {path.relative_to(ROOT)}")
            continue
        path.write_text(with_block(text), encoding="utf-8")
        print(f"synced: {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
