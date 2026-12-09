"""Tests that close gaps found by mutation testing the decision tree, the decision record
and the one-page summary (QA review, 2026-12-05).

Each test names what would go wrong if the line it guards were changed. The comment
above each test gives the ids of the mutations it kills. Expected values are written by
hand, not computed by the code under test; the working is in each docstring or comment.

Covers schemas/decision_record.py, scripts/decision_tree.py and scripts/summary.py.

Every record and cost model here is an invented EXAMPLE. A cost model built by
`flat_cost` has one one-time line in month 1 and a discount rate of 0, so a terminal
that costs c has NPV -c at P50 and at P80.

Nothing here writes outside pytest's tmp_path: every command-line call runs with tmp_path
as the working directory and names its own record there, and its registry and reports
folder too unless the test is about leaving one of them out.
"""

import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas.cost_model import CostModel
from schemas.decision_record import DecisionRecord, RecordProblems
from schemas.loader import load_decision_record
from schemas.registry import SourceRegistry
from scripts import decision_tree as dt
from scripts import summary


# ---------------------------------------------------------------- helpers


def unc(uid: str, p: float, basis: str = "assumption") -> dict:
    return {"id": uid, "name": f"EXAMPLE {uid}", "p": p, "basis": basis, "owner": "EXAMPLE",
            "who_can_confirm": f"EXAMPLE confirmer {uid}",
            "evidence_needed": f"EXAMPLE evidence {uid}"}


def T(tid: str, ref: str | None = None) -> dict:
    return {"id": tid, "type": "terminal", "payoff_ref": ref or f"costs/{tid}.yaml#base"}


def C(cid: str, uncertainty: str, children: list[str], probabilities=None) -> dict:
    node = {"id": cid, "type": "chance", "uncertainty": uncertainty, "children": children}
    if probabilities is not None:
        node["probabilities"] = probabilities
    return node


def D(did: str, children: list[str]) -> dict:
    return {"id": did, "type": "decision", "children": children}


GATE = {"id": "G1", "when": "EXAMPLE review", "owner": "EXAMPLE Owner",
        "proceed_if": ["EXAMPLE signed letter received by 2027-01-01"]}


def record_dict(options: list[str], uncertainties: list[dict], tree: list[dict],
                **extra) -> dict:
    data = {
        "decision_id": "example-case", "as_of": "2026-12-05",
        "question": "EXAMPLE question", "owner": "EXAMPLE",
        "options": [{"id": o, "name": f"EXAMPLE option {o}"} for o in options],
        "uncertainties": uncertainties, "tree": tree, "gates": [GATE],
    }
    data.update(extra)
    return data


def record(options, uncertainties, tree, **extra) -> DecisionRecord:
    return DecisionRecord.model_validate(record_dict(options, uncertainties, tree, **extra))


def problems_of(data: dict) -> list[str]:
    """The plain sentences a record is refused with."""
    with pytest.raises(ValidationError) as caught:
        DecisionRecord.model_validate(data)
    cause = caught.value.errors()[0]["ctx"]["error"]
    assert isinstance(cause, RecordProblems)
    return cause.problems


def levels(p50: dict, p80: dict | None = None) -> dict:
    return {"p50": p50, "p80": p80 or p50}


def flat_cost(model_id: str, cost, **extra) -> dict:
    """A cost model with one one-time line in month 1 and a discount rate of 0.

    `cost` is one number c (NPV -c at both levels) or (low, likely, high), for which
    P50 cost = (low + 4 * likely + high) / 6 and P80 cost = P50 + 0.8416 * (high - low) / 6.
    """
    low, likely, high = cost if isinstance(cost, tuple) else (cost, cost, cost)
    data = {
        "model_id": model_id, "currency": "USD", "horizon_years": 1, "estimate_class": 5,
        "discount_rate": "DR",
        "lines": [{"id": "L1", "wbs": "opportunity_cost", "low": low, "likely": likely,
                   "high": high, "unit": "USD", "timing": "one_time", "start_month": 1,
                   "assumption": "A1"}],
        "assumptions": [
            {"id": "DR", "text": "EXAMPLE", "owner": "EXAMPLE", "basis": "EXAMPLE",
             "range": [0, 0.5], "who_can_confirm": "EXAMPLE", "value": 0},
            {"id": "A1", "text": "EXAMPLE", "owner": "EXAMPLE", "basis": "EXAMPLE",
             "range": [0, 1e12], "who_can_confirm": "EXAMPLE"},
        ],
    }
    data.update(extra)
    return data


def write_case(folder: Path, options, uncertainties, tree, costs: dict, **extra) -> Path:
    """Write <folder>/decision.yaml and <folder>/costs/<name>.yaml; return the record's path."""
    (folder / "costs").mkdir(parents=True, exist_ok=True)
    for name, cost in costs.items():
        model = cost if isinstance(cost, dict) else flat_cost(name, cost)
        (folder / "costs" / f"{name}.yaml").write_text(yaml.safe_dump(model, sort_keys=False))
    path = folder / "decision.yaml"
    path.write_text(yaml.safe_dump(record_dict(options, uncertainties, tree, **extra),
                                   sort_keys=False))
    return path


def registry_of(*ids: str, tier: str = "T2") -> SourceRegistry:
    return SourceRegistry.model_validate({
        "generated": "2026-12-05",
        "entries": [{"id": i, "title": "EXAMPLE source", "tier": tier,
                     "url": f"https://example.gov/{i}", "topics": ["example"],
                     "last_verified": "2026-12-05"} for i in ids],
    })


# ---------------------------------------------------------------- schemas/decision_record.py


def one_chance(probabilities=None, p: float = 0.3) -> dict:
    """A is a sure thing; B depends on U1."""
    return record_dict(
        ["A", "B"], [unc("U1", p)],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["By", "Bn"], probabilities), T("By"),
         T("Bn")],
    )


# mutant D02
def test_probabilities_that_sum_to_less_than_one_are_refused():
    # 0.3 + 0.6 = 0.9
    assert problems_of(one_chance([0.3, 0.6])) == [
        "chance node B: probabilities sum to 0.9, not 1"]


# mutant D11
def test_three_probabilities_for_two_children_are_refused():
    assert problems_of(one_chance([0.3, 0.3, 0.4])) == [
        "chance node B: 3 probabilities for 2 children"]


# mutant D09
def test_a_tree_whose_root_is_a_chance_node_is_refused():
    data = record_dict(["x", "y"], [unc("U1", 0.3)], [C("R", "U1", ["x", "y"]), T("x"), T("y")])
    assert problems_of(data) == ["root node R must be a decision node"]


# mutant DR10
def test_a_node_with_two_parents_is_refused():
    data = record_dict(
        ["A", "B"], [unc("U1", 0.3)],
        [D("D1", ["A", "B"]), C("A", "U1", ["x", "y"]), C("B", "U1", ["x", "z"]), T("x"),
         T("y"), T("z")],
    )
    assert problems_of(data) == ["node x has two parents: A and B"]


# mutant DR11
def test_an_undefined_child_is_reported_in_plain_words_not_as_a_crash():
    data = record_dict(["A", "B"], [], [D("D1", ["A", "B"]), T("A")])
    assert problems_of(data) == ["node D1: child B is not defined in tree"]


# mutant DR12
def test_a_tree_that_is_one_loop_has_no_root_and_is_refused():
    data = record_dict(["A"], [], [D("D1", ["A"]), D("A", ["D1"])])
    assert problems_of(data) == ["tree must have exactly one root node, found none"]


# mutant DR14
def test_nodes_cut_off_from_the_root_are_refused():
    """X and Y point at each other, so neither is a root, and nothing under D1 reaches them."""
    data = record_dict(["A"], [], [D("D1", ["A"]), T("A"), D("X", ["Y"]), D("Y", ["X"])])
    assert problems_of(data) == ["nodes not reachable from root D1: ['X', 'Y']"]


# mutant DR17
def test_a_first_probability_below_the_uncertaintys_p_is_refused():
    assert problems_of(one_chance([0.2, 0.8], p=0.3)) == [
        "chance node B: first probability 0.2 does not equal uncertainty U1 p=0.3"]


# mutant DR18
def test_a_node_that_leaves_its_probabilities_out_agrees_with_one_that_spells_them_out():
    """U1 has p = 0.3. Node A leaves the probabilities out (0.3, 0.7); node B writes 0.3, 0.7."""
    made = record(
        ["A", "B"], [unc("U1", 0.3)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), T("Ay"), T("An"),
         C("B", "U1", ["By", "Bn"], [0.3, 0.7]), T("By"), T("Bn")],
    )
    assert made.branch_probabilities(made.node("A")) == [0.3, 0.7]


# mutant DR23
def test_an_uncertainty_met_again_after_another_one_on_the_same_path_is_refused():
    """Path under A: U1, then U2, then U1 again."""
    data = record_dict(
        ["A", "B"], [unc("U1", 0.3), unc("U2", 0.5)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), C("Ay", "U2", ["Ayy", "Ayn"]),
         C("Ayy", "U1", ["P", "Q"]), T("P"), T("Q"), T("Ayn"), T("An"), T("B")],
    )
    assert problems_of(data) == [
        "uncertainty U1: chance node Ayy is below chance node A, which already resolves it; "
        "an uncertainty can appear only once on a path"]


CLAIM = {"id": "C1", "type": "process", "text": "EXAMPLE claim"}
ASSUMPTION = {"id": "A1", "text": "EXAMPLE", "owner": "EXAMPLE", "basis": "EXAMPLE",
              "range": [0, 1], "who_can_confirm": "EXAMPLE"}


# mutants DR27, DR29, DR30, DR31, DR32
@pytest.mark.parametrize(
    "change, problem",
    [
        ({"options": [{"id": "A", "name": "EXAMPLE one"}, {"id": "A", "name": "EXAMPLE two"}]},
         "duplicate option id: A"),
        ({"tree": [D("D1", ["A"]), T("A"), T("A")]}, "duplicate node id: A"),
        ({"claims": [CLAIM, CLAIM]}, "duplicate claim id: C1"),
        ({"assumptions": [ASSUMPTION, ASSUMPTION]}, "duplicate assumption id: A1"),
        ({"gates": [GATE, GATE]}, "duplicate gate id: G1"),
    ],
)
def test_two_entries_with_one_id_are_refused(change, problem):
    data = record_dict(["A"], [], [D("D1", ["A"]), T("A")])
    data.update(change)
    assert problems_of(data) == [problem]


# mutant DR33
def test_an_option_that_the_root_decision_does_not_offer_is_refused():
    data = record_dict(["A", "B"], [], [D("D1", ["A"]), T("A")])
    assert problems_of(data) == [
        "root decision D1 children ['A'] must match option ids ['A', 'B']"]


# ---------------------------------------------------------------- scripts/decision_tree.py


def sure_or_chance(p: float = 0.3, order=("A", "B")) -> DecisionRecord:
    """A is a sure thing; B depends on U1 (By with probability p, else Bn)."""
    return record(
        list(order), [unc("U1", p)],
        [D("D1", list(order)), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
    )


# mutant T14
def test_probabilities_changed_after_loading_are_summed_again_before_the_rollback():
    """The record is made inconsistent after validation, to reach the engine's own check."""
    made = sure_or_chance()
    made.node("B").probabilities = [0.3, 0.6]
    assert dt.record_problems(made) == ["chance node B: probabilities sum to 0.9"]


# mutant T37
def test_one_uncertainty_with_two_and_three_outcomes_stops_the_engine():
    """Node B is moved onto U1 after validation: U1 then has 2 outcomes at A and 3 at B."""
    made = record(
        ["A", "B"], [unc("U1", 0.2), unc("U2", 0.2)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), T("Ay"), T("An"),
         C("B", "U2", ["B1", "B2", "B3"], [0.2, 0.3, 0.5]), T("B1"), T("B2"), T("B3")],
    )
    made.node("B").uncertainty = "U1"
    payoffs = {"Ay": 1.0, "An": 2.0, "B1": 3.0, "B2": 4.0, "B3": 5.0}
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.validate(made, payoffs)
    assert caught.value.problems == [
        "uncertainty U1: chance nodes disagree on the number of outcomes"]


def best_differs_by_level() -> dict:
    """P50: A = -100, B = 0.3 * 0 + 0.7 * -200 = -140, so A is best.
    P80: A = -300, B = -140 again, so B is best."""
    return dt.analyse(
        sure_or_chance(),
        levels({"A": -100.0, "By": 0.0, "Bn": -200.0}, {"A": -300.0, "By": 0.0, "Bn": -200.0}),
    )


# mutant T31
def test_text_report_marks_the_option_that_is_best_at_p50_cost():
    lines = dt.render(best_differs_by_level()).splitlines()
    assert [line.split()[0] for line in lines if line.endswith("<- best")] == ["A"]


def staffed(model_id: str, cost: float, fte: float) -> dict:
    """A flat cost model whose one line stands for `fte` people in month 1."""
    model = flat_cost(model_id, cost)
    model["lines"][0]["fte"] = fte
    return model


# mutant T29
def test_peak_fte_of_an_option_is_the_highest_peak_among_its_outcomes(tmp_path):
    """A ends in Ay (cost 100, 1 FTE) or An (cost 50, 3 FTE). The dearer outcome, Ay, is
    the full program, but the option's peak staffing is An's 3 FTE."""
    path = write_case(
        tmp_path, ["A", "B"], [unc("U1", 0.3)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), T("Ay"), T("An"), T("B")],
        {"Ay": staffed("Ay", 100, 1.0), "An": staffed("An", 50, 3.0), "B": 500},
    )
    row = dt.run(path)["options_matrix"][0]
    assert row["option"] == "A" and row["full_program"] == "Ay"
    assert {o["terminal"]: o["peak_fte"] for o in row["outcomes"]} == {"Ay": 1.0, "An": 3.0}
    assert row["peak_fte"] == 3.0


# mutants DT06, DT08, DT09, DT10
@pytest.mark.parametrize(
    "criterion, measure",
    [
        ("EXAMPLE contract signed", "document"),             # "signed" is the only state word
        ("Churn under 5%", "number"),                        # "under" is the only comparator
        ("Both letters received", "document"),               # a document word in the plural
        ("Runway above the agreed 6 months", "number"),      # two words before the number
    ],
)
def test_gate_criterion_wordings_that_count_as_measurable(criterion, measure):
    assert dt.is_measurable(criterion) == (True, measure)


def two_sure_things(folder: Path) -> Path:
    """A costs 100 and B costs 200, both for certain."""
    return write_case(folder, ["A", "B"], [], [D("D1", ["A", "B"]), T("A"), T("B")],
                      {"A": 100, "B": 200})


# mutant DT16
def test_a_cost_model_path_written_with_backslashes_is_the_same_model():
    data = record_dict(["A", "B"], [], [D("D1", ["A", "B"]), T("A"), T("B")])
    data["options"][0]["cost_ref"] = "costs\\A.yaml"
    made = DecisionRecord.model_validate(data)
    assert dt.cost_model_refs(made) == [
        {"path": "costs/A.yaml", "used_by": ["option A", "terminal A"]},
        {"path": "costs/B.yaml", "used_by": ["terminal B"]},
    ]
    assert dt.record_problems(made) == []


# mutant DT17
def test_a_missing_cost_model_is_listed_as_a_problem_not_raised_as_a_file_error(tmp_path):
    path = two_sure_things(tmp_path)
    (tmp_path / "costs" / "B.yaml").unlink()
    inputs, problems = dt.input_hashes(load_decision_record(path), path)
    assert problems == ["cost model costs/B.yaml (terminal B) does not exist next to the record"]
    assert [m["path"] for m in inputs["cost_models"]] == ["costs/A.yaml"]


# mutant DT20
def test_a_cost_model_the_engine_never_read_makes_the_stored_result_stale(tmp_path):
    path = two_sure_things(tmp_path)
    made = load_decision_record(path)
    inputs, _ = dt.input_hashes(made, path)
    inputs["cost_models"] = [m for m in inputs["cost_models"] if m["path"] != "costs/B.yaml"]
    assert dt.stale_inputs(inputs, made, path) == [
        "cost model costs/B.yaml was not read by the engine run"]


# mutant DT22
def test_a_cost_model_deleted_after_the_engine_ran_makes_the_stored_result_stale(tmp_path):
    path = two_sure_things(tmp_path)
    made = load_decision_record(path)
    inputs, _ = dt.input_hashes(made, path)
    (tmp_path / "costs" / "B.yaml").unlink()
    assert dt.stale_inputs(inputs, made, path) == [
        "cost model costs/B.yaml (terminal B) does not exist next to the record"]


# mutant DT24
def test_an_uncertainty_no_chance_node_uses_does_not_stop_the_run_over_its_source():
    made = record(
        ["A", "B"], [unc("U1", 0.3), unc("U9", 0.5, basis="source:not-in-registry")],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
    )
    assert dt.record_problems(made, registry_of("known")) == []


# mutant DT42
def test_an_override_with_the_wrong_number_of_probabilities_is_refused():
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.rollback(sure_or_chance(), {"A": 1.0, "By": 2.0, "Bn": 3.0}, {"U1": [1.0]})
    assert caught.value.problems == ["chance node B: 1 probabilities for 2 children"]


# mutants DT43, DT44
def test_an_option_one_billionth_below_the_best_is_tied_and_one_three_billionths_below_is_not():
    """Small payoffs: the tolerance is its floor, 1e-9."""
    made = record(["A", "B", "C"], [], [D("D1", ["A", "B", "C"]), T("A"), T("B"), T("C")])
    rolled = dt.rollback(made, {"A": 1.0, "B": 1.0 - 1e-9, "C": 1.0 - 3e-9})
    assert rolled["best_set"] == ["A", "B"]
    assert rolled["ties"] == {"D1": ["A", "B"]}


# mutant DT45
def test_a_clear_winner_is_not_listed_as_a_tie():
    # A = -100; B = 0.3 * 0 + 0.7 * -200 = -140
    rolled = dt.rollback(sure_or_chance(), {"A": -100.0, "By": 0.0, "Bn": -200.0})
    assert rolled["best"] == "A" and rolled["ties"] == {}


# mutant DT47
def test_probabilities_that_differ_within_the_schemas_tolerance_are_not_an_internal_error():
    """U1 is 0.3 at node A and 0.3000009 at node B, which the schema accepts as the same.
    B (10,000,000 or 0) beats A (-1) whatever U1 turns out to be, so knowing U1 is worth
    nothing. The raw figure is 0.3 * 10,000,000 - 0.3000009 * 10,000,000 = -9: noise from
    the tolerated difference, not a negative value of information."""
    made = record(
        ["A", "B"], [unc("U1", 0.3)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), T("Ay"), T("An"),
         C("B", "U1", ["By", "Bn"], [0.3000009, 0.6999991]), T("By"), T("Bn")],
    )
    assert dt.evpi(made, {"Ay": -1.0, "An": -1.0, "By": 1e7, "Bn": 0.0}, "U1") == 0.0


# mutant DT49
def test_value_of_information_that_is_zero_on_paper_is_exactly_zero():
    """B beats A in every outcome, so knowing U2 first changes nothing: the value is 0.
    Deciding now sums U1 first and U2 inside it; deciding after U2 sums the other way
    round, and the two orders differ in the last binary digit (by about 7e-15 here)."""
    made = record(
        ["A", "B"], [unc("U1", 0.1), unc("U2", 0.7)],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["B1", "B2"]),
         C("B1", "U2", ["B1y", "B1n"]), T("B1y"), T("B1n"),
         C("B2", "U2", ["B2y", "B2n"]), T("B2y"), T("B2n")],
    )
    payoffs = {"A": -1.0, "B1y": 10.0, "B1n": 20.0, "B2y": 40.0, "B2n": 70.0}
    assert dt.evpi(made, payoffs, "U2") == 0.0


# mutant DT51
def test_uncertainties_worth_the_same_are_ranked_by_id_not_by_tree_order():
    """A (500 or 400) beats B (5 or 4) whatever happens, so both values are 0. The tree
    meets U2 before U1."""
    made = record(
        ["A", "B"], [unc("U1", 0.3), unc("U2", 0.6)],
        [D("D1", ["A", "B"]), C("A", "U2", ["Ay", "An"]), T("Ay"), T("An"),
         C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
    )
    rows = dt.evpi_table(made, {"Ay": 500.0, "An": 400.0, "By": 5.0, "Bn": 4.0})
    assert [(r["rank"], r["uncertainty"], r["evpi"]) for r in rows] == [
        (1, "U1", 0.0), (2, "U2", 0.0)]


def found_switches(made: DecisionRecord, payoffs: dict) -> list[tuple]:
    return [(p["p_switch"], p["below"], p["above"])
            for p in dt.switch_points(made, payoffs, "U1")]


# mutant DT55
def test_two_options_level_at_p_zero_are_not_a_switch_point():
    """A = 0. B = 100p. They are level only at p = 0; B is best at every p above it."""
    assert found_switches(sure_or_chance(), {"A": 0.0, "By": 100.0, "Bn": 0.0}) == []


# mutant DT56
def test_a_switch_exactly_where_another_option_bends_is_found():
    """A = -100. B = -200 (1 - p). They meet at p = 0.5: A below, B above.
    C is a nested choice between -2000 + 1000p and -1000 - 1000p. It is never best, but
    it bends at p = 0.5, so the sweep is cut in two exactly at the switch."""
    made = record(
        ["A", "B", "C"], [unc("U1", 0.3)],
        [D("D1", ["A", "B", "C"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn"),
         D("C", ["C1", "C2"]), C("C1", "U1", ["C1y", "C1n"]), T("C1y"), T("C1n"),
         C("C2", "U1", ["C2y", "C2n"]), T("C2y"), T("C2n")],
    )
    payoffs = {"A": -100.0, "By": 0.0, "Bn": -200.0, "C1y": -1000.0, "C1n": -2000.0,
               "C2y": -2000.0, "C2n": -1000.0}
    assert found_switches(made, payoffs) == [(0.5, "A", "B")]


# mutant DT59
def test_two_options_level_only_at_p_one_are_not_a_switch_point():
    """A = -100. B = -300 + 200p, which reaches -100 only at p = 1."""
    assert found_switches(sure_or_chance(), {"A": -100.0, "By": -100.0, "Bn": -300.0}) == []


# mutant DT60
def test_a_switch_in_the_last_hundredth_before_p_one_is_found():
    """A = -1. B = -200 (1 - p). They meet where 200 (1 - p) = 1, at p = 0.995."""
    assert found_switches(sure_or_chance(), {"A": -1.0, "By": 0.0, "Bn": -200.0}) == [
        (pytest.approx(0.995), "A", "B")]


# mutant DT61
def test_when_two_options_overtake_at_the_same_point_the_steeper_one_takes_the_lead():
    """A = 0. B = -100 + 200p and C = -200 + 400p both reach 0 at p = 0.5; above it C is
    ahead of B (at p = 1: 200 against 100)."""
    made = record(
        ["A", "B", "C"], [unc("U1", 0.3)],
        [D("D1", ["A", "B", "C"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn"),
         C("C", "U1", ["Cy", "Cn"]), T("Cy"), T("Cn")],
    )
    payoffs = {"A": 0.0, "By": 100.0, "Bn": -100.0, "Cy": 200.0, "Cn": -200.0}
    assert found_switches(made, payoffs) == [(0.5, "A", "C")]


# mutant DT64
def test_zero_crossing_after_a_nested_decision_changes_its_choice_is_placed_correctly():
    """X is a nested choice between X1 = 100 - 400p and X2 = -500 + 800p, which meet at
    p = 0.5 (value -100). Below 0.5 X follows X1 and falls through 0 at p = 100/400 = 0.25;
    above 0.5 it follows X2 and rises through 0 at p = 500/800 = 0.625."""
    made = record(
        ["A", "X"], [unc("U1", 0.3)],
        [D("D1", ["A", "X"]), T("A"), D("X", ["X1", "X2"]),
         C("X1", "U1", ["X1y", "X1n"]), T("X1y"), T("X1n"),
         C("X2", "U1", ["X2y", "X2n"]), T("X2y"), T("X2n")],
    )
    payoffs = {"A": -1000.0, "X1y": -300.0, "X1n": 100.0, "X2y": 300.0, "X2n": -500.0}
    assert dt.zero_crossings(made, payoffs, "U1") == {
        "A": [],
        "X": [{"p": pytest.approx(0.25), "direction": "down"},
              {"p": pytest.approx(0.625), "direction": "up"}],
    }


# mutant DT66
def test_an_option_worth_exactly_zero_at_one_end_has_no_zero_crossing():
    """B = 100p: zero at p = 0 and positive everywhere else, so it never changes sign."""
    crossings = dt.zero_crossings(sure_or_chance(), {"A": -50.0, "By": 100.0, "Bn": 0.0}, "U1")
    assert crossings == {"A": [], "B": []}


# mutant DT70
def test_a_gate_whose_owner_is_only_spaces_has_no_owner():
    gate = {"id": "G1", "when": "EXAMPLE review", "owner": "   ",
            "proceed_if": ["EXAMPLE signed letter received by 2027-01-01"]}
    made = record(["A"], [], [D("D1", ["A"]), T("A")], gates=[gate])
    row = dt.check_gates(made)[0]
    assert row["owned"] is False and row["issues"] == ["gate has no owner"]


# mutant DT78
def test_amounts_that_differ_by_cents_are_given_the_decimals_that_tell_them_apart():
    assert dt.money_digits([100.0, 200.0]) == 0      # "100" and "200"
    assert dt.money_digits([100.4, 100.3]) == 2      # both "100" without cents
    assert dt.money_digits([0.004, 0.003]) == 4      # both "0.00" with cents


# mutants DT79, DT80
def test_a_pipe_or_a_line_break_in_the_records_text_does_not_break_the_markdown():
    data = record_dict(["A", "B"], [unc("U1", 0.3)],
                       [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")])
    data["question"] = "EXAMPLE first line\nsecond line"
    data["options"][0]["name"] = "EXAMPLE build | buy"
    result = dt.analyse(DecisionRecord.model_validate(data),
                        levels({"A": -100.0, "By": 0.0, "Bn": -200.0}))
    lines = dt.render_markdown(result).splitlines()
    assert lines[0] == "# Decision: EXAMPLE first line second line"
    assert "| A | EXAMPLE build / buy | -100 | -100 | yes |" in lines


# mutants DT82, DT83, DT84
def test_diagram_ids_avoid_keywords_in_any_case_dashes_and_ids_already_in_the_record():
    """'End' is a Mermaid keyword whatever its case and 'a-b' is not a plain word, so both
    get a made-up id; 'n1' is already a node of the record, so the made-up ids start at n2."""
    made = record(["End", "a-b", "n1"], [],
                  [D("D1", ["End", "a-b", "n1"]), T("End"), T("a-b"), T("n1")])
    assert dt.mermaid_ids(made) == {"D1": "D1", "End": "n2", "a-b": "n3", "n1": "n1"}


# mutant DT85
def test_the_diagrams_box_is_not_given_the_id_of_a_node():
    made = record(["A", "tree_values"], [],
                  [D("D1", ["A", "tree_values"]), T("A"), T("tree_values")])
    diagram = dt.render_mermaid(made, dt.rollback(made, {"A": 1.0, "tree_values": 2.0}))
    assert diagram.splitlines()[1] == (
        '    subgraph tree_values_["Expected values and best path at P50 cost"]')


def downside_case(folder: Path) -> Path:
    """A ends in Ay (0.3) or An (0.7). Ay costs (0, 100, 500): 150 at P50 cost and
    150 + 0.8416 * 500 / 6 = 220.14 at P80. An costs 200 at both. At P50 cost An is the
    worse outcome; at P80 cost Ay is, and that is the downside. An, the dearer at P50 cost,
    is the full program. B costs (100, 200, 300): 200 at P50, 200 + 0.8416 * 200 / 6 =
    228.05 at P80."""
    return write_case(
        folder, ["A", "B"], [unc("U1", 0.3)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), T("Ay"), T("An"), T("B")],
        {"Ay": (0, 100, 500), "An": 200, "B": (100, 200, 300)},
    )


# mutant DT96
def test_downside_is_the_outcome_with_the_lowest_npv_at_p80_cost(tmp_path):
    a = dt.run(downside_case(tmp_path))["options_matrix"][0]
    assert (a["full_program"], a["downside"]) == ("An", "Ay")


# mutant DT91
def test_each_outcome_row_gives_its_npv_at_p50_cost(tmp_path):
    a = dt.run(downside_case(tmp_path))["options_matrix"][0]
    assert [(o["terminal"], o["npv_p50"]) for o in a["outcomes"]] == [
        ("Ay", -150.0), ("An", -200.0)]


# mutant DT99
def test_expected_cost_at_p80_weights_the_p80_cost_of_each_outcome(tmp_path):
    """0.3 * 220.14 + 0.7 * 200 = 206.04."""
    a = dt.run(downside_case(tmp_path))["options_matrix"][0]
    assert a["expected_cost_p80"] == pytest.approx(206.04, abs=0.01)


# mutant DT101
def test_full_program_npv_at_p50_cost_is_not_the_p80_figure(tmp_path):
    b = dt.run(downside_case(tmp_path))["options_matrix"][1]
    assert b["full_npv_p50"] == -200.0


def nested_choice_case(folder: Path) -> Path:
    """Under A, if U1 (0.5) holds there is a nested choice: 'risky' costs (0, 80, 250),
    which is 95 at P50 cost and 95 + 0.8416 * 250 / 6 = 130.07 at P80; 'safe' costs 100.
    At P50 cost risky is chosen and is the dearest outcome (An costs 10); at P80 cost safe is."""
    return write_case(
        folder, ["A", "B"], [unc("U1", 0.5)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), D("Ay", ["risky", "safe"]),
         T("risky"), T("safe"), T("An"), T("B")],
        {"risky": (0, 80, 250), "safe": 100, "An": 10, "B": 5000},
    )


# mutant DT100
def test_full_cost_at_p80_is_that_of_the_program_chosen_at_p80_cost(tmp_path):
    row = dt.run(nested_choice_case(tmp_path))["options_matrix"][0]
    assert (row["full_program"], row["full_program_p80"]) == ("risky", "safe")
    assert (row["full_cost_p50"], row["full_cost_p80"]) == (95.0, 100.0)


# mutant DT156
def test_markdown_p80_outcomes_table_lists_the_outcomes_reached_at_p80_cost(tmp_path):
    """See nested_choice_case: at P80 cost A ends in safe (100) or An (10), half each."""
    report = dt.render_markdown(dt.run(nested_choice_case(tmp_path))).splitlines()
    start = report.index("| Option | Outcome at P80 cost | Probability | Cost P50 | Cost P80 | "
                         "NPV P50 | NPV P80 | Peak FTE |")
    safe, an = report[start + 2:start + 4]
    assert safe.startswith("| A | ") and safe.endswith("| 50% | 100 | 100 | -100 | -100 | 0.0 |")
    assert an.startswith("| A | ") and an.endswith("| 50% | 10 | 10 | -10 | -10 | 0.0 |")


# mutant DT106
def test_a_tie_at_p50_cost_is_resolved_to_the_option_that_is_also_best_at_p80_cost():
    """P50: A = -500 and B = 0.5 * 0 + 0.5 * -1000 = -500, a tie. P80: A = -600, B = -500,
    so B alone. B is best at both levels, so B is the stable answer, not A (first by id)."""
    result = dt.analyse(
        sure_or_chance(p=0.5),
        levels({"A": -500.0, "By": 0.0, "Bn": -1000.0}, {"A": -600.0, "By": 0.0, "Bn": -1000.0}),
    )
    assert result["recommended"] == {
        "p50": "B", "p80": "B", "stable": True, "ev_p50": -500.0, "ev_p80": -500.0}


def crossing_result() -> dict:
    """A = -50 at both levels. B at P50 cost is -100 + 200p (zero at p = 0.5); at P80 cost
    it is -300 + 400p (zero at p = 0.75). With p = 0.3, B is -40 at P50 and -180 at P80."""
    return dt.analyse(
        sure_or_chance(),
        levels({"A": -50.0, "By": 100.0, "Bn": -100.0}, {"A": -50.0, "By": 100.0, "Bn": -300.0}),
    )


# mutants DT117, DT150
def test_zero_crossings_are_worked_out_separately_at_p50_and_p80_cost():
    result = crossing_result()
    at = {level: {row["option"]: row for row in result["zero_crossings"][level]}
          for level in ("p50", "p80")}
    assert at["p50"]["B"]["crossings"] == [{"p": pytest.approx(0.5), "direction": "up"}]
    assert at["p80"]["B"]["crossings"] == [{"p": pytest.approx(0.75), "direction": "up"}]
    assert at["p80"]["B"]["ev_now"] == pytest.approx(-180.0)
    report = dt.render_markdown(result).splitlines()
    assert "| A | U1 | 0.30 | -50 | none | none |" in report
    assert "| B | U1 | 0.30 | -40 | 0.500 (positive above) | 0.750 (positive above) |" in report


# mutant DT120
def test_the_diagram_shows_the_values_and_the_best_path_at_p50_cost():
    diagram = best_differs_by_level()["mermaid"].splitlines()
    assert '    D1["D1<br/>EV -100"]' in diagram
    assert '    A(["A<br/>-100"])' in diagram
    assert '    D1 ==>|"EXAMPLE option A"| A' in diagram
    assert '    D1 -->|"EXAMPLE option B"| B' in diagram


# mutant DT124
def test_a_missing_cost_model_is_reported_once_not_once_per_check(tmp_path):
    path = two_sure_things(tmp_path)
    missing = tmp_path / "costs" / "B.yaml"
    missing.unlink()
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.run(path)
    assert caught.value.problems == [
        f"terminal B: payoff_ref costs/B.yaml#base: {missing} does not exist"]


# mutant DT134
def test_text_report_notes_when_p50_and_p80_cost_name_different_best_options():
    lines = dt.render(best_differs_by_level()).splitlines()
    assert "  Note: best option is A at P50 cost but B at P80 cost." in lines


# mutant DT136
def test_text_report_lists_the_value_of_information_at_p50_cost():
    """See best_differs_by_level. Knowing U1 at P50 cost: 0.3 * 0 + 0.7 * -100 = -70 against
    -100, worth 30. At P80 cost B wins either way, worth 0."""
    lines = dt.render(best_differs_by_level()).splitlines()
    assert "    1. U1 30  (p = 0.30; confirm with: EXAMPLE confirmer U1)" in lines


# mutant DT139
def test_text_report_lists_the_switch_points_at_p50_cost():
    """See best_differs_by_level. At P50 cost A = B where 200 (1 - p) = 100, at p = 0.5;
    at P80 cost B is always ahead, so there is no switch."""
    lines = dt.render(best_differs_by_level()).splitlines()
    assert "    U1: best option changes from A to B at p = 0.500 (now 0.30)" in lines


# mutant DT140
def test_text_report_counts_only_the_gate_criteria_that_have_issues():
    lines = dt.render(best_differs_by_level()).splitlines()
    assert lines[-1] == "  Gate criteria: 1 checked, 0 with issues"


# mutant DT157
def test_markdown_value_of_information_table_has_a_column_for_each_cost_level():
    """See best_differs_by_level: worth 30 at P50 cost and 0 at P80 cost."""
    report = dt.render_markdown(best_differs_by_level()).splitlines()
    assert ("| 1 | U1: EXAMPLE U1 | 0.30 | assumption | 30 | 0 | EXAMPLE confirmer U1 | "
            "EXAMPLE evidence U1 |") in report


# mutant DT160
def test_markdown_lists_the_switch_points_when_only_one_cost_level_has_any():
    report = dt.render_markdown(best_differs_by_level()).splitlines()
    assert "| P50 | U1 | 0.30 | A to B | 0.500 |" in report


# mutant DT161
def test_markdown_switch_table_gives_each_cost_level_its_own_switch_point():
    """See crossing_result. A = B where -100 + 200p = -50, at p = 0.25, at P50 cost, and
    where -300 + 400p = -50, at p = 0.625, at P80 cost."""
    report = dt.render_markdown(crossing_result()).splitlines()
    assert "| P50 | U1 | 0.30 | A to B | 0.250 |" in report
    assert "| P80 | U1 | 0.30 | A to B | 0.625 |" in report


def a_far_ahead() -> dict:
    """A = 500 beats B (100 or 0) whatever U1 turns out to be. U9 is declared but unused."""
    made = record(
        ["A", "B"], [unc("U1", 0.3), unc("U9", 0.5)],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
    )
    return dt.analyse(made, levels({"A": 500.0, "By": 100.0, "Bn": 0.0}))


# mutant DT138
def test_text_report_says_when_no_probability_changes_the_best_option():
    lines = dt.render(a_far_ahead()).splitlines()
    assert "    none: no probability between 0 and 1 changes the best option" in lines


# mutant DT141
def test_text_report_ends_with_the_engines_warnings():
    lines = dt.render(a_far_ahead()).splitlines()
    assert lines[-1] == ("  Warning: uncertainty U9 is declared but no chance node uses it, "
                         "so it has no effect on any figure")


# mutant DT132
def test_text_report_marks_a_tie_at_p50_cost_even_when_p80_cost_has_a_single_best():
    """P50: A = -500 and B = 0.5 * -1000 = -500. P80: A = -600, so B alone."""
    result = dt.analyse(
        sure_or_chance(p=0.5),
        levels({"A": -500.0, "By": 0.0, "Bn": -1000.0}, {"A": -600.0, "By": 0.0, "Bn": -1000.0}),
    )
    lines = dt.render(result).splitlines()
    assert [line.split()[0] for line in lines if line.endswith("<- tie")] == ["A", "B"]
    assert not [line for line in lines if line.endswith("<- best")]


# mutant DT145
def test_markdown_says_when_a_tie_at_one_level_and_the_best_at_the_other_disagree():
    """P50: A and B tie at -100, C is -150. P80: C (-200) beats A and B (-300)."""
    made = record(["A", "B", "C"], [], [D("D1", ["A", "B", "C"]), T("A"), T("B"), T("C")])
    result = dt.analyse(made, levels({"A": -100.0, "B": -100.0, "C": -150.0},
                                     {"A": -300.0, "B": -300.0, "C": -200.0}))
    report = dt.render_markdown(result).splitlines()
    start = report.index("On expected value there is a tie, so the numbers do not pick one option.")
    assert report[start + 1:start + 4] == [
        "At P50 cost **A** and **B** tie (EV -100 each).",
        "At P80 cost the best option is **C: EXAMPLE option C** (EV -200).",
        "P50 and P80 cost disagree, so the choice depends on cost risk.",
    ]


# mutant DT128
def test_a_schema_problem_is_printed_without_the_librarys_prefix():
    data = record_dict(["A"], [], [D("D1", ["A"]), T("A")],
                       assumptions=[dict(ASSUMPTION, range=[5, 1])])
    with pytest.raises(ValidationError) as caught:
        DecisionRecord.model_validate(data)
    assert dt.plain_problems(caught.value) == [
        "assumptions.0: assumption A1: range low 5.0 > high 1.0"]


# mutant DT131
def test_one_question_worth_nothing_does_not_make_the_report_say_no_question_matters():
    """A = -100. B = 0 if U1 holds; if not, -200 whatever U2 turns out to be. Knowing U1 is
    worth 0.3 * 0 + 0.7 * -100 - (-100) = 30; knowing U2 is worth nothing."""
    made = record(
        ["A", "B"], [unc("U1", 0.3), unc("U2", 0.5)],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"),
         C("Bn", "U2", ["Bny", "Bnn"]), T("Bny"), T("Bnn")],
    )
    result = dt.analyse(made, levels({"A": -100.0, "By": 0.0, "Bny": -200.0, "Bnn": -200.0}))
    lines = dt.render(result).splitlines()
    assert "    1. U1 30  (p = 0.30; confirm with: EXAMPLE confirmer U1)" in lines
    assert "    2. U2 0  (p = 0.50; confirm with: EXAMPLE confirmer U2)" in lines
    assert not [line for line in lines if "no question changes the choice" in line]
    assert "No question changes the choice" not in dt.render_markdown(result)


# mutants DT151, DT152, DT153, DT154
def test_markdown_options_matrix_prints_the_p80_figures_in_the_p80_columns(tmp_path):
    """See downside_case. A flat model has no vendor, staff, authorization, revenue or
    risks, so those cells are 0, 0.0, n/a, none and 0, and no slip cost can be given."""
    report = dt.render_markdown(dt.run(downside_case(tmp_path))).splitlines()
    assert ("| B | -200 | 200 | 228 | 0 | 0 | 0.0 | 0.0 | n/a | none | -200 | -228 | 100% | 0 "
            "| n/a |") in report
    ay = "| 30% | 150 | 220 | -150 | -220 | 0.0 |"       # the outcome row of Ay
    assert [line[:6] for line in report if line.endswith(ay)] == ["| A | "]


# mutant DT170
def test_engine_exits_1_when_the_record_cannot_be_read(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    code = dt.main([str(tmp_path / "no-such-record.yaml"),
                    "--registry", str(tmp_path / "none.yaml")])
    assert code == 1
    assert "Validation failed; the run has stopped" in capsys.readouterr().err


# ---------------------------------------------------------------- scripts/summary.py: the page


def ev_row(option: str, ev_p50: float, ev_p80: float, best_at_p50=False, best_at_p80=False) -> dict:
    return {"option": option, "name": f"EXAMPLE option {option}", "ev_p50": ev_p50,
            "ev_p80": ev_p80, "best_at_p50": best_at_p50, "best_at_p80": best_at_p80}


def page_data(**changes) -> dict:
    """What summary.collect hands to summary.render, written out by hand for a clean
    two-option decision: A (-100 at P50 cost, -120 at P80) beats B (-140, -170) and
    nothing stands in the way. A test changes only the entries it is about."""
    data = {
        "decision_id": "example-case", "question": "EXAMPLE question", "owner": "EXAMPLE",
        "as_of": "2026-12-05", "fast": False, "sources_checked_on": "2026-12-05",
        "sources_checked_before_as_of": False,
        "recommended": {"p50": "A", "p80": "A", "stable": True, "ev_p50": -100.0,
                        "ev_p80": -120.0},
        "ties": {"p50": [], "p80": [], "any": False},
        "all_options_negative": {"p50": False, "p80": False},
        "zero_crossings": {"p50": [], "p80": []},
        "recommended_name": "EXAMPLE option A", "recommended_row": None, "tied_rows": [],
        "runner_up_row": None,
        "ev_table": [ev_row("A", -100.0, -120.0, True, True), ev_row("B", -140.0, -170.0)],
        "questions": [], "questions_p80": {}, "questions_not_shown": 0,
        "switch_points": [], "switch_points_p80": [], "gate_problems": [], "gates_checked": 1,
        "engine_warnings": [], "failed_claims": [], "unverifiable_claims": [],
        "claims_not_checked": [], "unchecked_sources": [], "unanchored": [], "red_flags": [],
        "verification_log": {"machine-checked": [], "needs user confirmation": [],
                             "assumption": []},
        "factcheck_present": True, "registry_loaded": True,
        "reports_present": {"factcheck.md": True, "cost-roi.md": True, "decision.md": True},
    }
    data.update(changes)
    return data


def section(text: str, title: str) -> list[str]:
    """The non-empty lines under '## <title>', up to the next heading or the footer."""
    lines = text.splitlines()
    start = lines.index(f"## {title}") + 1
    found = []
    for line in lines[start:]:
        if line.startswith(("## ", "Detail:", "No detailed report")):
            break
        if line:
            found.append(line)
    return found


def recommendation(**changes) -> list[str]:
    return section(summary.render(page_data(**changes)), "Recommendation")


NO_P80_SWITCH = " That is at P50 cost; at P80 cost there is no such switch."


def switch(p: float, below: str, above: str, now: float = 0.5, uncertainty: str = "U1") -> dict:
    return {"uncertainty": uncertainty, "p_switch": p, "below": below, "above": above,
            "current_p": now}


# mutants SU30, SM84
def test_clean_page_headline_gives_each_cost_level_its_own_value():
    assert recommendation()[0] == (
        "**A: EXAMPLE option A.** Expected value -100 at P50 cost, -120 at P80 cost.")


# mutant SM11
def test_a_question_of_exactly_140_characters_is_printed_in_full():
    exact = "x" * 140
    assert summary.render(page_data(question=exact)).splitlines()[0] == (
        "# Decision assurance summary: " + exact)


# mutant SM51
def test_of_two_switches_below_the_assumed_probability_the_nearer_one_is_printed():
    """p is 0.50 now: the switch at 0.35 is nearer than the one at 0.10."""
    lines = recommendation(switch_points=[switch(0.1, "X0", "X1"), switch(0.35, "X1", "A")])
    assert lines[2:] == [
        "Changes to X1 if U1 falls to p = 0.35 (assumed now: 0.50)." + NO_P80_SWITCH
        + " 1 more switch point in `decision.md`."]


# mutant SM57
def test_the_p80_figure_beside_a_switch_is_that_of_the_same_uncertainty():
    """At P80 cost U2 also has an X1-to-A switch (0.90); U1's own is at 0.40."""
    lines = recommendation(
        switch_points=[switch(0.35, "X1", "A")],
        switch_points_p80=[switch(0.9, "X1", "A", uncertainty="U2"), switch(0.4, "X1", "A")])
    assert lines[2:] == [
        "Changes to X1 if U1 falls to p = 0.35 (assumed now: 0.50). "
        "That is at P50 cost; at P80 cost the switch is at p = 0.40."]


# mutant SM02
def test_only_the_two_nearest_switches_are_spelled_out_across_uncertainties():
    """U1 (0.50 now) has switches 0.15 below and 0.20 above; U2 (0.20 now) has one 0.70
    above. The two nearest are printed and the third is counted."""
    lines = recommendation(switch_points=[
        switch(0.35, "X1", "A"), switch(0.7, "A", "X3"),
        switch(0.9, "A", "X5", now=0.2, uncertainty="U2")])
    assert lines[2:] == [
        "Changes to X1 if U1 falls to p = 0.35 (assumed now: 0.50)." + NO_P80_SWITCH,
        "Changes to X3 if U1 reaches p = 0.70 (assumed now: 0.50)." + NO_P80_SWITCH
        + " 1 more switch point in `decision.md`.",
    ]


# mutants SM54, SM61
def test_a_switch_exactly_at_the_assumed_probability_is_called_a_tie_once():
    assert recommendation(switch_points=[switch(0.5, "B", "A")])[2:] == [
        "B and A tie at the assumed p = 0.50 for U1: B is best below it, A above it."
        + NO_P80_SWITCH]


# mutant SM46
def test_a_pointer_to_a_report_that_was_not_written_says_so():
    lines = recommendation(
        switch_points_p80=[switch(0.4, "B", "A"), switch(0.6, "A", "B")],
        reports_present={"factcheck.md": True, "cost-roi.md": True, "decision.md": False})
    assert lines[2] == (
        "No probability changes the best option at P50 cost; at P80 cost 2 switch points "
        "exist, in `decision.md` (not in this folder: the engine's report was not written).")


# mutant SM50
def test_switch_points_that_exist_only_at_p80_cost_are_mentioned():
    lines = recommendation(switch_points_p80=[switch(0.4, "B", "A"), switch(0.6, "A", "B")])
    assert lines[2:] == [
        "No probability changes the best option at P50 cost; at P80 cost 2 switch points "
        "exist, in `decision.md`."]


def crossing_row(option: str, uncertainty: str, now: float, *crossings) -> dict:
    return {"option": option, "uncertainty": uncertainty, "current_p": now,
            "crossings": [{"p": p, "direction": d} for p, d in crossings]}


ALL_NEGATIVE = {"p50": True, "p80": True}
NEGATIVE = ("Every option has a negative expected value at today's probabilities "
            "(at P50 and P80 cost): the best is the least negative, not a gain.")


# mutants SM65, SM66, SM67
def test_only_a_crossing_the_probability_can_still_reach_is_offered_as_a_way_out():
    """p is 0.30 now. A is positive only between 0.10 and 0.20, so the way out is a fall
    below 0.20; the rise through 0.10 is behind us. At P80 cost A's crossings are a rise
    at 0.90 and a fall at 0.05: the fall is the one that matches."""
    lines = recommendation(
        all_options_negative=ALL_NEGATIVE,
        zero_crossings={
            "p50": [crossing_row("A", "U1", 0.3, (0.1, "up"), (0.2, "down")),
                    crossing_row("B", "U1", 0.3)],
            "p80": [crossing_row("A", "U1", 0.3, (0.9, "up"), (0.05, "down"))],
        },
    )
    assert lines[1] == (
        NEGATIVE + " A turns positive if U1 falls below p = 0.20 at P50 cost (0.05 at P80 "
        "cost); B stays negative at every probability.")


# mutant SM63
def test_p50_crossings_are_not_listed_when_only_p80_cost_is_all_negative():
    lines = recommendation(
        all_options_negative={"p50": False, "p80": True},
        zero_crossings={"p50": [crossing_row("A", "U1", 0.3, (0.6, "up"))], "p80": []},
    )
    assert lines[1] == (
        "Every option has a negative expected value at today's probabilities "
        "(at P80 cost): the best is the least negative, not a gain.")


def ways_out(count: int) -> list[dict]:
    rows = [crossing_row("A", "U1", 0.3, (0.6, "up")), crossing_row("A", "U2", 0.5, (0.7, "up")),
            crossing_row("A", "U3", 0.5, (0.8, "up"))]
    return rows[:count]


TWO_WAYS = (" A turns positive if U1 rises above p = 0.60 at P50 cost (never at P80 cost) or "
            "turns positive if U2 rises above p = 0.70 at P50 cost (never at P80 cost)")


# mutants SM07, SM69
def test_two_ways_out_are_spelled_out_and_a_third_is_only_counted():
    two = recommendation(all_options_negative=ALL_NEGATIVE,
                         zero_crossings={"p50": ways_out(2), "p80": []})
    assert two[1] == NEGATIVE + TWO_WAYS + "."
    three = recommendation(all_options_negative=ALL_NEGATIVE,
                           zero_crossings={"p50": ways_out(3), "p80": []})
    assert three[1] == NEGATIVE + TWO_WAYS + " or 1 more way in `decision.md`."


# mutants SM04, SM70
def test_four_losing_options_are_spelled_out_and_a_fifth_is_only_counted():
    def line(options: str) -> str:
        rows = [crossing_row(o, "U1", 0.3) for o in options]
        return recommendation(all_options_negative=ALL_NEGATIVE,
                              zero_crossings={"p50": rows, "p80": []})[1]

    four = "; ".join(f"{o} stays negative at every probability" for o in "ABCD")
    assert line("ABCD") == f"{NEGATIVE} {four}."
    assert line("ABCDE") == f"{NEGATIVE} {four}. 1 more option in `decision.md`."


def failed_claims(count: int) -> list[dict]:
    return [{"claim": f"C{i}", "verdict": "Contradicted", "text": "EXAMPLE claim text",
             "source": "example-source", "source_version": "EXAMPLE v1"}
            for i in range(1, count + 1)]


def failed_line(i: int) -> str:
    return f"- **C{i} Contradicted**: EXAMPLE claim text (example-source; EXAMPLE v1)"


# mutants SM47, SM98
def test_six_failed_claims_are_all_listed_with_no_more_line_and_no_none_line():
    text = summary.render(page_data(failed_claims=failed_claims(6)))
    assert section(text, "Claims that failed") == [failed_line(i) for i in range(1, 7)]


# mutants SU19, SM49
def test_twelve_claims_that_were_not_checked_are_listed_in_full_with_no_more_count():
    text = summary.render(page_data(claims_not_checked=[f"N{i}" for i in range(1, 13)]))
    assert section(text, "Claims that failed") == [
        "- None Contradicted, Outdated or Disputed.",
        "- Not checked: N1, N2, N3, N4, N5, N6, N7, N8, N9, N10, N11, N12.",
    ]


def gate_problems(count: int) -> list[dict]:
    return [{"gate": f"G{i}", "kind": "proceed_if", "criterion": f"EXAMPLE criterion {i}",
             "issues": ["gate has no owner"]} for i in range(1, count + 1)]


# mutants SM101, SM103
def test_three_gate_problems_are_spelled_out_with_no_none_line_and_no_more_count():
    three = "; ".join(
        f"G{i} proceed_if \u201cEXAMPLE criterion {i}\u201d (gate has no owner)" for i in (1, 2, 3))
    text = summary.render(page_data(gate_problems=gate_problems(3), gates_checked=5))
    assert section(text, "Red flags") == [f"- **Gate criteria**: 3 of 5 have problems: {three}."]


# mutant SM106
def test_a_single_engine_warning_is_printed_without_a_more_count():
    text = summary.render(page_data(engine_warnings=["EXAMPLE warning one"]))
    assert section(text, "Verification log")[-1] == "- engine warnings: 1 (EXAMPLE warning one)"


NOT_SAFE = "**Best on the numbers, not yet safe to act on:** "


# mutant SM79
def test_not_yet_safe_line_counts_failed_and_unverifiable_claims_separately():
    lines = recommendation(failed_claims=failed_claims(1),
                           unverifiable_claims=[{"claim": "C8"}, {"claim": "C9"}])
    assert lines[-1] == (
        NOT_SAFE + "1 failed claim, 2 unverifiable claims, 0 claims not checked, "
        "0 unanchored cost lines, 0 red flags.")


# mutant SM78
def test_not_yet_safe_line_is_printed_when_only_a_check_was_skipped():
    assert recommendation(registry_loaded=False)[-1] == (
        NOT_SAFE + "0 failed claims, 0 unverifiable claims, 0 claims not checked, "
        "0 unanchored cost lines, 0 red flags, source registry not loaded.")


def matrix_row(option: str, **changes) -> dict:
    row = {"option": option, "full_cost_p50": 1000.0, "full_cost_p80": 1200.0, "peak_fte": 2.0,
           "authorization_month": 7, "downside_probability": 0.3, "downside_npv_p80": -500.0,
           "ev_p50": -100.0}
    row.update(changes)
    return row


def program_line(label: str) -> str:
    return (f"{label}: cost 1,000 (P50) to 1,200 (P80), peak 2.0 FTE, authorization in "
            "month 7. Downside: 30% chance of NPV -500.")


TIED = {"ties": {"p50": ["A", "B"], "p80": [], "any": True},
        "ev_table": [ev_row("A", -100.0, -120.0, True, True), ev_row("B", -100.0, -170.0, True)]}
TIE_LINE = ("**Tie: the numbers do not pick one option.** At P50 cost A and B tie "
            "(EV -100 each); at P80 cost A is best (EV -120).")


# mutants SM82, SM83
def test_tie_at_p50_cost_only_names_the_single_best_at_p80_and_notes_cost_risk_when_unstable():
    assert recommendation(**TIED) == [TIE_LINE]
    unstable = recommendation(**TIED, recommended={
        "p50": "A", "p80": "B", "stable": False, "ev_p50": -100.0, "ev_p80": -120.0})
    assert unstable == [TIE_LINE + " The choice turns on cost risk."]


# mutant SM06
def test_at_most_three_tied_full_program_lines_are_printed():
    lines = recommendation(**TIED, tied_rows=[matrix_row(o) for o in "ABCD"])
    assert lines == [TIE_LINE] + [program_line(f"Full program ({o}, tied)") for o in "ABC"]


def question(rank: int, uncertainty: str, value: float) -> dict:
    return {"rank": rank, "uncertainty": uncertainty, "name": f"EXAMPLE {uncertainty}",
            "evpi": value, "who_can_confirm": "EXAMPLE confirmer",
            "evidence_needed": "EXAMPLE evidence"}


ASK = "Ask EXAMPLE confirmer; evidence: EXAMPLE evidence."


# mutant SM92
def test_a_question_worth_something_only_at_p80_cost_is_still_asked():
    text = summary.render(page_data(questions=[question(1, "U1", 0.0)],
                                    questions_p80={"U1": 250.0}))
    assert section(text, "Ask first") == [
        f"1. **U1** EXAMPLE U1: worth up to 0 at P50 cost (250 at P80 cost). {ASK}"]


# mutants SM94, SM95
def test_a_question_worth_nothing_is_left_out_and_the_ones_not_shown_are_counted():
    text = summary.render(page_data(
        questions=[question(1, "U1", 500.0), question(2, "U2", 0.0)],
        questions_p80={"U1": 400.0, "U2": 0.0}, questions_not_shown=2))
    assert section(text, "Ask first") == [
        f"1. **U1** EXAMPLE U1: worth up to 500 at P50 cost (400 at P80 cost). {ASK} "
        "2 more questions in `decision.md`."]


# mutant SU28
def test_a_page_two_lines_too_long_is_cut_to_exactly_sixty_lines():
    """The clean page is 32 lines. Here it gains: the fast banner and its blank line (2),
    the full-program line (1), two switch sentences (2), the not-yet-safe line (1), three
    questions in place of one line (2), an Unverifiable and a Not-checked line (2), 6 failed
    claims and a pointer in place of one line (6), 5 unanchored lines and a pointer in
    place of one line (5), 6 red flags, a pointer and the gate line in place of one line
    (7), and a not-checked and a warnings line in the log (2): 62 lines. The longest list
    is cut first, so the failed claims go to 5 (61 lines), then the red flags to 5 (60)."""
    text = summary.render(page_data(
        fast=True, recommended_row=matrix_row("A"),
        switch_points=[switch(0.35, "B", "A"), switch(0.7, "A", "B")],
        questions=[question(1, "U1", 300.0), question(2, "U2", 200.0),
                   question(3, "U3", 100.0)],
        failed_claims=failed_claims(10), unverifiable_claims=[{"claim": "C11"}],
        claims_not_checked=["N1"],
        unanchored=[{"model": "m", "line": f"L{i}", "reason": "EXAMPLE reason"}
                    for i in range(10)],
        red_flags=[{"model": "m", "flag": f"flag_{i}", "evidence": "EXAMPLE evidence"}
                   for i in range(10)],
        gate_problems=gate_problems(1), engine_warnings=["EXAMPLE warning"],
    ))
    assert len(text.splitlines()) == 60


# ---------------------------------------------------------------- scripts/summary.py: collect


# mutants SM08, SM09, SM10
@pytest.mark.parametrize("owner", ["TBC", "?", "NA"])
def test_placeholder_owner_makes_a_cost_line_unanchored(owner):
    data = flat_cost("m", 100)
    data["assumptions"][1]["owner"] = owner
    assert summary.unanchored_lines(CostModel.model_validate(data)) == [
        {"model": "m", "line": "L1", "reason": "assumption A1 has no owner"}]


# mutant SM13
def test_an_owner_set_to_a_placeholder_with_spaces_after_loading_is_still_a_placeholder():
    model = CostModel.model_validate(flat_cost("m", 100))
    model.assumptions[1].owner = "  TBD  "
    assert summary.unanchored_lines(model) == [
        {"model": "m", "line": "L1", "reason": "assumption A1 has no owner"}]


# mutant SU22
def test_revenue_line_resting_on_an_assumption_nobody_owns_is_unanchored():
    data = flat_cost("m", 100, revenue=[
        {"id": "R1", "customer": "EXAMPLE Agency", "acv": 1200, "p_stage": 0.5, "ramp": [1.0],
         "earliest_month": 1, "depends_on_authorization": False, "assumption": "REV"}])
    data["assumptions"].append(
        {"id": "REV", "text": "EXAMPLE", "owner": "TBD", "basis": "EXAMPLE", "range": [0, 1],
         "who_can_confirm": "EXAMPLE"})
    assert summary.unanchored_lines(CostModel.model_validate(data)) == [
        {"model": "m", "line": "R1", "reason": "assumption REV has no owner"}]


def engine_output(path: Path, registry=None, use_factcheck: bool = False) -> Path:
    """Run the engine on a record and write its reports into <record folder>/out."""
    out = path.parent / "out"
    factcheck = out / "factcheck.json" if use_factcheck else None
    dt.write_reports(dt.run(path, registry, factcheck), out)
    return out


def unstable_case(folder: Path) -> Path:
    """A costs (0, 100, 500): 150 at P50 cost and 150 + 0.8416 * 500 / 6 = 220.14 at P80.
    B depends on U1 (0.3): By costs 0 and Bn costs 300, so B = -0.7 * 300 = -210 at both.
    At P50 cost A (-150) is best; at P80 cost B (-210) is, ahead of A (-220.14)."""
    return write_case(
        folder, ["A", "B"], [unc("U1", 0.3)],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
        {"A": (0, 100, 500), "By": 0, "Bn": 300},
    )


# mutant SM34
def test_the_runner_up_is_not_the_recommended_option_itself(tmp_path):
    path = unstable_case(tmp_path)
    data = summary.collect(path, engine_output(path))
    assert (data["recommended_row"]["option"], data["runner_up_row"]["option"]) == ("A", "B")


# mutant SM36
def test_of_the_questions_not_shown_only_those_worth_something_are_counted(tmp_path):
    """decision.json is given five P50 rows worth 500, 400, 300, 200 and 0: three are
    shown, and of the two left only the one worth 200 is a question."""
    path = unstable_case(tmp_path)
    out = engine_output(path)
    stored = json.loads((out / "decision.json").read_text())
    values = {"U1": 500.0, "U2": 400.0, "U3": 300.0, "U4": 200.0, "U5": 0.0}
    stored["evpi"]["p50"] = [question(rank, uid, value)
                             for rank, (uid, value) in enumerate(values.items(), start=1)]
    (out / "decision.json").write_text(json.dumps(stored))
    assert summary.collect(path, out)["questions_not_shown"] == 1


# mutant SM33
def test_tied_rows_are_the_options_tied_at_p50_cost(tmp_path):
    """A costs 100. B costs (40, 100, 160): 100 at P50 cost, so they tie there; at P80
    cost B is 100 + 0.8416 * 120 / 6 = 116.83 and A is best alone."""
    path = write_case(tmp_path, ["A", "B"], [], [D("D1", ["A", "B"]), T("A"), T("B")],
                      {"A": 100, "B": (40, 100, 160)})
    data = summary.collect(path, engine_output(path))
    assert data["ties"] == {"p50": ["A", "B"], "p80": [], "any": True}
    assert [row["option"] for row in data["tied_rows"]] == ["A", "B"]


# mutant SM30
def test_cost_line_anchored_to_a_source_missing_from_the_registry_is_collected(tmp_path):
    model = flat_cost("A", 100)
    del model["lines"][0]["assumption"]
    model["lines"][0]["anchor"] = "missing-source"
    path = write_case(tmp_path, ["A", "B"], [], [D("D1", ["A", "B"]), T("A"), T("B")],
                      {"A": model, "B": 200})
    registry = registry_of("known")
    data = summary.collect(path, engine_output(path, registry), registry)
    assert data["unanchored"] == [
        {"model": "A", "line": "L1",
         "reason": "anchor 'missing-source' is not in the source registry"}]


def sourced_case(folder: Path) -> Path:
    """Like the others, but the probability of U1 names a source, 'known'."""
    return write_case(
        folder, ["A", "B"], [unc("U1", 0.3, basis="source:known")],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
        {"A": 100, "By": 0, "Bn": 300},
    )


SUPPORTED = {"claim_id": "U1", "verdict": "Supported", "rationale": "EXAMPLE rationale",
             "check_status": "machine-checked", "tier": "T2", "source_id": "known",
             "url": "https://example.gov/known",
             "quote": "EXAMPLE: the source gives 30%.",
             "source_version": "EXAMPLE version label", "retrieved_at": "2026-12-05T10:00:00Z"}
UNVERIFIABLE = {"claim_id": "U1", "verdict": "Unverifiable", "rationale": "EXAMPLE rationale",
                "check_status": "needs user confirmation"}


def write_factcheck(out: Path, verdicts: list[dict]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "factcheck.json").write_text(json.dumps(
        {"decision_id": "example-case", "as_of": "2026-12-05",
         "sources_checked_on": "2026-12-05", "verdicts": verdicts}))


# mutant SM25
def test_refuses_an_engine_result_that_calls_a_probability_checked_when_no_verdict_does(tmp_path):
    """The engine ran while a verdict supported U1; the fact check was then redone and
    U1 came out Unverifiable."""
    path = sourced_case(tmp_path)
    registry = registry_of("known")
    write_factcheck(tmp_path / "out", [SUPPORTED])
    out = engine_output(path, registry, use_factcheck=True)
    write_factcheck(out, [UNVERIFIABLE])
    with pytest.raises(ValueError, match="disagree on whether the sourced probability of U1"):
        summary.collect(path, out, registry)


# ---------------------------------------------------------------- scripts/summary.py: command line


def registry_file(folder: Path, *ids: str) -> Path:
    path = folder / "registry.yaml"
    path.write_text(yaml.safe_dump(registry_of(*ids).model_dump(mode="json"), sort_keys=False))
    return path


def anchored_case(folder: Path, anchor: str) -> Path:
    """Two sure things; A's one cost line is anchored to `anchor` instead of an assumption."""
    model = flat_cost("A", 100)
    del model["lines"][0]["assumption"]
    model["lines"][0]["anchor"] = anchor
    return write_case(folder, ["A", "B"], [], [D("D1", ["A", "B"]), T("A"), T("B")],
                      {"A": model, "B": 200})


# mutant SM113
def test_fast_flag_is_carried_into_the_json_output(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    path = unstable_case(tmp_path)
    out = engine_output(path)
    code = summary.main([str(path), str(out), "--json", "--fast",
                         "--registry", str(tmp_path / "none.yaml")])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert data["fast"] is True


# mutant SM117
def test_unanchored_switch_checks_anchors_against_the_registry(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    path = anchored_case(tmp_path, "missing-source")
    registry = str(registry_file(tmp_path, "known"))
    reason = "anchor 'missing-source' is not in the source registry"
    assert summary.main([str(path), "--unanchored", "--registry", registry]) == 0
    assert capsys.readouterr().out.splitlines() == [f"A L1: {reason}", "1 unanchored line(s)"]


# mutant SM116
def test_the_shipped_registry_is_used_when_no_registry_is_named(tmp_path, monkeypatch, capsys):
    """'qa-not-a-real-source' is not an id in references/source-registry.yaml."""
    monkeypatch.chdir(tmp_path)
    path = anchored_case(tmp_path, "qa-not-a-real-source")
    assert summary.main([str(path), "--unanchored"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "A L1: anchor 'qa-not-a-real-source' is not in the source registry",
        "1 unanchored line(s)"]


# mutant SM111
def test_the_reports_folder_is_required_unless_only_unanchored_lines_are_asked_for(
        tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    path = two_sure_things(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        summary.main([str(path), "--registry", str(tmp_path / "none.yaml")])
    assert stopped.value.code == 2
    assert "folder is required unless --unanchored is given" in capsys.readouterr().err
