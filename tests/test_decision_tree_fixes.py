"""Decision tree engine: the fixes from the independent review.

Every expected value is hand-computed; the working is in the comment or docstring next
to it. The records are EXAMPLE cases built by tests/tree_cases.py.
"""

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas import DecisionRecord
from schemas.loader import load_decision_record, load_yaml
from schemas.registry import load_registry
from scripts import decision_tree as dt
from tree_cases import C, D, T, in_memory, nested_p80, one_chance, record_dict, unc, write_case

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "quickstart" / "decision.yaml"
BUILD_VS_BUY = ROOT / "examples" / "kestrel" / "decision.yaml"


def levels(payoffs: dict, p80: dict | None = None) -> dict:
    return {"p50": payoffs, "p80": p80 or payoffs}


# --- 4. one uncertainty, one set of probabilities; EVPI is never negative ---------------


def different_tails() -> dict:
    """U1 has three outcomes. Node A gives them 0.2 / 0.3 / 0.5, node B 0.2 / 0.7 / 0.1."""
    return record_dict(
        "example-different-tails", ["A", "B"], [unc("U1", 0.2)],
        [D("D1", ["A", "B"]),
         C("A", "U1", ["A1", "A2", "A3"], [0.2, 0.3, 0.5]), T("A1"), T("A2"), T("A3"),
         C("B", "U1", ["B1", "B2", "B3"], [0.2, 0.7, 0.1]), T("B1"), T("B2"), T("B3")],
    )


def test_one_uncertainty_with_two_probability_sets_is_rejected_naming_both_nodes():
    with pytest.raises(ValidationError) as caught:
        DecisionRecord.model_validate(different_tails())
    assert (
        "uncertainty U1: chance nodes A and B give it different probabilities "
        "([0.2, 0.3, 0.5] and [0.2, 0.7, 0.1]); one uncertainty has one set of probabilities"
    ) in str(caught.value)


def test_one_uncertainty_with_two_outcome_counts_is_rejected_naming_both_nodes():
    data = record_dict(
        "example-outcome-counts", ["A", "B"], [unc("U1", 0.2)],
        [D("D1", ["A", "B"]),
         C("A", "U1", ["A1", "A2", "A3"], [0.2, 0.3, 0.5]), T("A1"), T("A2"), T("A3"),
         C("B", "U1", ["B1", "B2"]), T("B1"), T("B2")],
    )
    with pytest.raises(ValidationError) as caught:
        DecisionRecord.model_validate(data)
    assert "uncertainty U1: chance nodes A and B give it 3 and 2 outcomes" in str(caught.value)


def test_negative_value_of_information_is_an_internal_error_that_stops_the_run():
    """The record is made inconsistent after validation, to reach the guard.

    Payoffs: A1 -100, A2 -400, A3 -900; B1 -500, B2 -100, B3 -1000.
        EV(A) = 0.2*-100 + 0.3*-400 + 0.5*-900  = -590
        EV(B) = 0.2*-500 + 0.7*-100 + 0.1*-1000 = -270      -> decide now: -270
    Knowing U1, weighted with node A's probabilities:
        0.2*max(-100,-500) + 0.3*max(-400,-100) + 0.5*max(-900,-1000) = -20 - 30 - 450 = -500
        EVPI = -500 - (-270) = -230, which cannot be.
    """
    data = different_tails()
    data["tree"][5]["probabilities"] = [0.2, 0.3, 0.5]
    record = DecisionRecord.model_validate(data)
    record.node("B").probabilities = [0.2, 0.7, 0.1]
    payoffs = {"A1": -100.0, "A2": -400.0, "A3": -900.0, "B1": -500.0, "B2": -100.0, "B3": -1000.0}
    assert dt.rollback(record, payoffs)["ev"] == pytest.approx(-270.0)
    with pytest.raises(dt.TreeInternalError, match="came out negative"):
        dt.evpi(record, payoffs, "U1")


def test_internal_error_exits_1_and_says_so(monkeypatch, capsys):
    def broken(*args, **kwargs):
        raise dt.TreeInternalError("EXAMPLE impossible result")

    monkeypatch.setattr(dt, "run", broken)
    assert dt.main([str(SAMPLE)]) == 1
    assert "Internal error; the run has stopped" in capsys.readouterr().err


# --- 5. the same uncertainty twice on one path ------------------------------------------


def test_same_uncertainty_twice_on_one_path_is_rejected():
    data = record_dict(
        "example-repeat", ["A", "B"], [unc("U1", 0.5)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), C("Ay", "U1", ["Ayy", "Ayn"]),
         T("Ayy"), T("Ayn"), T("An"), T("B")],
    )
    with pytest.raises(ValidationError) as caught:
        DecisionRecord.model_validate(data)
    assert (
        "uncertainty U1: chance node Ay is below chance node A, which already resolves it; "
        "an uncertainty can appear only once on a path"
    ) in str(caught.value)


def test_same_uncertainty_on_two_separate_branches_is_still_allowed():
    record = in_memory(
        ["A", "B"], [unc("U1", 0.5)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), T("Ay"), T("An"),
         C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
    )
    # EV(A) = 0.5*10 + 0.5*-10 = 0; EV(B) = 0.5*4 + 0.5*0 = 2
    assert dt.rollback(record, {"Ay": 10.0, "An": -10.0, "By": 4.0, "Bn": 0.0})["options"] == {
        "A": 0.0, "B": 2.0}


# --- 6 and 7. ties ----------------------------------------------------------------------


def tie_record(order=("A", "B"), p: float = 0.5) -> DecisionRecord:
    return in_memory(
        list(order), [unc("U1", p)],
        [D("D1", list(order)), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
    )


# EV(B) = 0.5 * 0 + 0.5 * -1000 = -500 = EV(A): an exact tie.
TIE = {"A": -500.0, "By": 0.0, "Bn": -1000.0}


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A")])
def test_rollback_reports_every_tied_option_whatever_the_order(order):
    rolled = dt.rollback(tie_record(order), TIE)
    assert rolled["options"] == {"A": -500.0, "B": -500.0}
    assert rolled["best_set"] == ["A", "B"]
    assert rolled["ties"] == {"D1": ["A", "B"]}
    assert rolled["best"] == "A"
    assert rolled["ev"] == -500.0


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A")])
def test_analysis_marks_every_tied_option_best_and_says_it_is_a_tie(order):
    result = dt.analyse(tie_record(order), levels(TIE))
    assert result["ties"] == {"p50": ["A", "B"], "p80": ["A", "B"], "any": True}
    assert all(row["best_at_p50"] and row["best_at_p80"] for row in result["ev_table"])
    assert result["recommended"] == {
        "p50": "A", "p80": "A", "stable": True, "ev_p50": -500.0, "ev_p80": -500.0}
    report = dt.render_markdown(result)
    assert "At P50 cost **A** and **B** tie (EV -500 each)." in report
    assert "At P80 cost **A** and **B** tie (EV -500 each)." in report
    assert "the best option is" not in report
    assert "| A | EXAMPLE option A | -500 | -500 | tie |" in report
    assert "| B | EXAMPLE option B | -500 | -500 | tie |" in report
    assert "A and B tie at P50 cost" in dt.render(result)


def test_no_tie_means_an_empty_tie_list():
    # EV(B) = 0.5 * 0 + 0.5 * -1000 = -500 against A at -500.40: 40 cents is a real gap.
    result = dt.analyse(tie_record(), levels({"A": -500.4, "By": 0.0, "Bn": -1000.0}))
    assert result["ties"] == {"p50": [], "p80": [], "any": False}
    assert result["recommended"]["p50"] == "B"
    assert [row["best_at_p50"] for row in result["ev_table"]] == [False, True]


def test_tie_at_one_cost_level_names_the_option_that_is_best_at_both():
    """P50: A -500, B -500 (tie). P80: B = 0.5*-100 + 0.5*-1000 = -550, so A alone.
    A is best at both levels, so the answer is stable and it is A."""
    p80 = {"A": -500.0, "By": -100.0, "Bn": -1000.0}
    result = dt.analyse(tie_record(("B", "A")), levels(TIE, p80))
    assert result["ties"] == {"p50": ["A", "B"], "p80": [], "any": True}
    assert result["recommended"]["p50"] == result["recommended"]["p80"] == "A"
    assert result["recommended"]["stable"] is True
    report = dt.render_markdown(result)
    assert "At P80 cost the best option is **A: EXAMPLE option A** (EV -500)." in report
    assert "| A | EXAMPLE option A | -500 | -500 | tie at P50, at P80 |" in report
    assert "| B | EXAMPLE option B | -500 | -550 | tie at P50 |" in report


BIG = -123456789.12


def test_tie_tolerance_is_relative_to_the_size_of_the_payoffs():
    assert dt.tie_tolerance(100.0, -250.0) == 1e-9           # small values: the floor
    assert dt.tie_tolerance(BIG) == pytest.approx(1.2345678912e-5)   # 1e-13 * 123,456,789.12
    # B = 0.35 * BIG + 0.65 * BIG is BIG on paper; in floating point it is a hair off.
    record = tie_record(("B", "A"), p=0.35)
    payoffs = {"A": BIG, "By": BIG, "Bn": BIG}
    rolled = dt.rollback(record, payoffs)
    assert rolled["best_set"] == ["A", "B"]
    assert dt.switch_points(record, payoffs, "U1") == []
    assert dt.evpi(record, payoffs, "U1") == 0.0


# --- 17. every switch point, however close ----------------------------------------------


def three_options(p: float) -> DecisionRecord:
    return in_memory(
        ["A", "B", "C"], [unc("U1", p)],
        [D("D1", ["A", "B", "C"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn"),
         C("C", "U1", ["Cy", "Cn"]), T("Cy"), T("Cn")],
    )


def found(points: list[dict]) -> list[tuple]:
    return [(round(p["p_switch"], 7), p["below"], p["above"]) for p in points]


def test_two_switch_points_inside_one_thousandth_are_both_found():
    """A = -300.  B = -350.01 + 100p.  C = -400.07 + 200p.
        A = B at p = 50.01 / 100            = 0.5001
        B = C at p = 50.06 / 100            = 0.5006
    Between them B leads (at 0.50035: B = -299.975, A = -300, C = -300.0)."""
    payoffs = {"A": -300.0, "By": -250.01, "Bn": -350.01, "Cy": -200.07, "Cn": -400.07}
    assert found(dt.switch_points(three_options(0.5003), payoffs, "U1")) == [
        (0.5001, "A", "B"), (0.5006, "B", "C")]


def test_three_switch_points_in_order():
    """A = -200.  B = -230 + 90p.  C = -300 + 200p.  E = -500 + 405p.
        A = B: p = 30/90 = 0.3333333;  B = C: p = 70/110 = 0.6363636;
        C = E: p = 200/205 = 0.9756098."""
    record = in_memory(
        ["A", "B", "C", "E"], [unc("U1", 0.1)],
        [D("D1", ["A", "B", "C", "E"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn"),
         C("C", "U1", ["Cy", "Cn"]), T("Cy"), T("Cn"), C("E", "U1", ["Ey", "En"]), T("Ey"),
         T("En")],
    )
    payoffs = {"A": -200.0, "By": -140.0, "Bn": -230.0, "Cy": -100.0, "Cn": -300.0,
               "Ey": -95.0, "En": -500.0}
    assert found(dt.switch_points(record, payoffs, "U1")) == [
        (0.3333333, "A", "B"), (0.6363636, "B", "C"), (0.9756098, "C", "E")]


def test_switch_points_through_a_nested_decision():
    """A: U1 (0.5) -> yes: decide go/stop; no: -400.  go: U2 (0.4) -> 0 or -1000.  stop -300.
    B = -340.
        go = 0.6 * -1000 = -600 < stop, so Ay = -300 and EV(A) = 0.5*-300 + 0.5*-400 = -350.
        U1 = p:  EV(A) = -400 + 100p = -340 at p = 0.6.
        U2 = q:  go = -1000 + 1000q beats stop above q = 0.7; there EV(A) = -700 + 500q,
                 which reaches -340 at q = 0.72.
        EVPI(U2) = 0.4*-200 + 0.6*-340 - (-340) = 56;  EVPI(U1) = 0.5*-300 + 0.5*-340 + 340 = 20.
    """
    record = in_memory(
        ["A", "B"], [unc("U1", 0.5), unc("U2", 0.4)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), D("Ay", ["go", "stop"]),
         C("go", "U2", ["Gy", "Gn"]), T("Gy"), T("Gn"), T("stop"), T("An"), T("B")],
    )
    payoffs = {"Gy": 0.0, "Gn": -1000.0, "stop": -300.0, "An": -400.0, "B": -340.0}
    assert found(dt.switch_points(record, payoffs, "U1")) == [(0.6, "B", "A")]
    assert found(dt.switch_points(record, payoffs, "U2")) == [(0.72, "B", "A")]
    assert dt.evpi(record, payoffs, "U2") == pytest.approx(56.0)
    assert dt.evpi(record, payoffs, "U1") == pytest.approx(20.0)


# --- 8. every option negative, and where each one crosses zero -------------------------


def crossing_record(p: float = 0.2) -> DecisionRecord:
    return in_memory(
        ["A", "B"], [unc("U1", p)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), T("Ay"), T("An"), T("B")],
    )


def test_zero_crossing_of_each_option():
    """EV(A) = 700p - 300(1 - p) = -300 + 1000p: -100 at p = 0.2, zero at p = 0.3.
    B is -50 at every p, so it never crosses."""
    payoffs = {"Ay": 700.0, "An": -300.0, "B": -50.0}
    crossings = dt.zero_crossings(crossing_record(), payoffs, "U1")
    assert crossings["B"] == []
    assert [c["direction"] for c in crossings["A"]] == ["up"]
    assert crossings["A"][0]["p"] == pytest.approx(0.3)

    # The other way round: EV(A) = 700 - 1000p is positive below p = 0.7.
    falling = dt.zero_crossings(crossing_record(), {"Ay": -300.0, "An": 700.0, "B": -50.0}, "U1")
    assert [c["direction"] for c in falling["A"]] == ["down"]
    assert falling["A"][0]["p"] == pytest.approx(0.7)


def test_all_options_negative_flag_and_table():
    payoffs = {"Ay": 700.0, "An": -300.0, "B": -50.0}
    result = dt.analyse(crossing_record(), levels(payoffs))
    assert result["all_options_negative"] == {"p50": True, "p80": True}
    row = result["zero_crossings"]["p50"][0]
    assert (row["option"], row["uncertainty"], row["current_p"]) == ("A", "U1", 0.2)
    assert row["ev_now"] == pytest.approx(-100.0)
    assert row["crossings"][0]["p"] == pytest.approx(0.3)
    report = dt.render_markdown(result)
    assert "Every option has a negative expected value at today's probabilities" in report
    assert "| A | U1 | 0.20 | -100 | 0.300 (positive above) | 0.300 (positive above) |" in report
    assert "| B | U1 | 0.20 | -50 | none | none |" in report
    assert "every option has a negative expected value" in dt.render(result)

    # One option at zero or above: not flagged. EV(B) = 0 here.
    fine = dt.analyse(crossing_record(), levels({"Ay": 700.0, "An": -300.0, "B": 0.0}))
    assert fine["all_options_negative"] == {"p50": False, "p80": False}


def test_build_vs_buy_zero_crossings_come_from_its_payoffs():
    result = dt.run(BUILD_VS_BUY)
    assert result["all_options_negative"] == {"p50": False, "p80": False}   # D is 0
    rows = {row["option"]: row for row in result["zero_crossings"]["p50"]}
    payoffs = result["payoffs"]["p50"]
    for option in ("A", "B", "C"):
        yes, no = payoffs[f"{option}_yes"], payoffs[f"{option}_no"]
        # p * yes + (1 - p) * no = 0  ->  p = -no / (yes - no)
        assert rows[option]["crossings"][0]["p"] == pytest.approx(-no / (yes - no), abs=1e-9)
        assert rows[option]["crossings"][0]["direction"] == "up"
    assert rows["D"]["crossings"] == []
    # 2,510,549 / (2,051,007 + 2,510,549) = 0.5504
    assert rows["A"]["crossings"][0]["p"] == pytest.approx(0.5504, abs=5e-5)


# --- 12. the options matrix at P80 follows the P80 choices -----------------------------


def test_options_matrix_p80_columns_follow_the_p80_choice(tmp_path):
    """risky costs (0, 80, 250): P50 = (0 + 320 + 250)/6 = 95, P80 = 95 + 0.8416*250/6 = 130.07.
    safe, An cost 100.
        P50: Ay picks risky (-95 > -100).  EV(A) = 0.5*-95 + 0.5*-100 = -97.5
        P80: Ay picks safe (-100 > -130.07).  EV(A) = -100
    So at P80 option A ends in safe or An: expected cost 100, worst NPV -100. Following
    the P50 choice instead would give 0.5*130.07 + 0.5*100 = 115.03 and -130.07."""
    result = dt.run(nested_p80(tmp_path))
    row = result["options_matrix"][0]
    assert row["option"] == "A"
    assert row["ev_p50"] == pytest.approx(-97.5)
    assert row["ev_p80"] == pytest.approx(-100.0)
    assert [o["terminal"] for o in row["outcomes"]] == ["risky", "An"]
    assert [o["terminal"] for o in row["outcomes_p80"]] == ["safe", "An"]
    assert row["p80_choices_differ"] is True
    assert row["expected_cost_p50"] == pytest.approx(97.5)
    assert row["expected_cost_p80"] == pytest.approx(100.0)
    assert row["downside_npv_p80"] == pytest.approx(-100.0)
    assert result["options_matrix"][1]["p80_choices_differ"] is False
    assert "At P80 cost a nested decision makes a different choice for A" in dt.render_markdown(result)


# --- 13 and 2. cost models: cost_ref against payoff_ref, the union, and hashes ---------


def test_terminal_whose_model_is_not_the_options_cost_ref_is_a_validation_problem(tmp_path):
    path = write_case(
        tmp_path, "example-mismatch", ["A", "B"], [unc("U1", 0.5)],
        [D("D1", ["A", "B"]), T("A", "costs/Other.yaml#base"), C("B", "U1", ["By", "Bn"]),
         T("By"), T("Bn")],
        {"A": 100, "Other": 100, "By": 0, "Bn": 200}, cost_refs={"A": "costs/A.yaml"},
    )
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.run(path)
    assert caught.value.problems == [
        "terminal A: its payoff comes from cost model costs/Other.yaml, which is not "
        "option A's cost_ref costs/A.yaml"
    ]


def test_inputs_list_every_cost_model_with_its_hash(tmp_path):
    path = one_chance(tmp_path, "example-inputs", 0.5, {"A": 100, "By": 0, "Bn": 200},
                      cost_refs={"A": "./costs/A.yaml"})
    result = dt.run(path)
    models = result["inputs"]["cost_models"]
    assert [(m["path"], m["used_by"]) for m in models] == [
        ("costs/A.yaml", ["option A", "terminal A"]),
        ("costs/By.yaml", ["terminal By"]),
        ("costs/Bn.yaml", ["terminal Bn"]),
    ]
    for model in models:
        content = (tmp_path / model["path"]).read_bytes()
        assert model["sha256"] == hashlib.sha256(content).hexdigest()
    assert result["inputs"]["record"] == {
        "file": "decision.yaml", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    assert "Cost models read: `costs/A.yaml`, `costs/By.yaml`, `costs/Bn.yaml`." in (
        dt.render_markdown(result))


def test_stale_inputs_names_what_changed(tmp_path):
    path = one_chance(tmp_path, "example-stale", 0.5, {"A": 100, "By": 0, "Bn": 200})
    record = load_decision_record(path)
    inputs = dt.run(path)["inputs"]
    assert dt.stale_inputs(inputs, record, path) == []
    assert dt.stale_inputs(None, record, path) == [
        "it carries no input hashes (written by an older engine)"]

    model = tmp_path / "costs" / "By.yaml"
    model.write_text(model.read_text() + "\n# EXAMPLE edit\n")
    assert dt.stale_inputs(inputs, record, path) == [
        "cost model costs/By.yaml has changed since the engine ran"]

    path.write_text(path.read_text() + "\n# EXAMPLE edit\n")
    assert dt.stale_inputs(inputs, record, path) == [
        "the decision record decision.yaml has changed since the engine ran",
        "cost model costs/By.yaml has changed since the engine ran",
    ]


def test_shipped_examples_read_these_cost_models():
    assert [m["path"] for m in dt.run(SAMPLE)["inputs"]["cost_models"]] == [
        "costs/A.yaml", "costs/B.yaml"]
    assert [m["path"] for m in dt.run(BUILD_VS_BUY)["inputs"]["cost_models"]] == [
        "costs/program.yaml", "costs/defer.yaml"]


# --- 9 and 10. a probability that names a source; the registry -------------------------


def sourced_case(folder: Path) -> Path:
    path = one_chance(folder, "example-sourced", 0.8, {"A": 100, "By": 0, "Bn": 200})
    data = load_yaml(path)
    data["uncertainties"][0]["basis"] = "source:fedramp-notices"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def supporting_verdict(**changes) -> dict:
    verdict = {
        "claim_id": "U1", "verdict": "Supported", "rationale": "EXAMPLE rationale",
        "check_status": "machine-checked", "tier": "T3", "source_id": "fedramp-notices",
        "url": "https://fedramp.gov/notices/0002",
        "quote": "EXAMPLE: the source states 80 percent.",
        "source_version": "EXAMPLE version label", "retrieved_at": "2026-12-05T10:00:00Z",
    }
    verdict.update(changes)
    return verdict


def write_factcheck(folder: Path, verdicts: list[dict], decision_id="example-sourced") -> Path:
    path = folder / "factcheck.json"
    path.write_text(json.dumps({"decision_id": decision_id, "as_of": "2026-12-05",
                                "sources_checked_on": "2026-12-05", "verdicts": verdicts}))
    return path


def test_named_source_that_nothing_checked_is_not_presented_as_sourced(tmp_path):
    result = dt.run(sourced_case(tmp_path), load_registry())
    assert result["uncertainties"][0]["basis_checked"] is False
    assert result["evpi"]["p50"][0]["basis_checked"] is False
    assert result["warnings"] == [
        "uncertainty U1: its basis names source:fedramp-notices, but no fact-check verdict "
        "supports the probability; treat it as an assumption"
    ]
    report = dt.render_markdown(result)
    assert "| source:fedramp-notices (named, not checked: treat as an assumption) |" in report


def test_named_source_counts_once_a_verdict_supports_it(tmp_path):
    path = sourced_case(tmp_path)
    factcheck = write_factcheck(tmp_path, [supporting_verdict()])
    result = dt.run(path, load_registry(), factcheck)
    assert result["uncertainties"][0]["basis_checked"] is True
    assert result["warnings"] == []
    assert "| source:fedramp-notices (supported by the fact check) |" in dt.render_markdown(result)


@pytest.mark.parametrize(
    "verdict",
    [
        supporting_verdict(source_id="nist-sp-800-53"),      # another source
        supporting_verdict(verdict="Outdated"),              # not Supported
        supporting_verdict(claim_id="C1"),                   # about another claim
    ],
)
def test_other_verdicts_do_not_support_the_probability(tmp_path, verdict):
    path = sourced_case(tmp_path)
    result = dt.run(path, load_registry(), write_factcheck(tmp_path, [verdict]))
    assert result["uncertainties"][0]["basis_checked"] is False


def test_fact_check_for_another_decision_is_not_used(tmp_path):
    path = sourced_case(tmp_path)
    factcheck = write_factcheck(tmp_path, [supporting_verdict()], decision_id="example-other")
    result = dt.run(path, load_registry(), factcheck)
    assert result["uncertainties"][0]["basis_checked"] is False
    assert (
        "factcheck.json is for decision 'example-other', not 'example-sourced'; it was not used"
    ) in result["warnings"]


def test_cli_reads_the_fact_check_in_the_out_folder_and_refuses_a_missing_one(tmp_path, capsys):
    path = sourced_case(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    write_factcheck(out, [supporting_verdict()])
    assert dt.main([str(path), "--out", str(out)]) == 0
    stored = json.loads((out / "decision.json").read_text())
    assert stored["uncertainties"][0]["basis_checked"] is True
    capsys.readouterr()
    assert dt.main([str(path), "--factcheck", str(tmp_path / "none.json")]) == 1
    assert "none.json not found" in capsys.readouterr().err


def test_owned_assumption_has_no_checked_flag():
    result = dt.run(BUILD_VS_BUY)
    assert result["uncertainties"][0]["basis_checked"] is None
    assert result["warnings"] == []


def test_missing_registry_is_an_error_when_a_basis_names_a_source(tmp_path, capsys):
    path = sourced_case(tmp_path)
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.run(path)
    assert caught.value.problems == [
        "uncertainty U1: basis names source 'fedramp-notices' but no source registry was "
        "loaded, so it cannot be checked"
    ]
    assert dt.main([str(path), "--registry", str(tmp_path / "none.yaml")]) == 1
    assert "source registry not found" in capsys.readouterr().err


def test_registry_loaded_is_recorded_and_a_missing_one_is_warned_about(tmp_path, capsys):
    assert dt.run(SAMPLE)["registry_loaded"] is False
    assert dt.run(SAMPLE, load_registry())["registry_loaded"] is True
    assert dt.main([str(SAMPLE), "--registry", str(tmp_path / "none.yaml")]) == 0
    assert "warning: source registry not found" in capsys.readouterr().err


# --- 20. every problem at once, in plain sentences --------------------------------------


def broken_build_vs_buy(tmp_path) -> Path:
    data = load_yaml(BUILD_VS_BUY)
    data["uncertainties"][0]["p"] = 0.6
    data["tree"][1]["probabilities"] = [0.6, 0.5]              # node A: sums to 1.1
    data["tree"][4]["uncertainty"] = "U9"                      # node B: no such uncertainty
    data["tree"].append({"id": "orphan", "type": "terminal", "payoff_ref": "costs/defer.yaml#wait"})
    path = tmp_path / "broken.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


EXPECTED_PROBLEMS = [
    "tree must have exactly one root node, found ['D1', 'orphan']",
    "chance node A: probabilities sum to 1.1, not 1",
    "chance node B: uncertainty U9 is not defined",
]


def test_every_schema_problem_is_listed_at_once(tmp_path):
    with pytest.raises(ValidationError) as caught:
        load_decision_record(broken_build_vs_buy(tmp_path))
    assert dt.plain_problems(caught.value) == EXPECTED_PROBLEMS


def test_cli_prints_plain_sentences_without_the_library_url(tmp_path, capsys):
    assert dt.main([str(broken_build_vs_buy(tmp_path))]) == 1
    err = capsys.readouterr().err
    assert err.splitlines()[0] == "Validation failed; the run has stopped:"
    assert err.splitlines()[1:] == [f"  - {problem}" for problem in EXPECTED_PROBLEMS]
    assert "pydantic" not in err and "Value error" not in err


def test_engine_problems_are_listed_together(tmp_path):
    path = write_case(
        tmp_path, "example-many", ["A", "B"],
        [unc("U1", 0.5, basis="source:not-a-registry-id")],
        [D("D1", ["A", "B"]), T("A", "costs/Other.yaml#base"), C("B", "U1", ["By", "Bn"]),
         T("By", "costs/By.yaml#no_such_scenario"), T("Bn")],
        {"A": 100, "Other": 100, "By": 0, "Bn": 200}, cost_refs={"A": "costs/A.yaml"},
    )
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.run(path, load_registry())
    problems = caught.value.problems
    assert len(problems) == 3
    assert problems[0] == (
        "terminal By: payoff_ref costs/By.yaml#no_such_scenario: scenario 'no_such_scenario' "
        "is not defined in costs/By.yaml"
    )
    assert "uncertainty U1: basis source 'not-a-registry-id' is not in the registry" in problems
    assert (
        "terminal A: its payoff comes from cost model costs/Other.yaml, which is not "
        "option A's cost_ref costs/A.yaml"
    ) in problems


def test_unused_uncertainty_is_warned_about():
    record = in_memory(
        ["A", "B"], [unc("U1", 0.5), unc("U2", 0.9)],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn")],
    )
    result = dt.analyse(record, levels({"A": -100.0, "By": 0.0, "Bn": -150.0}))
    assert result["warnings"] == [
        "uncertainty U2 is declared but no chance node uses it, so it has no effect on any figure"
    ]
    assert "> Warning: uncertainty U2 is declared but no chance node uses it" in (
        dt.render_markdown(result))


# --- 14. probabilities as text ----------------------------------------------------------


@pytest.mark.parametrize(
    "value, text",
    [
        (0.35, "0.35"), (0.5, "0.50"), (0.125, "0.125"), (0.999, "0.999"), (0.001, "0.001"),
        (0.9996, "0.9996"), (0.99996, "0.99996"), (0.00004, "0.00004"), (0.0, "0.00"),
        (1.0, "1.00"), (1 / 3, "0.3333"),
    ],
)
def test_probability_text_never_rounds_an_inside_value_to_0_or_1(value, text):
    assert dt.fmt_p(value) == text


def test_two_probabilities_are_printed_so_they_can_be_told_apart():
    assert dt.fmt_p_pair(0.354005, 0.35) == ("0.354", "0.350")
    assert dt.fmt_p_pair(0.509614, 0.35) == ("0.51", "0.35")
    assert dt.fmt_p_pair(0.35, 0.35) == ("0.35", "0.35")
    assert dt.fmt_p_pair(0.9995, 0.999) == ("0.9995", "0.9990")


@pytest.mark.parametrize(
    "value, text",
    [(0.65, "65%"), (1.0, "100%"), (0.0, "0%"), (0.999, "99.9%"), (0.0004, "0.04%")],
)
def test_percentages_never_round_an_inside_value_to_0_or_100(value, text):
    assert dt.fmt_pct(value) == text


def test_switch_point_next_to_the_assumed_probability_keeps_its_decimals():
    """A = -100.  B = -154.8 (1 - p).  They meet at p = 1 - 100/154.8 = 0.354005; p now 0.35."""
    record = tie_record(p=0.35)
    result = dt.analyse(record, levels({"A": -100.0, "By": 0.0, "Bn": -154.8}))
    assert result["switch_points"]["p50"][0]["p_switch"] == pytest.approx(0.354005, abs=1e-6)
    assert "| P50 | U1 | 0.35 | A to B | 0.354 |" in dt.render_markdown(result)


# --- 15. gate criteria ------------------------------------------------------------------


@pytest.mark.parametrize(
    "criterion, measurable, measure",
    [
        ("Phase 2 complete", False, "none"),                  # a digit with nothing compared
        ("In order to proceed", False, "none"),               # "order" is not a document here
        ("Planning is on track", False, "none"),              # "plan" inside another word
        ("A report", False, "none"),                          # a document with no state
        ("Revenue of at least 3 agencies", True, "number"),
        ("Margin >= 10%", True, "number"),
        ("No more than 2 open findings", True, "number"),
        ("Budget approval granted", True, "document"),
        ("EXAMPLE: 2 written assessment quotes and 1 written platform quote on file", True,
         "document"),
        ("Decision made by 2027-06-05", True, "date"),
    ],
)
def test_measurable_needs_a_compared_number_a_date_or_a_document_with_a_state(
        criterion, measurable, measure):
    assert dt.is_measurable(criterion) == (measurable, measure)


# --- 16. "-0" and questions worth nothing -----------------------------------------------


def test_minus_zero_is_never_printed():
    assert dt._n(-0.2) == "0"
    assert dt._n(-0.004, 2) == "0.00"
    assert dt._n(-0.6) == "-1"
    assert dt._n(-1234.5) == "-1,234"   # banker's rounding of .5, as Python formats it


def test_says_so_when_no_question_changes_the_choice():
    result = dt.run(SAMPLE)
    assert [row["evpi"] for row in result["evpi"]["p50"]] == [0.0]
    assert "no question changes the choice" in dt.render(result)
    assert "No question changes the choice" in dt.render_markdown(result)
    assert "No question changes the choice" not in dt.render_markdown(dt.run(BUILD_VS_BUY))


# --- 19. the diagram --------------------------------------------------------------------


def test_mermaid_ids_labels_title_and_outcomes():
    record = in_memory(
        ["A", "end"],
        [unc("U1", 0.999, name='Sponsor says "yes" <b>now</b> & more # hash | pipe\nsecond line')],
        [D("D1", ["A", "end"]), T("A"), C("end", "U1", ["By", "Bn"]), T("By"), T("Bn")],
        option_names={"A": 'EXAMPLE "A"', "end": "EXAMPLE end"},
    )
    # EV(end) = 0.999 * 0 + 0.001 * -200000 = -200; A = -100 is best.
    rolled = dt.rollback(record, {"A": -100.0, "By": 0.0, "Bn": -200000.0})
    lines = dt.render_mermaid(record, rolled).splitlines()
    assert lines[:3] == [
        "flowchart LR",
        '    subgraph tree_values["Expected values and best path at P50 cost"]',
        "    direction LR",
    ]
    assert lines[-1] == "    end"
    assert dt.mermaid_ids(record) == {"D1": "D1", "A": "A", "end": "n1", "By": "By", "Bn": "Bn"}
    assert (
        "    n1((\"end<br/>Sponsor says 'yes' #60;b#62;now#60;/b#62; #38; more #35; hash "
        '#124; pipe second line<br/>if true: By; if not: Bn<br/>EV -200"))'
    ) in lines
    assert "    D1 ==>|\"EXAMPLE 'A'\"| A" in lines
    assert '    D1 -->|"EXAMPLE end"| n1' in lines
    assert '    n1 -->|"p = 0.999"| By' in lines
    assert '    n1 -->|"p = 0.001"| Bn' in lines


def test_mermaid_label_escapes():
    assert dt._label('a "b" <c> & #d `e` | f\n g') == (
        "a 'b' #60;c#62; #38; #35;d #96;e#96; #124; f g")


def test_mermaid_three_outcomes_share_decimals_and_name_their_order():
    record = in_memory(
        ["A", "B"], [unc("U1", 0.125)],
        [D("D1", ["A", "B"]), T("A"), C("B", "U1", ["B1", "B2", "B3"], [0.125, 0.385, 0.49]),
         T("B1"), T("B2"), T("B3")],
    )
    # EV(B) = 0.125*0 + 0.385*-100 + 0.49*-200 = -136.5
    rolled = dt.rollback(record, {"A": -100.0, "B1": 0.0, "B2": -100.0, "B3": -200.0})
    assert rolled["options"]["B"] == pytest.approx(-136.5)
    text = dt.render_mermaid(record, rolled)
    assert "outcomes in order: B1, B2, B3" in text
    for line in ('    B -->|"p = 0.125"| B1', '    B -->|"p = 0.385"| B2',
                 '    B -->|"p = 0.490"| B3'):
        assert line in text.splitlines()


def test_mermaid_marks_every_tied_branch():
    lines = dt.render_mermaid(tie_record(), dt.rollback(tie_record(), TIE)).splitlines()
    assert '    D1 ==>|"EXAMPLE option A"| A' in lines
    assert '    D1 ==>|"EXAMPLE option B"| B' in lines


# --- decision.json: keys are only added; the shipped examples keep their figures --------

OLD_KEYS = {"as_of", "decision_id", "ev_table", "evpi", "gates", "mermaid", "options_matrix",
            "owner", "payoffs", "question", "recommended", "switch_points", "uncertainties"}
NEW_KEYS = {"generated_gates", "qualitative", "leveraged_services",  # P12
            "ties", "all_options_negative", "zero_crossings", "warnings", "inputs",
            "registry_loaded"}


def test_decision_json_keeps_every_old_key_and_adds_the_new_ones():
    result = dt.run(BUILD_VS_BUY)
    assert set(result) == OLD_KEYS | NEW_KEYS
    assert set(result["recommended"]) == {"p50", "p80", "stable", "ev_p50", "ev_p80"}
    assert set(result["ev_table"][0]) == {
        "option", "name", "ev_p50", "ev_p80", "best_at_p50", "best_at_p80"}
    assert set(result["switch_points"]["p50"][0]) == {
        "uncertainty", "p_switch", "below", "above", "name", "current_p", "who_can_confirm",
        "evidence_needed"}
    json.dumps(result)    # still plain JSON


def test_shipped_examples_keep_their_figures():
    """The figures the independent evaluator agreed with before these fixes."""
    sample = dt.run(SAMPLE)
    assert {r["option"]: (round(r["ev_p50"], 2), round(r["ev_p80"], 2))
            for r in sample["ev_table"]} == {
        "A": (-2461838.17, -2541539.15), "B": (-132278.53, -142692.35)}
    assert (sample["recommended"]["p50"], sample["recommended"]["p80"]) == ("B", "B")
    assert sample["switch_points"] == {"p50": [], "p80": []}
    assert sample["ties"] == {"p50": [], "p80": [], "any": False}
    assert sample["all_options_negative"] == {"p50": True, "p80": True}

    bvb = dt.run(BUILD_VS_BUY)
    assert {r["option"]: (round(r["ev_p50"], 2), round(r["ev_p80"], 2))
            for r in bvb["ev_table"]} == {
        "A": (-914004.35, -1032200.69), "B": (-833606.62, -952359.58),
        "C": (-885942.23, -1037395.76), "D": (0.0, 0.0)}
    assert bvb["recommended"] == {"p50": "D", "p80": "D", "stable": True, "ev_p50": 0.0,
                                  "ev_p80": 0.0}
    assert round(bvb["evpi"]["p50"][0]["evpi"], 2) == 952665.93
    assert round(bvb["evpi"]["p80"][0]["evpi"], 2) == 859123.01
    assert found(bvb["switch_points"]["p50"]) == [(0.509614, "D", "C")]
    assert found(bvb["switch_points"]["p80"]) == [(0.5430988, "D", "C")]


# --- independent QA review, 2026-12-06 ---------------------------------------------------


def test_a_verdict_for_another_value_of_the_probability_does_not_check_it(tmp_path):
    """QA probe: a verdict saying 80 percent; U1 changed from 0.80 to 0.20 under the
    same decision id. The changed probability must not be reported as checked."""
    path = sourced_case(tmp_path)
    factcheck = write_factcheck(tmp_path, [supporting_verdict()])
    assert dt.run(path, load_registry(), factcheck)["uncertainties"][0]["basis_checked"] is True
    data = load_yaml(path)
    data["uncertainties"][0]["p"] = 0.2
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    result = dt.run(path, load_registry(), factcheck)
    assert result["uncertainties"][0]["basis_checked"] is False
    assert any("does not state p = 0.2" in warning and "run the fact check again" in warning
               for warning in result["warnings"])


@pytest.mark.parametrize("changes, why", [
    ({"check_status": "needs user confirmation"}, "waits on the user's confirmation"),
    ({"source_changed": True, "check_status": "needs user confirmation"}, "the source changed"),
    ({"rationale": "EXAMPLE: no figure here.", "quote": "EXAMPLE quote with no figure"}, "does not state p = 0.8"),
    ({"rationale": "EXAMPLE: the source states 80 percent.", "quote": "EXAMPLE quote with no figure"},
     "the rationale does not count"),
])
def test_a_supported_verdict_that_is_not_settled_does_not_check_the_probability(tmp_path, changes, why):
    path = sourced_case(tmp_path)
    result = dt.run(path, load_registry(), write_factcheck(tmp_path, [supporting_verdict(**changes)]))
    assert result["uncertainties"][0]["basis_checked"] is False
    assert any(why in warning for warning in result["warnings"])


@pytest.mark.parametrize("text, p, found", [
    ("about 80% of them", 0.8, True), ("80 percent", 0.8, True), ("80 per cent", 0.8, True),
    ("a 0.80 chance", 0.8, True), ("p = .8", 0.8, True), ("80.0 %", 0.8, True),
    ("18% and 8 of 10", 0.8, False), ("0.08", 0.8, False), ("2080 percent", 0.8, False),
    ("one in five", 0.2, False), ("20%", 0.2, True),
])
def test_a_probability_is_read_as_a_decimal_or_a_percentage(text, p, found):
    assert dt.states_probability(text, p) is found


def test_payoffs_in_different_currencies_stop_the_run(tmp_path):
    path = one_chance(tmp_path, "example-currency", 0.5, {"A": 100, "By": 90, "Bn": 90})
    data = load_yaml(path)
    models = sorted({node["payoff_ref"].split("#")[0] for node in data["tree"] if node.get("payoff_ref")})
    other = tmp_path / models[-1]
    model = load_yaml(other)
    model["currency"] = "EUR"
    for cost_line in model["lines"]:
        cost_line["unit"] = "EUR"                       # each model is consistent on its own
    other.write_text(yaml.safe_dump(model, sort_keys=False))
    with pytest.raises(dt.TreeValidationError) as stopped:
        dt.run(path)
    assert any("different currencies" in problem and "EUR" in problem and "USD" in problem
               for problem in stopped.value.problems)


def test_a_file_that_changes_while_the_run_reads_it_stops_the_run(tmp_path, monkeypatch):
    """QA probe: a cost changed right after the payoffs were read. Nothing may be published."""
    path = one_chance(tmp_path, "example-race", 0.5, {"A": 100, "By": 0, "Bn": 200})
    data = load_yaml(path)
    model_path = tmp_path / next(node["payoff_ref"].split("#")[0] for node in data["tree"] if node.get("payoff_ref"))
    real = dt.load_payoffs

    def then_edit(record, record_path):
        payoffs = real(record, record_path)
        model_path.write_text(model_path.read_text() + "\n# edited during the run\n")
        return payoffs

    monkeypatch.setattr(dt, "load_payoffs", then_edit)
    with pytest.raises(dt.TreeValidationError) as stopped:
        dt.run(path)
    assert "changed while the run was reading it" in stopped.value.problems[0]


def test_a_rerun_that_stops_moves_the_earlier_result_away(tmp_path, capsys):
    path = one_chance(tmp_path, "example-rerun", 0.5, {"A": 100, "By": 0, "Bn": 200})
    out = tmp_path / "out"
    assert dt.main([str(path), "--out", str(out)]) == 0
    first = (out / "decision.json").read_bytes()
    data = load_yaml(path)
    data["uncertainties"][0]["p"] = 1.1
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    assert dt.main([str(path), "--out", str(out)]) == 1
    assert not (out / "decision.json").exists() and not (out / "decision.md").exists()
    stopped = (out / "stopped.md").read_text()
    assert "No expected value" in stopped and "moved to `previous/" in stopped
    [archived] = list((out / "previous").glob("*/decision.json"))
    assert archived.read_bytes() == first
    # A later good run writes its result and clears the stop note.
    data["uncertainties"][0]["p"] = 0.5
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    assert dt.main([str(path), "--out", str(out)]) == 0
    assert (out / "decision.json").is_file() and not (out / "stopped.md").exists()


# --- Maintainer note, 2026-12-06: one probability, two values ---------------------------------------


def linked_case(tmp_path, value=0.35, rng=(0.2, 0.5), link="A1"):
    path = one_chance(tmp_path, "example-conflict", 0.6, {"A": 100, "By": 0, "Bn": 200})
    data = load_yaml(path)
    data["uncertainties"][0]["assumption"] = link
    data.setdefault("assumptions", []).append({
        "id": "A1", "text": "EXAMPLE: written sponsorship within two quarters", "owner": "EXAMPLE Owner",
        "basis": "EXAMPLE", "range": list(rng), "who_can_confirm": "EXAMPLE contracting officer",
        **({"value": value} if value is not None else {})})
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def test_a_linked_assumption_that_disagrees_stops_the_run_and_names_both_values(tmp_path):
    with pytest.raises(dt.TreeValidationError) as stopped:
        dt.run(linked_case(tmp_path))
    [message] = [p for p in stopped.value.problems if "conflict" in p]
    assert "p = 0.6" in message and "value 0.35" in message and "range 0.2 to 0.5" in message
    assert "neither value was chosen" in message and "EXAMPLE contracting officer can confirm" in message


def test_the_cli_writes_stopped_md_and_no_result_for_a_conflict(tmp_path):
    out = tmp_path / "out"
    assert dt.main([str(linked_case(tmp_path)), "--out", str(out)]) == 1
    assert not (out / "decision.json").exists()
    text = (out / "stopped.md").read_text()
    assert "p = 0.6" in text and "value 0.35" in text and "No expected value" in text


@pytest.mark.parametrize("value, rng, stops", [
    (0.6, (0.5, 0.7), False),      # the same value, inside the range
    (None, (0.5, 0.7), False),     # no value; 0.60 is inside the range
    (None, (0.2, 0.5), True),      # no value; 0.60 is outside the range
    (0.55, (0.5, 0.7), True),      # inside the range, but a different value
])
def test_agreement_means_the_same_value_and_inside_the_range(tmp_path, value, rng, stops):
    path = linked_case(tmp_path, value=value, rng=rng)
    if stops:
        with pytest.raises(dt.TreeValidationError):
            dt.run(path)
    else:
        assert dt.run(path)["decision_id"] == "example-conflict"


def test_a_link_to_an_assumption_the_record_lacks_is_refused(tmp_path):
    with pytest.raises(dt.TreeValidationError) as stopped:
        dt.run(linked_case(tmp_path, link="A9"))
    assert "names assumption A9, which this record does not have" in " ".join(stopped.value.problems)
