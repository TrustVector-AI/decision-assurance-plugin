"""Load decision records and cost models from YAML files. No network access."""

from __future__ import annotations

from pathlib import Path

from schemas import intake, yamlsafe
from schemas.cost_model import CostModel
from schemas.decision_record import DecisionRecord
from schemas.yamlsafe import MERGE_TAG, DuplicateKeyError, UniqueKeyLoader  # noqa: F401 (re-exported)

def load_yaml(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        try:
            data = yamlsafe.load(handle)
        except DuplicateKeyError as error:
            raise DuplicateKeyError(f"{path}: {error}") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping at the top level")
    return data


def inside_record_folder(record_path: str | Path, relative: str) -> Path:
    """The path of a cost model a record refers to. A reference that is absolute, or that
    resolves outside the folder holding the record, is a ValueError; the file it names
    is not opened."""
    folder = Path(record_path).parent
    target = folder / str(relative)
    if Path(str(relative)).is_absolute() or not target.resolve().is_relative_to(folder.resolve()):
        raise ValueError(
            f"{relative} is outside the record's folder. A cost model must sit in the folder "
            "that holds the decision record, or below it, and be written relative to the "
            "record. The file was not read.")
    return target


def outside_references(raw: dict, record_path: str | Path) -> list[str]:
    """One sentence for every cost_ref or payoff_ref of a record, as read from YAML, that
    points outside the record's folder."""
    problems: list[str] = []

    def check(where: str, reference: object) -> None:
        if isinstance(reference, str):
            try:
                inside_record_folder(record_path, reference)
            except ValueError as error:
                problems.append(f"{where} {error}")

    options, tree = raw.get("options"), raw.get("tree")
    for option in options if isinstance(options, list) else []:
        if isinstance(option, dict):
            check(f"option {option.get('id')}: cost_ref", option.get("cost_ref"))
    for node in tree if isinstance(tree, list) else []:
        if isinstance(node, dict) and isinstance(node.get("payoff_ref"), str):
            check(f"terminal {node.get('id')}: payoff_ref", split_payoff_ref(node["payoff_ref"])[0])
    return problems


def load_decision_record(path: str | Path) -> DecisionRecord:
    """A record with a null in it, or in a cost model it points at, is not validated
    and not computed from: MissingInputs lists every null. Nothing is filled in.
    A record that points at a cost model outside its own folder is not read past that
    point: the reference is reported and the file it names is never opened."""
    raw = load_yaml(path)
    outside = outside_references(raw, path)
    if outside:
        raise ValueError("\n".join(outside))
    found = intake.audit(path)
    if found["nulls"]:
        raise intake.MissingInputs(found)
    return DecisionRecord.model_validate(raw)


def load_cost_model(path: str | Path, record_path: str | Path | None = None) -> CostModel:
    """Read a cost model. Given the decision record it belongs to, the model may refer
    to the record's assumptions and uncertainties by id."""
    raw = load_yaml(path)
    record = load_yaml(record_path) if record_path is not None else None
    found = intake.combine([intake.audit_model(raw, Path(path).name, record)], str(path))
    if found["nulls"]:
        raise intake.MissingInputs(found)
    return CostModel.model_validate(raw, context={"record": record})


def split_payoff_ref(payoff_ref: str) -> tuple[str, str]:
    """'costs/A.yaml#npv_if_U1' -> ('costs/A.yaml', 'npv_if_U1')."""
    path, _, scenario = payoff_ref.partition("#")
    return path, scenario


def resolve_payoff_ref(record_path: str | Path, payoff_ref: str) -> tuple[CostModel, str]:
    """Load the cost model a terminal node points at and confirm the scenario exists."""
    relative, scenario = split_payoff_ref(payoff_ref)
    model_path = inside_record_folder(record_path, relative)
    if not model_path.is_file():
        raise FileNotFoundError(f"payoff_ref {payoff_ref}: {model_path} does not exist")
    model = load_cost_model(model_path, record_path)
    try:
        model.scenario(scenario)
    except KeyError:
        raise ValueError(
            f"payoff_ref {payoff_ref}: scenario '{scenario}' is not defined in {relative}"
        ) from None
    return model, scenario
