"""Schema tests: the valid samples pass and each validator rejects a broken copy."""

import datetime
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from schemas import CostModel, DecisionRecord, Verdict, VerdictLabel, WBS_ELEMENTS
from schemas import export
from schemas.loader import load_cost_model, load_decision_record, load_yaml, resolve_payoff_ref

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "quickstart" / "decision.yaml"
COST_A = ROOT / "examples" / "quickstart" / "costs" / "A.yaml"
COST_B = ROOT / "examples" / "quickstart" / "costs" / "B.yaml"


@pytest.fixture
def decision() -> dict:
    return load_yaml(SAMPLE)


@pytest.fixture
def cost() -> dict:
    return load_yaml(COST_A)


def rejects(model, data: dict, fragment: str) -> None:
    with pytest.raises(ValidationError) as caught:
        model.model_validate(data)
    assert fragment in str(caught.value)


# --- valid samples -----------------------------------------------------------


def test_sample_decision_is_valid():
    record = load_decision_record(SAMPLE)
    assert record.decision_id == "example-sprint"
    assert record.root().id == "D1"
    assert record.branch_probabilities(record.node("A")) == pytest.approx([0.3, 0.7])


def test_sample_cost_models_are_valid():
    a = load_cost_model(COST_A)
    b = load_cost_model(COST_B)
    assert a.discount_rate_value == 0.10
    assert a.horizon_months == 36
    assert {line.wbs for line in a.lines} == set(WBS_ELEMENTS)
    assert b.scenario("base").revenue == "all"


def test_every_sample_payoff_resolves_to_a_cost_model_scenario():
    record = load_decision_record(SAMPLE)
    terminals = [n for n in record.tree if n.type == "terminal"]
    assert len(terminals) == 3
    for node in terminals:
        model, scenario = resolve_payoff_ref(SAMPLE, node.payoff_ref)
        assert model.scenario(scenario).id == scenario


def test_samples_are_marked_example():
    for path in (SAMPLE, COST_A, COST_B):
        assert "EXAMPLE" in path.read_text().splitlines()[0]


# --- decision record validators ---------------------------------------------


def test_rejects_chance_probabilities_that_do_not_sum_to_one(decision):
    decision["uncertainties"][0]["p"] = 0.6
    decision["tree"][1]["probabilities"] = [0.6, 0.5]
    rejects(DecisionRecord, decision, "probabilities sum to 1.1")


def test_accepts_probabilities_within_tolerance(decision):
    decision["tree"][1]["probabilities"] = [0.3, 0.7 + 5e-7]
    DecisionRecord.model_validate(decision)


def test_rejects_probabilities_just_outside_tolerance(decision):
    decision["tree"][1]["probabilities"] = [0.3, 0.7 + 5e-6]
    rejects(DecisionRecord, decision, "probabilities sum to")


def test_rejects_three_children_without_explicit_probabilities(decision):
    decision["tree"][1]["children"].append("A_maybe")
    decision["tree"].append(
        {"id": "A_maybe", "type": "terminal", "payoff_ref": "costs/A.yaml#npv_if_U1"}
    )
    rejects(DecisionRecord, decision, "need an explicit probabilities list")


def test_rejects_first_probability_that_differs_from_uncertainty(decision):
    decision["tree"][1]["probabilities"] = [0.4, 0.6]
    rejects(DecisionRecord, decision, "does not equal uncertainty U1")


def test_rejects_uncertainty_without_basis(decision):
    del decision["uncertainties"][0]["basis"]
    rejects(DecisionRecord, decision, "basis")


def test_rejects_uncertainty_with_malformed_basis(decision):
    decision["uncertainties"][0]["basis"] = "a hunch"
    rejects(DecisionRecord, decision, "basis")


def test_accepts_uncertainty_with_source_basis(decision):
    decision["uncertainties"][0]["basis"] = "source:fedramp-marketplace"
    DecisionRecord.model_validate(decision)


def test_rejects_probability_out_of_range(decision):
    decision["uncertainties"][0]["p"] = 1.2
    rejects(DecisionRecord, decision, "less than or equal to 1")


def test_rejects_child_that_is_not_a_node(decision):
    decision["tree"][1]["children"] = ["A_yes", "missing"]
    rejects(DecisionRecord, decision, "child missing is not defined")


def test_rejects_unknown_uncertainty_on_chance_node(decision):
    decision["tree"][1]["uncertainty"] = "U9"
    rejects(DecisionRecord, decision, "uncertainty U9 is not defined")


def test_rejects_root_children_that_do_not_match_options(decision):
    decision["options"].pop()
    rejects(DecisionRecord, decision, "must match option ids")


def test_rejects_payoff_ref_without_scenario(decision):
    decision["tree"][2]["payoff_ref"] = "costs/A.yaml"
    rejects(DecisionRecord, decision, "payoff_ref")


def test_rejects_unknown_claim_type(decision):
    decision["claims"][0]["type"] = "opinion"
    rejects(DecisionRecord, decision, "claims")


def test_rejects_unknown_key(decision):
    decision["notes"] = "typo field"
    rejects(DecisionRecord, decision, "Extra inputs are not permitted")


def test_rejects_assumption_without_owner(decision):
    del decision["assumptions"][0]["owner"]
    rejects(DecisionRecord, decision, "owner")


def test_claims_only_record_is_valid():
    record = DecisionRecord.model_validate(
        {
            "decision_id": "claims-only",
            "as_of": "2026-12-05",
            "question": "EXAMPLE question",
            "owner": "EXAMPLE Owner",
            "claims": [{"id": "C1", "type": "regulatory", "text": "EXAMPLE claim"}],
        }
    )
    assert record.tree == []


# --- cost model validators ---------------------------------------------------


def test_rejects_line_with_both_anchor_and_assumption(cost):
    cost["lines"][0]["assumption"] = "A-HOSTING"
    rejects(CostModel, cost, "exactly one of anchor or assumption")


def test_rejects_line_with_neither_anchor_nor_assumption(cost):
    del cost["lines"][0]["anchor"]
    rejects(CostModel, cost, "exactly one of anchor or assumption")


def test_rejects_line_pointing_at_undefined_assumption(cost):
    cost["lines"][2]["assumption"] = "A-NOPE"
    rejects(CostModel, cost, "assumption A-NOPE is not defined")


def test_rejects_three_point_estimate_out_of_order(cost):
    cost["lines"][0]["low"] = 500
    rejects(CostModel, cost, "low <= likely <= high")


def test_rejects_unknown_wbs_element(cost):
    cost["lines"][0]["wbs"] = "marketing"
    rejects(CostModel, cost, "wbs")


def test_rejects_missing_discount_rate(cost):
    del cost["discount_rate"]
    rejects(CostModel, cost, "discount_rate")


def test_rejects_discount_rate_assumption_without_value(cost):
    del cost["assumptions"][0]["value"]
    rejects(CostModel, cost, "needs a value between 0 and 1")


def test_rejects_authorization_dependent_revenue_without_authorization_month(cost):
    del cost["authorization_month"]
    del cost["authorization_assumption"]
    rejects(CostModel, cost, "authorization_month is required")


def test_rejects_estimate_class_out_of_range(cost):
    cost["estimate_class"] = 6
    rejects(CostModel, cost, "estimate_class")


def test_rejects_scenario_with_unknown_revenue_id(cost):
    cost["scenarios"][0]["revenue"] = ["R9"]
    rejects(CostModel, cost, "unknown revenue ids")


def test_scalar_ramp_becomes_a_list(cost):
    cost["revenue"][0]["ramp"] = 1
    assert CostModel.model_validate(cost).revenue[0].ramp == [1.0]


def test_rejects_assumption_value_outside_its_range(cost):
    cost["assumptions"][0]["value"] = 0.2
    rejects(CostModel, cost, "outside its range")


# --- verdict rules -----------------------------------------------------------


def evidence(**overrides) -> dict:
    data = {
        "claim_id": "C1",
        "verdict": "Supported",
        "tier": "T2",
        "source_id": "example-source",
        "url": "https://example.gov/page",
        "quote": "EXAMPLE governing text of fewer than twenty-five words.",
        "source_version": "EXAMPLE version label",
        "retrieved_at": "2026-12-05T10:00:00Z",
        "rationale": "EXAMPLE rationale.",
    }
    data.update(overrides)
    return data


def test_supported_verdict_with_full_evidence_is_valid():
    verdict = Verdict.model_validate(evidence())
    assert verdict.verdict is VerdictLabel.SUPPORTED
    assert verdict.retrieved_at.date() == datetime.date(2026, 12, 5)


@pytest.mark.parametrize("label", ["Supported", "Partially supported", "Contradicted", "Outdated"])
@pytest.mark.parametrize("field", ["url", "quote", "source_version", "retrieved_at", "tier"])
def test_evidence_verdicts_need_a_fetched_page(label, field):
    data = evidence(verdict=label)
    data[field] = None
    rejects(Verdict, data, "needs a page fetched in this run")


def test_rejects_quote_longer_than_25_words():
    rejects(Verdict, evidence(quote=" ".join(["word"] * 26)), "limit is 25")


def test_accepts_quote_of_exactly_25_words():
    Verdict.model_validate(evidence(quote=" ".join(["word"] * 25)))


def test_industry_source_cannot_stand_alone():
    rejects(Verdict, evidence(tier="T5"), "cannot stand alone")


def test_unverifiable_needs_no_source():
    verdict = Verdict.model_validate(
        {"claim_id": "C1", "verdict": "Unverifiable", "rationale": "Fetch failed."}
    )
    assert verdict.url is None


def test_recheck_disagreement_forces_disputed():
    rejects(
        Verdict,
        evidence(rechecked=True, recheck_agrees=False),
        "must be Disputed",
    )
    Verdict.model_validate(evidence(verdict="Disputed", rechecked=True, recheck_agrees=False))


def test_disputed_requires_a_disagreeing_recheck():
    rejects(Verdict, evidence(verdict="Disputed"), "Disputed requires a re-check")


def test_recheck_agrees_requires_rechecked():
    rejects(Verdict, evidence(recheck_agrees=True), "rechecked is false")


def test_verdict_enum_has_the_seven_labels():
    assert [v.value for v in VerdictLabel] == [
        "Supported",
        "Partially supported",
        "Contradicted",
        "Outdated",
        "Disputed",
        "Unverifiable",
        "Assumption-owned",
    ]


# --- exported JSON Schema ----------------------------------------------------


def test_exported_json_schema_is_up_to_date():
    assert export.stale() == []


def test_exported_json_schema_is_valid_json():
    for name in export.MODELS:
        schema = json.loads(export.schema_path(name).read_text())
        assert schema["type"] == "object"

