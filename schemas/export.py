"""Export JSON Schema for the models.

    uv run python -m schemas.export          # write schemas/json/*.schema.json
    uv run python -m schemas.export --check  # exit 1 if the files are out of date

With no arguments it writes the files; `--check` only checks; any other argument is an
error and changes nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from schemas.cost_model import CostModel
from schemas.decision_record import DecisionRecord
from schemas.registry import SourceRegistry
from schemas.verdict import FactCheckReport, Verdict

JSON_DIR = Path(__file__).resolve().parent / "json"

MODELS = {
    "decision_record": DecisionRecord,
    "cost_model": CostModel,
    "verdict": Verdict,
    "factcheck_report": FactCheckReport,
    "source_registry": SourceRegistry,
}


def render(name: str) -> str:
    schema = MODELS[name].model_json_schema()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def schema_path(name: str) -> Path:
    return JSON_DIR / f"{name}.schema.json"


def stale() -> list[str]:
    return [
        name
        for name in MODELS
        if not schema_path(name).is_file() or schema_path(name).read_text() != render(name)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="export", description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if any schema is out of date; change nothing")
    if parser.parse_args(argv).check:
        out_of_date = stale()
        for name in out_of_date:
            print(f"out of date: {schema_path(name)}")
        return 1 if out_of_date else 0
    JSON_DIR.mkdir(exist_ok=True)
    for name in MODELS:
        schema_path(name).write_text(render(name))
        print(f"wrote {schema_path(name)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
