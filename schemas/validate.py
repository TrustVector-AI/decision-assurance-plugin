"""Validate a file against one of the schemas. No network access.

    uv run python -m schemas.validate decision path/to/decision.yaml
    uv run python -m schemas.validate cost path/to/costs/A.yaml [--decision path/to/decision.yaml]
    uv run python -m schemas.validate factcheck reports/<id>/factcheck.json
    uv run python -m schemas.validate registry references/source-registry.yaml

Exit codes: 0 valid, 1 invalid or unreadable, 3 inputs left null (each is listed as
Unanchored or Missing and nothing is filled in; for a decision record the listing
ends with the schema check of everything that is not null). Problems are listed one per line.
A cost model that refers to its record's assumptions or uncertainties by id needs
--decision.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from schemas import yamlsafe
from pydantic import ValidationError

from schemas import intake
from schemas.cost_model import CostModel
from schemas.decision_record import DecisionRecord
from schemas.loader import load_cost_model
from schemas.registry import SourceRegistry, load_registry
from schemas.report_checks import report_problems
from schemas.verdict import FactCheckReport

KINDS = {
    "decision": DecisionRecord,
    "cost": CostModel,
    "factcheck": FactCheckReport,
    "registry": SourceRegistry,
}


def load(path: Path) -> object:
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix == ".json" else yamlsafe.load(text)


SCHEMA_OK = "Schema check: well formed apart from the nulls listed above."
SCHEMA_HEADING = "Schema problems besides the nulls:"


def schema_beyond_nulls(path: str | Path, found: dict | None = None) -> list[str]:
    """Schema errors in a decision record, leaving out those intake has already listed:
    a null it listed as Missing or Left open, and a key it reported as made by a cut at
    an unquoted comma. `found` is intake's listing. Any other error is shown, a null
    included, so "well formed" is said only when the listing covers everything."""
    found = found if found is not None else intake.audit(path)
    listed = [tuple(part for part in name.split(".")) for name in found.get("null_paths", [])]
    cut_keys = set(found.get("cut_keys", []))

    def covered(item: dict) -> bool:
        if item.get("input") is not None:
            return False
        loc = tuple(str(part) for part in item["loc"])
        if item["type"] == "extra_forbidden":
            return loc[-1] in cut_keys
        return any(intake._within(name, loc) for name in listed)

    try:
        DecisionRecord.model_validate(load(Path(path)))
    except ValidationError as error:
        rest = [f"  - {'.'.join(str(part) for part in item['loc']) or '(root)'}: {item['msg']}"
                for item in error.errors() if not covered(item)]
        if rest:
            return ["", SCHEMA_HEADING] + rest
    return ["", SCHEMA_OK]


def problems(kind: str, path: str | Path, decision: str | Path | None = None) -> list[str]:
    """Problems in one file. A decision record or cost model is first read for inputs
    left null: those are listed, as Unanchored or Missing, before anything else is
    checked, and nothing is filled in. A cost model that refers to its record's
    assumptions or uncertainties by id is checked with `decision` given."""
    try:
        if kind == "decision":
            found = intake.audit(path)
            if found["nulls"]:
                # The nulls are listed first. The shape is checked too, leaving out any
                # schema error that is only a null, so the reader learns whether
                # anything besides the nulls is wrong. The exit code stays 3.
                return intake.render(found).splitlines() + schema_beyond_nulls(path, found)
        if kind == "cost":
            load_cost_model(path, decision)
            return []
        model = KINDS[kind].model_validate(load(Path(path)))
        if kind == "factcheck":
            # The source a verdict names must be one it may rest on.
            return [item["message"] if item["code"] == "never-cited"
                    else f"{item['where']}: {item['message']}"
                    for item in report_problems(model, load_registry())]
    except ValidationError as error:
        return [
            f"{'.'.join(str(part) for part in item['loc']) or '(root)'}: {item['msg']}"
            for item in error.errors()
        ]
    except intake.MissingInputs as error:
        return str(error).splitlines()
    except (OSError, ValueError, TypeError, AttributeError) as error:
        return [str(error)]
    return []


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    decision = None
    if "--decision" in args:
        at = args.index("--decision")
        if at + 1 >= len(args):
            print("--decision needs the path of the decision record", file=sys.stderr)
            return 1
        decision = args[at + 1]
        del args[at:at + 2]
    if len(args) != 2 or args[0] not in KINDS or (decision and args[0] != "cost"):
        print(f"usage: python -m schemas.validate {{{'|'.join(KINDS)}}} <file> "
              "[--decision <decision record>, with cost]", file=sys.stderr)
        return 1
    found = problems(args[0], args[1], decision)
    if found and found[0].startswith(intake.STOP_LINE):
        print(f"INPUTS MISSING {args[1]}", file=sys.stderr)
        for line in found:
            print(line, file=sys.stderr)
        return intake.EXIT_MISSING
    if found:
        print(f"INVALID {args[1]}: {len(found)} problem(s)", file=sys.stderr)
        for line in found:
            print(f"  - {line}", file=sys.stderr)
        return 1
    print(f"valid {args[0]}: {args[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
