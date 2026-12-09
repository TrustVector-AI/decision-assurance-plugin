"""Null probabilities that still validate, asks and evidence, and null assumption values
listed by intake."""

from __future__ import annotations

import copy

import pytest
import yaml
from pydantic import ValidationError

from schemas import intake, validate
from schemas.decision_record import DecisionRecord

BASE = {
    "decision_id": "probe",
    "as_of": "2026-12-07",
    "question": "Which ask should the sprint serve?",
    "owner": "Owner (proposed)",
    "options": [{"id": "A", "name": "first"}, {"id": "B", "name": "second"}],
    "assumptions": [{
        "id": "A1", "text": "The buyer requires the control", "owner": "AE (proposed)",
        "basis": "heard on a call", "range": ["required", "not required"],
        "who_can_confirm": "buyer contracting officer", "value": None,
    }],
}

UNCERTAINTY = {"id": "U1", "name": "sponsor confirms", "p": None, "basis": "assumption",
               "owner": "o", "who_can_confirm": "w", "evidence_needed": "e"}

TREE = [
    {"id": "D", "type": "decision", "children": ["A", "B"]},
    {"id": "A", "type": "chance", "uncertainty": "U1", "children": ["A_y", "A_n"]},
    {"id": "A_y", "type": "terminal", "payoff_ref": "costs/a.yaml#yes"},
    {"id": "A_n", "type": "terminal", "payoff_ref": "costs/a.yaml#no"},
    {"id": "B", "type": "terminal", "payoff_ref": "costs/b.yaml#base"},
]


def record(**extra) -> dict:
    data = copy.deepcopy(BASE)
    data.update(copy.deepcopy(extra))
    return data


def write(tmp_path, data) -> str:
    path = tmp_path / "decision.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return str(path)


# --- null p ---------------------------------------------------------------------------

def test_a_null_probability_passes_the_schema_but_gives_no_branch_probability():
    model = DecisionRecord.model_validate(record(uncertainties=[UNCERTAINTY], tree=TREE))
    assert model.uncertainty("U1").p is None
    with pytest.raises(ValueError, match="p null"):
        model.branch_probabilities(model.node("A"))


def test_p_must_still_be_written_even_when_null():
    without = {key: value for key, value in UNCERTAINTY.items() if key != "p"}
    with pytest.raises(ValidationError, match="p"):
        DecisionRecord.model_validate(record(uncertainties=[without]))


def test_explicit_probabilities_with_a_null_p_are_refused():
    tree = copy.deepcopy(TREE)
    tree[1]["probabilities"] = [0.4, 0.6]
    with pytest.raises(ValidationError, match="has p null"):
        DecisionRecord.model_validate(record(uncertainties=[UNCERTAINTY], tree=tree))


def test_validate_says_a_record_with_a_null_p_is_well_formed_and_exits_3(tmp_path, capsys):
    path = write(tmp_path, record(uncertainties=[UNCERTAINTY]))
    assert validate.main(["decision", path]) == intake.EXIT_MISSING
    printed = capsys.readouterr().err
    assert printed.startswith("INPUTS MISSING")
    assert "uncertainty U1: p" in printed
    assert validate.SCHEMA_OK in printed


def test_validate_names_schema_problems_besides_the_nulls_and_still_exits_3(tmp_path, capsys):
    path = write(tmp_path, record(uncertainties=[UNCERTAINTY], gates=[{"id": "G1"}]))
    assert validate.main(["decision", path]) == intake.EXIT_MISSING
    printed = capsys.readouterr().err
    assert validate.SCHEMA_HEADING in printed and "gates.0.when" in printed
    assert validate.SCHEMA_OK not in printed


def test_the_loader_still_stops_before_any_math_on_a_null_p(tmp_path):
    from schemas.loader import load_decision_record

    with pytest.raises(intake.MissingInputs):
        load_decision_record(write(tmp_path, record(uncertainties=[UNCERTAINTY])))


# --- asks and evidence ------------------------------------------------------------------

ASK = {"id": "K1", "party": "Prospect 1", "text": "FedRAMP required", "status": "heard",
       "region": "US", "framework": "FedRAMP", "received_via": "call", "deadline": None,
       "assumptions": ["A1"], "evidence": ["E1"]}
EVIDENCE = {"id": "E1", "text": "One synthetic event reached the collector",
            "source": "security engineering", "observed_on": "2026-11-27",
            "limits": None, "supports": ["K1", "A1"]}


def test_asks_and_evidence_validate_and_cross_reference():
    model = DecisionRecord.model_validate(record(asks=[ASK], evidence=[EVIDENCE]))
    assert model.asks[0].status == "heard"
    assert str(model.evidence[0].observed_on) == "2026-11-27"


@pytest.mark.parametrize("status", ["heard", "asked", "written_request", "draft_term", "committed"])
def test_every_ask_status_is_accepted(status):
    DecisionRecord.model_validate(record(asks=[{**ASK, "status": status, "evidence": []}]))


def test_an_unknown_ask_status_is_refused():
    with pytest.raises(ValidationError, match="status"):
        DecisionRecord.model_validate(record(asks=[{**ASK, "status": "promised", "evidence": []}]))


@pytest.mark.parametrize("field, value, message", [
    ("assumptions", ["A9"], "ask K1: assumption A9 is not defined"),
    ("evidence", ["E9"], "ask K1: evidence E9 is not defined"),
])
def test_an_ask_that_names_an_undefined_id_is_refused(field, value, message):
    with pytest.raises(ValidationError, match=message):
        DecisionRecord.model_validate(record(asks=[{**ASK, field: value}], evidence=[EVIDENCE]))


def test_evidence_that_supports_an_undefined_id_is_refused():
    with pytest.raises(ValidationError, match="supports K9"):
        DecisionRecord.model_validate(
            record(asks=[ASK], evidence=[{**EVIDENCE, "supports": ["K9"]}]))


def test_duplicate_ask_ids_are_refused():
    with pytest.raises(ValidationError, match="duplicate ask id"):
        DecisionRecord.model_validate(record(asks=[{**ASK, "evidence": []}] * 2))


# --- intake ---------------------------------------------------------------------------

def test_intake_lists_a_null_assumption_value_as_left_open_without_blocking(tmp_path):
    found = intake.audit(write(tmp_path, record()))
    assert found["complete"] is True and found["nulls"] == 0
    details = [item["detail"] for item in found["left_open"]]
    assert any(d.startswith("value is null, not known yet: The buyer requires") for d in details)
    assert found["nulls_left_open"] == 1


def test_an_absent_assumption_value_is_not_listed(tmp_path):
    data = record()
    del data["assumptions"][0]["value"]
    assert intake.audit(write(tmp_path, data))["left_open"] == []


def test_intake_lists_asks_that_are_not_commitments_and_unstated_fields(tmp_path):
    data = record(asks=[ASK, {**ASK, "id": "K2", "status": "committed", "deadline": "Friday"}],
                  evidence=[EVIDENCE])
    found = intake.audit(write(tmp_path, data))
    by_where = {}
    for item in found["left_open"]:
        by_where.setdefault(item["where"], []).append(item["detail"])
    assert "status heard: not a commitment and not in writing (Prospect 1)" in by_where["ask K1"]
    assert "not stated: deadline" in by_where["ask K1"]
    assert "ask K2" not in by_where
    assert by_where["evidence E1"] == ["not stated: limits"]
    assert found["complete"] is True


# --- intake key lists stay in step with the schema ---------------------------------------

@pytest.mark.parametrize("keys, model", [
    ("UNCERTAINTY_KEYS", "Uncertainty"),
    ("ASSUMPTION_KEYS", "Assumption"),
    ("SERVICE_KEYS", "LeveragedService"),
])
def test_intake_knows_every_field_the_schema_accepts(keys, model):
    from schemas import common, decision_record

    cls = getattr(decision_record, model, None) or getattr(common, model)
    assert set(cls.model_fields) == getattr(intake, keys)


def test_an_uncertainty_linked_to_its_assumption_passes_intake(tmp_path):
    data = record(uncertainties=[{**UNCERTAINTY, "p": 0.3, "assumption": "A1"}])
    data["assumptions"][0].update(range=[0.2, 0.4], value=0.3)
    DecisionRecord.model_validate(data)
    path = write(tmp_path, data)
    found = intake.audit(path)
    assert found["file_problems"] == [] and found["complete"] is True
    assert intake.main([path]) == 0


# --- who_can_confirm is asked for, per scenario ------------------------------------------

def test_an_assumption_with_no_one_to_confirm_it_is_well_formed_but_stops_the_math(tmp_path, capsys):
    from schemas.loader import load_decision_record

    data = record()
    del data["assumptions"][0]["who_can_confirm"]
    data["assumptions"].append({**BASE["assumptions"][0], "id": "A2", "who_can_confirm": None})
    DecisionRecord.model_validate(data)
    path = write(tmp_path, data)
    found = intake.audit(path)
    confirmers = [item for item in found["missing"] if item["kind"] == "confirmer"]
    assert [item["where"] for item in confirmers] == ["assumption A1", "assumption A2"]
    assert all(item["null"] for item in confirmers) and found["counts"]["missing_confirmers"] == 2
    assert found["counts"]["missing_assumptions"] == 0
    with pytest.raises(intake.MissingInputs):
        load_decision_record(path)
    assert validate.main(["decision", path]) == intake.EXIT_MISSING
    printed = capsys.readouterr().err
    assert "Who can confirm, not yet named" in printed and validate.SCHEMA_OK in printed
    assert "2 item(s) need someone named who can confirm them" in printed


def test_an_uncertainty_with_no_one_to_confirm_it_is_listed(tmp_path):
    data = record(uncertainties=[{**UNCERTAINTY, "p": 0.4, "who_can_confirm": None}])
    found = intake.audit(write(tmp_path, data))
    assert [(i["where"], i["kind"]) for i in found["missing"]] == [("uncertainty U1", "confirmer")]


def test_a_cost_model_assumption_with_no_one_to_confirm_it_is_listed():
    model = {"model_id": "A", "discount_rate": "R",
             "assumptions": [{"id": "R", "text": "discount rate", "owner": "CFO", "basis": "policy",
                              "range": [0.05, 0.1], "value": 0.08}]}
    found = intake.audit_model(model, "costs/A.yaml")
    assert [(i["where"], i["kind"], i["option"]) for i in found["missing"]] == [
        ("assumption R", "confirmer", "A")]


def test_the_attachment_example_now_asks_for_its_confirmers_and_is_otherwise_well_formed():
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "examples" / "fernhill" / "decision.yaml"
    found = intake.audit(path)
    assert found["counts"]["missing_confirmers"] == 6
    assert validate.schema_beyond_nulls(path)[-1] == validate.SCHEMA_OK
