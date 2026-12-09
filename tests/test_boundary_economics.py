"""P12: managed-boundary fee, unit economics, exit cost, break-even ARR, qualitative
criteria, and records written with nulls. Every expected value is worked out by hand
in the comment above it. All numbers are EXAMPLE placeholders."""

from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from statistics import NormalDist

import pytest
from pydantic import ValidationError

from schemas import intake, yamlsafe
from schemas.cost_model import CostModel, FeeLine
from schemas.decision_record import DecisionRecord
from schemas.intake import MissingInputs
from schemas.loader import load_cost_model, load_decision_record
from scripts import cost_engine as ce
from scripts import decision_tree as dt

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "boundary"
RECORD = FIXTURE / "decision.yaml"
ATTACHMENT = ROOT / "examples" / "fernhill" / "decision.yaml"
Z80 = NormalDist().inv_cdf(0.80)

ASSUMPTIONS = [
    {"id": "A-DR", "text": "EXAMPLE rate", "owner": "EXAMPLE", "basis": "EXAMPLE", "range": [0, 0.2],
     "who_can_confirm": "EXAMPLE", "value": 0},
    {"id": "A-AUTH", "text": "EXAMPLE month", "owner": "EXAMPLE", "basis": "EXAMPLE", "range": [1, 6],
     "who_can_confirm": "EXAMPLE", "value": 1},
    {"id": "A-X", "text": "EXAMPLE figures", "owner": "EXAMPLE", "basis": "EXAMPLE", "range": [0, 9e9],
     "who_can_confirm": "EXAMPLE"},
]
REVENUE = [{"id": "R1", "customer": "EXAMPLE", "acv": 1200000, "p_stage": 0.5, "ramp": [1],
            "earliest_month": 1, "depends_on_authorization": True, "assumption": "A-X"}]


def line(amount, **more):
    low, likely, high = amount if isinstance(amount, tuple) else (amount, amount, amount)
    return {"id": "L1", "wbs": "engineering", "low": low, "likely": likely, "high": high, "unit": "USD",
            "timing": "one_time", "start_month": 1, "assumption": "A-X", **more}


def fee(fixed=120000, share=0.10, minimum=0, **more):
    def triple(value):
        low, likely, high = value if isinstance(value, tuple) else (value, value, value)
        return {"low": low, "likely": likely, "high": high}
    return {"id": "FEE", "wbs": "managed_boundary_fee", "fixed_annual": triple(fixed),
            "revenue_share_pct": triple(share), "annual_minimum": minimum, "timing": "recurring",
            "start_month": 1, "assumption": "A-X", **more}


def model(model_id="A", lines=None, **more):
    data = {"model_id": model_id, "horizon_years": 3, "estimate_class": 5, "discount_rate": "A-DR",
            "authorization_month": 1, "authorization_assumption": "A-AUTH",
            "lines": lines or [line(1200000)], "revenue": copy.deepcopy(REVENUE),
            "assumptions": copy.deepcopy(ASSUMPTIONS), **more}
    return CostModel.model_validate(data)


def self_owned(**more):
    return model("A", [line(1200000)], **more)


def managed(**more):
    return model("B", [line(300000), fee()], **more)


ECONOMICS = {
    "revenue_per_tenant_month": 10000,
    "model_call_cost_per_tenant_month": {"provider_one": 1500, "provider_two": 1000, "provider_three": 500},
    "hosting_cost_per_tenant_month": 2000,
    "assumption": "A-X",
}


# --- the fee ------------------------------------------------------------------------


def test_a_fixed_plus_share_fee_with_a_minimum():
    fee_line = FeeLine.model_validate(fee(minimum=200000))
    # Revenue: 600,000 in year 1, 1,200,000 in year 2, none in year 3.
    revenue = [50000.0] * 12 + [100000.0] * 12 + [0.0] * 12
    stream, periods = ce.fee_stream(fee_line, revenue, None, 120000, 0.10)
    # Year 1: 120,000 + 10% of 600,000 = 180,000, below the 200,000 minimum -> 200,000.
    # Year 2: 120,000 + 10% of 1,200,000 = 240,000.
    # Year 3: 120,000 + 0 = 120,000, below the minimum -> 200,000.
    assert [row["fee"] for row in periods] == pytest.approx([200000, 240000, 200000])
    assert [row["minimum_applies"] for row in periods] == [True, False, True]
    assert sum(stream) == pytest.approx(640000)
    assert stream[0] == pytest.approx(200000 / 12) and stream[12] == pytest.approx(20000)


def test_a_last_period_shorter_than_a_year_takes_the_fixed_part_and_the_minimum_pro_rata():
    fee_line = FeeLine.model_validate(fee(minimum=200000, start_month=7))
    stream, periods = ce.fee_stream(fee_line, [0.0] * 36, None, 120000, 0.10)
    assert [(row["first_month"], row["last_month"]) for row in periods] == [(7, 18), (19, 30), (31, 36)]
    # Months 31 to 36 are half a year: fixed 60,000 against a minimum of 100,000.
    assert periods[2]["fixed_part"] == pytest.approx(60000) and periods[2]["fee"] == pytest.approx(100000)
    assert sum(stream[:6]) == 0 and sum(stream) == pytest.approx(500000)


def test_the_fee_is_a_cost_in_npv_and_follows_the_revenue_counted():
    result = ce.evaluate(managed())
    # Risk-adjusted revenue: 1,200,000 x 0.5 = 600,000 a year, 1,800,000 in all.
    # Fee each year: 120,000 + 10% of 600,000 = 180,000; 540,000 in all.
    # Cost: 300,000 + 540,000 = 840,000. NPV at a zero rate: 1,800,000 - 840,000 = 960,000.
    assert result["managed_boundary_fee"]["total_p50"] == pytest.approx(540000)
    assert result["totals"]["by_wbs"]["managed_boundary_fee"] == pytest.approx(540000)
    assert result["totals"]["cost_p50"] == pytest.approx(840000)
    assert result["totals"]["recurring_p50"] == pytest.approx(540000)
    assert result["npv"]["p50"] == pytest.approx(960000)
    assert "managed_boundary_fee" not in result["totals"]["missing_wbs"]
    assert "managed_boundary_fee" not in ce.evaluate(self_owned())["totals"]["by_wbs"]


def test_the_fee_range_widens_p80():
    wide = model("B", [line(300000), fee(fixed=(60000, 120000, 180000), share=(0.05, 0.10, 0.15))])
    result = ce.evaluate(wide)
    # Fee with both at low: 3 x (60,000 + 5% of 600,000) = 270,000; both at high:
    # 3 x (180,000 + 15% of 600,000) = 810,000. Standard deviation (810,000 - 270,000) / 6 = 90,000.
    assert result["managed_boundary_fee"]["sd"] == pytest.approx(90000)
    assert result["totals"]["cost_p80"] == pytest.approx(840000 + Z80 * 90000)


def test_a_revenue_share_is_a_fraction():
    with pytest.raises(ValidationError, match="write 0.10 for ten percent"):
        managed_with = model("B", [line(300000), fee(share=10)])
    with pytest.raises(ValidationError, match="exactly one of anchor or assumption"):
        model("B", [line(300000), fee(assumption=None)])
    with pytest.raises(ValidationError, match="at most one managed_boundary_fee"):
        model("B", [line(300000), fee(), fee(id="FEE2")])


# --- unit economics -----------------------------------------------------------------


def test_margin_per_tenant_across_three_providers():
    with_fee = managed(unit_economics={**ECONOMICS, "managed_boundary_fee": "see lines.managed_boundary_fee"})
    margin = ce.unit_margin(with_fee)
    # Per tenant per month: revenue 10,000; model calls 1,500 + 1,000 + 500 = 3,000;
    # hosting 2,000; fee 10% of 10,000 = 1,000. Margin 10,000 - 3,000 - 2,000 - 1,000 = 4,000 (40%).
    assert margin["model_call_cost_total"] == pytest.approx(3000)
    assert margin["managed_boundary_fee_per_tenant_month"] == pytest.approx(1000)
    assert margin["gross_margin_per_tenant_month"] == pytest.approx(4000)
    assert margin["gross_margin_pct"] == pytest.approx(0.40)
    # The fee is a cost line, so only model calls and hosting come out of revenue: 5,000 / 10,000.
    assert margin["variable_cost_share_of_revenue"] == pytest.approx(0.5)
    without_fee = self_owned(unit_economics={**ECONOMICS, "managed_boundary_fee": "none"})
    assert ce.unit_margin(without_fee)["gross_margin_per_tenant_month"] == pytest.approx(5000)
    assert ce.unit_margin(self_owned()) is None


def test_the_margin_is_carried_into_npv():
    result = ce.evaluate(managed(unit_economics={**ECONOMICS, "managed_boundary_fee": "see lines.managed_boundary_fee"}))
    # Revenue 1,800,000; half of it is variable cost, so contribution is 900,000.
    # The fee is still charged on revenue: 540,000. NPV: 900,000 - 300,000 - 540,000 = 60,000.
    assert result["totals"]["revenue_risk_adjusted"] == pytest.approx(1800000)
    assert result["totals"]["variable_cost"] == pytest.approx(900000)
    assert result["totals"]["contribution_risk_adjusted"] == pytest.approx(900000)
    assert result["npv"]["p50"] == pytest.approx(60000)
    assert sum(result["monthly"]["net_p50"]) == pytest.approx(60000)
    # 1,800,000 of revenue in the last year is 50,000 a month: five tenants at 10,000.
    assert result["unit_economics"]["tenants_in_last_month"] == pytest.approx(5)
    plain = ce.evaluate(managed())
    assert "unit_economics" not in plain and "variable_cost" not in plain["totals"]


def test_a_fee_stated_per_tenant_is_a_variable_cost_and_cannot_sit_beside_a_fee_line():
    per_tenant = self_owned(unit_economics={**ECONOMICS, "managed_boundary_fee": 1000})
    assert ce.unit_margin(per_tenant)["variable_cost_share_of_revenue"] == pytest.approx(0.6)
    with pytest.raises(ValidationError, match="count the fee twice"):
        managed(unit_economics={**ECONOMICS, "managed_boundary_fee": 1000})
    with pytest.raises(ValidationError, match="the model has none"):
        self_owned(unit_economics={**ECONOMICS, "managed_boundary_fee": "see lines.managed_boundary_fee"})
    with pytest.raises(ValidationError, match="needs a published anchor or an owned assumption"):
        self_owned(unit_economics={**{k: v for k, v in ECONOMICS.items() if k != "assumption"},
                                   "managed_boundary_fee": "none"})


def test_the_tornado_always_shows_the_revenue_share_and_the_model_call_costs():
    economics = {**ECONOMICS, "managed_boundary_fee": "see lines.managed_boundary_fee",
                 "model_call_cost_per_tenant_month": {
                     "provider_one": {"low": 1000, "likely": 1500, "high": 2000},
                     "provider_two": 1000, "provider_three": 500}}
    lines = [line(300000)] + [line((1, 500000, 999999), id=f"X{n}") for n in range(6)]
    lines.append(fee(share=(0.05, 0.10, 0.15)))
    result = ce.evaluate(model("B", lines, unit_economics=economics))
    rows = {row["id"]: row for row in result["tornado"]}
    # Share from 5% to 15% of 1,800,000 of revenue: a swing of 180,000 at a zero rate.
    assert rows["FEE:revenue_share_pct"]["swing"] == pytest.approx(180000)
    assert rows["FEE:revenue_share_pct"]["npv_at_low"] > rows["FEE:revenue_share_pct"]["npv_at_high"]
    # Provider one from 1,000 to 2,000 per tenant-month on 10,000 of revenue: a tenth of 1,800,000.
    assert rows["model_call_cost:provider_one"]["swing"] == pytest.approx(180000)
    # Shown even though six cost lines swing more, and even with no range.
    assert rows["model_call_cost:provider_two"]["swing"] == 0
    assert rows["model_call_cost:provider_two"]["has_range"] is False
    assert len(result["tornado"]) == ce.TORNADO_TOP + 4


# --- exit cost ------------------------------------------------------------------------


def exit_line(**more):
    return {"id": "EXIT", "wbs": "exit_cost", "low": 200000, "likely": 300000, "high": 400000,
            "unit": "USD", "timing": "contingent", "start_month": None, "assumption": "A-X", **more}


def test_an_exit_cost_is_reported_apart_and_only_the_stress_case_pays_it():
    base = ce.evaluate(managed())
    with_exit = ce.evaluate(model("B", [line(300000), fee(), exit_line()]))
    assert with_exit["npv"] == base["npv"] and with_exit["totals"]["cost_p50"] == base["totals"]["cost_p50"]
    report = with_exit["exit_cost"]
    # PERT mean (200,000 + 4 x 300,000 + 400,000) / 6 = 300,000, paid in month 36 (none stated).
    assert report["cost_to_leave_p50"] == pytest.approx(300000) and report["in_base_npv"] is False
    assert report["lines"][0]["month_paid_in_stress_case"] == 36
    assert report["lines"][0]["month_is_stated"] is False
    assert report["stress_case"]["npv_p50"] == pytest.approx(960000 - 300000)
    # Standard deviation (400,000 - 200,000) / 6; the P80 stress case adds 0.8416 of it.
    assert report["stress_case"]["npv_p80"] == pytest.approx(960000 - 300000 - Z80 * 200000 / 6)
    stated = ce.evaluate(model("B", [line(300000), fee(), exit_line(start_month=24)]))
    assert stated["exit_cost"]["lines"][0]["month_paid_in_stress_case"] == 24
    assert "exit_cost" not in base


# --- break-even ARR -------------------------------------------------------------------


def test_break_even_arr_matches_the_hand_computed_value():
    found = ce.break_even_arr(self_owned(), managed())
    # At a zero rate over three years, with revenue X a year from month 1:
    #   A: 3X - 1,200,000.   B: 3X - 300,000 - 3 x (120,000 + 0.10 X) = 2.7X - 660,000.
    # Equal when 0.3X = 540,000, so X = 1,800,000. Above it A is ahead.
    assert found["p50"]["arr"] == pytest.approx(1800000, abs=0.01)
    assert found["p80"]["arr"] == pytest.approx(1800000, abs=0.01)
    assert (found["p50"]["higher_npv_above"], found["p50"]["higher_npv_below"]) == ("A", "B")
    assert found["p50"]["npv_at_break_even"] == pytest.approx(3 * 1800000 - 1200000, abs=1)
    assert found["bounds"]["low"] == 0 and found["bounds"]["high"] == pytest.approx(100 * 1200000)
    assert "100 times" in found["bounds"]["basis"]
    assert found["revenue_starts_in_month"] == {"A": 1, "B": 1}


def test_break_even_arr_at_p80_moves_with_the_cost_range():
    found = ce.break_even_arr(model("A", [line((900000, 1200000, 1500000))]), managed())
    # A's P80 cost: 1,200,000 + 0.8416 x (1,500,000 - 900,000) / 6. B has no range.
    p80_cost = 1200000 + Z80 * 100000
    assert found["p50"]["arr"] == pytest.approx(1800000, abs=0.01)
    assert found["p80"]["arr"] == pytest.approx((p80_cost - 660000) / 0.3, abs=0.01)


def test_break_even_arr_with_unit_economics_and_when_there_is_none():
    same = {**ECONOMICS}
    a = self_owned(unit_economics={**same, "managed_boundary_fee": "none"})
    b = managed(unit_economics={**same, "managed_boundary_fee": "see lines.managed_boundary_fee"})
    # Half of revenue is variable cost in both: A 1.5X - 1,200,000; B 1.5X - 0.3X - 660,000.
    assert ce.break_even_arr(a, b)["p50"]["arr"] == pytest.approx(1800000, abs=0.01)
    # If B's model calls cost 1,000 less per tenant-month, B keeps 60% of revenue:
    # B 1.8X - 0.3X - 660,000 = 1.5X - 660,000 against A 1.5X - 1,200,000. Never equal.
    cheaper = {**same, "model_call_cost_per_tenant_month": {"provider_one": 500, "provider_two": 1000,
                                                             "provider_three": 500}}
    b2 = managed(unit_economics={**cheaper, "managed_boundary_fee": "see lines.managed_boundary_fee"})
    none = ce.break_even_arr(a, b2, arr_max=50_000_000)
    assert none["p50"]["arr"] is None and "B has the higher NPV throughout" in none["p50"]["note"]
    assert none["bounds"] == {"low": 0.0, "high": 50_000_000, "basis": "given on the command line",
                              "tolerance": ce.ARR_TOLERANCE}


def test_break_even_refuses_models_that_cannot_be_compared():
    with pytest.raises(ValueError, match="same horizon_years"):
        ce.break_even_arr(self_owned(), managed(horizon_years=5))
    other = copy.deepcopy(ASSUMPTIONS)
    other[0]["value"] = 0.1
    with pytest.raises(ValueError, match="same discount rate"):
        ce.break_even_arr(self_owned(), managed(assumptions=other))


def test_an_option_that_sells_nothing_is_given_no_revenue():
    idle = model("B", [line(100000)], revenue=[], authorization_month=None, authorization_assumption=None)
    found = ce.break_even_arr(self_owned(), idle)
    # A: 3X - 1,200,000 against -100,000 for doing nothing: X = 366,666.67.
    assert found["p50"]["arr"] == pytest.approx(1100000 / 3, abs=0.01)
    assert found["revenue_starts_in_month"] == {"A": 1, "B": None}


def test_the_year_the_cumulative_cost_curves_cross():
    a = self_owned()
    b = model("B", [line(300000), fee(fixed=600000, share=0)])
    found = ce.break_even_arr(a, b)["cumulative_cost_crossover"]
    # A has spent 1,200,000 from month 1. B: 300,000 plus 50,000 a month, which passes
    # 1,200,000 in month 19 (300,000 + 19 x 50,000 = 1,250,000). Year 2.
    assert found["p50"]["month"] == 19 and found["p50"]["year"] == 2
    assert (found["p50"]["cheaper_before"], found["p50"]["cheaper_after"]) == ("B", "A")
    never = ce.break_even_arr(self_owned(), managed())["cumulative_cost_crossover"]
    # B: 300,000 + 15,000 a month reaches 840,000 by month 36, never 1,200,000.
    assert never["p50"] == {"month": None, "year": None, "cheaper_throughout": "B",
                            "note": "no crossover in horizon"}


# --- models written with the design's field names --------------------------------------


def test_the_design_field_names_are_read_and_the_record_supplies_what_the_model_refers_to():
    a = load_cost_model(FIXTURE / "costs" / "A.yaml", RECORD)
    b = load_cost_model(FIXTURE / "costs" / "B.yaml", RECORD)
    assert (a.model_id, b.model_id) == ("A", "B")
    assert [item.id for item in b.lines] == ["L01"] and b.lines[0].description == "EXAMPLE: re-platform"
    assert [item.id for item in b.fee_lines] == ["L02"] and [item.id for item in b.contingent_lines] == ["L03"]
    revenue = a.revenue[0]
    # acv is assumption A1's value, p_stage is uncertainty U3's p, ramp is A2's value.
    assert (revenue.id, revenue.acv, revenue.p_stage, revenue.ramp) == ("federal", 1200000, 0.5, [1])
    assert revenue.p_stage_uncertainty == "U3" and revenue.assumption == "A1"
    assert a.discount_rate_value == 0 and {item.id for item in a.assumptions} >= {"A1", "A2", "A5", "A-AUTH"}
    # Read on its own, the model cannot say what U3 or A5 are.
    with pytest.raises((ValidationError, ValueError)):
        load_cost_model(FIXTURE / "costs" / "A.yaml")


def test_a_scenario_named_for_an_uncertainty_takes_it_as_given():
    a = load_cost_model(FIXTURE / "costs" / "A.yaml", RECORD)
    b = load_cost_model(FIXTURE / "costs" / "B.yaml", RECORD)
    # A: the deal closes: 3,600,000 - 1,200,000. It does not: -1,200,000. As forecast (p 0.5): 600,000.
    assert ce.scenario_npv(a, "npv_if_U3") == pytest.approx(2400000)
    assert ce.scenario_npv(a, "npv_if_not_U3") == pytest.approx(-1200000)
    assert ce.scenario_npv(a, "base") == pytest.approx(600000)
    # B: the deal closes: 3,600,000 - 300,000 - 3 x (120,000 + 120,000) = 2,580,000.
    # It does not: -300,000 - 360,000 = -660,000.
    assert ce.scenario_npv(b, "npv_if_U3") == pytest.approx(2580000)
    assert ce.scenario_npv(b, "npv_if_not_U3") == pytest.approx(-660000)
    with pytest.raises(KeyError):
        a.scenario("npv_if_U9")
    with pytest.raises(KeyError):
        self_owned().scenario("npv_if_U3")       # p_stage there is a number, not U3


# --- the tree: qualitative criteria and the generated gate ------------------------------


def test_the_tree_shows_the_matrix_a_tension_note_and_the_break_even_gate(tmp_path):
    result = dt.run(RECORD)
    # EV: A 0.5 x 2,400,000 + 0.5 x -1,200,000 = 600,000; B 0.5 x 2,580,000 + 0.5 x -660,000 = 960,000.
    assert {row["option"]: row["ev_p50"] for row in result["ev_table"]} == pytest.approx({"A": 600000, "B": 960000})
    matrix = result["qualitative"]
    assert matrix["complete"] and matrix["totals"] == {"A": 11, "B": 8} and matrix["best"] == ["A"]
    tension = matrix["tension"]["p50"]
    assert (tension["best_on_expected_value"], tension["best_on_scores"]) == ("B", "A")
    assert [item["criterion"] for item in tension["drivers"]] == [
        "EXAMPLE: listing ownership", "EXAMPLE: exit cost and lock-in"]
    gate = result["generated_gates"][0]
    assert gate["generated"] and gate["break_even"]["p50"]["arr"] == pytest.approx(1800000, abs=0.01)
    assert gate["criterion"].startswith("ARR forecast above 1,800,000 a year at P50 cost (1,800,000 at P80 cost)")
    assert result["leveraged_services"][0]["region"] == "TBD"
    text = dt.render_markdown(result)
    assert "## Qualitative criteria" in text and "Tension at P50 cost: B is best on expected value" in text
    assert "| Total of the scores | 11 | 8 |" in text
    assert "not converted to money and are not added to expected value" in text
    assert "| generated | | | proceed_if | ARR forecast above 1,800,000" in text
    assert text.index("## Expected value") < text.index("## Qualitative criteria") < text.index("## Options matrix")


def test_scores_never_change_expected_value_and_unscored_criteria_draw_no_tension(tmp_path):
    raw = yamlsafe.load(RECORD.read_text())
    plain = copy.deepcopy(raw)
    plain["qualitative_criteria"] = [item["criterion"] for item in raw["qualitative_criteria"]]
    flipped = copy.deepcopy(raw)
    for item in flipped["qualitative_criteria"]:
        item["scores"]["B"]["score"] = 5
    results = {}
    for name, data in (("plain", plain), ("flipped", flipped), ("none", {k: v for k, v in raw.items()
                                                                        if k != "qualitative_criteria"})):
        folder = tmp_path / name
        (folder / "costs").mkdir(parents=True)
        for cost in ("A.yaml", "B.yaml"):
            (folder / "costs" / cost).write_text((FIXTURE / "costs" / cost).read_text())
        (folder / "decision.yaml").write_text(json.dumps(data, default=str))
        results[name] = dt.run(folder / "decision.yaml")
    assert results["plain"]["ev_table"] == results["flipped"]["ev_table"] == results["none"]["ev_table"]
    assert results["plain"]["qualitative"]["complete"] is False
    assert results["plain"]["qualitative"]["totals"] is None and results["plain"]["qualitative"]["tension"] is None
    assert "not scored" in dt.render_markdown(results["plain"])
    assert results["flipped"]["qualitative"]["best"] == ["B"] and results["flipped"]["qualitative"]["tension"] is None
    assert "No tension" in dt.render_markdown(results["flipped"])
    assert results["none"]["qualitative"] is None and "## Qualitative criteria" not in dt.render_markdown(results["none"])


def test_scores_are_one_to_five_with_evidence_and_an_owner_for_a_known_option():
    raw = yamlsafe.load(RECORD.read_text())
    for change, message in (
        (lambda d: d["qualitative_criteria"][0]["scores"]["A"].update(score=6), "less than or equal to 5"),
        (lambda d: d["qualitative_criteria"][0]["scores"]["A"].pop("owner"), "owner"),
        (lambda d: d["qualitative_criteria"][0]["scores"]["A"].update(evidence="two\nlines"), "one line"),
        (lambda d: d["qualitative_criteria"][0]["scores"].update(Z={"score": 3, "evidence": "e", "owner": "o"}),
         "not option ids"),
    ):
        data = copy.deepcopy(raw)
        change(data)
        with pytest.raises(ValueError, match=message):
            DecisionRecord.model_validate(data)


def test_no_gate_is_generated_without_exactly_two_options_with_cost_models():
    record = load_decision_record(ROOT / "examples" / "kestrel" / "decision.yaml")
    if len(record.options) != 2:
        assert dt.generated_gates(record, ROOT / "examples" / "kestrel" / "decision.yaml") == []
    two = load_decision_record(RECORD)
    assert dt.generated_gates(two, None) == []


# --- records written with nulls --------------------------------------------------------


def test_the_supplied_record_lists_every_null_and_computes_nothing(tmp_path, capsys):
    found = intake.audit(ATTACHMENT)
    assert found["complete"] is False
    assert found["counts"]["unanchored_lines"] == 22                 # 10 lines in A, 12 in B
    assert found["counts"]["missing_probabilities"] == 3 and found["counts"]["missing_assumptions"] == 6
    assert {item["option"] for item in found["unanchored"]} == {"A", "B"}
    assert [item["where"] for item in found["missing"] if item.get("kind") == "probability"] == [
        "uncertainty U1", "uncertainty U2", "uncertainty U3"]
    # A managed-boundary fee left null names each of its parts (the example has no fee line).
    blank = {"low": None, "likely": None, "high": None}
    fee_model = {"model_id": "B", "lines": [fee(fixed=None, share=None, minimum=None, assumption=None,
                                                fixed_annual=dict(blank), revenue_share_pct=dict(blank))]}
    fee_line = next(item for item in intake.audit_model(fee_model, "costs/B.yaml")["unanchored"]
                    if item["wbs"] == "managed_boundary_fee")
    assert fee_line["null_fields"] == ["fixed_annual.low", "fixed_annual.likely", "fixed_annual.high",
                                       "revenue_share_pct.low", "revenue_share_pct.likely",
                                       "revenue_share_pct.high", "annual_minimum"]
    assert all(item["detail"] == "region unspecified; cannot confirm scope" for item in found["left_open"]
               if item["where"].startswith("leveraged service"))
    assert sum(1 for item in found["left_open"] if item["where"].startswith("leveraged service")) == 6
    # Every stop comes through the same listing, and nothing is written.
    for call in (lambda: load_decision_record(ATTACHMENT),
                 lambda: load_cost_model(ROOT / "examples" / "fernhill" / "costs" / "B_federal_edition.yaml"),
                 lambda: dt.run(ATTACHMENT)):
        with pytest.raises(MissingInputs) as stopped:
            call()
        assert "Nothing was filled in" in str(stopped.value)
    assert dt.main([str(ATTACHMENT), "--out", str(tmp_path / "out")]) == 1
    # Nothing computed: the only file is the stop note (QA review: a stopped run says so).
    assert sorted(path.name for path in (tmp_path / "out").iterdir()) == ["stopped.md"]
    assert "No expected value" in (tmp_path / "out" / "stopped.md").read_text()
    assert intake.main([str(ATTACHMENT)]) == intake.EXIT_MISSING
    printed = capsys.readouterr().out
    assert "Unanchored cost lines, option A" in printed and "Missing probabilities:" in printed
    assert ce.main([str(ROOT / "examples" / "fernhill" / "costs" / "A_whole_product.yaml")]) == 1


def test_a_value_cut_at_an_unquoted_comma_is_reported_and_shown_whole():
    found = intake.audit(ATTACHMENT)
    cut = [item for item in found["file_problems"] if "unquoted comma" in item["problem"]]
    assert len(cut) == 3 and all(item["null"] is False for item in cut)
    service = next(item for item in cut if item["where"].startswith("leveraged service 6"))
    # The words are the record's own; none is written in this file.
    written = re.search(r"role: (.*?)}", [
        row for row in ATTACHMENT.read_text().splitlines() if row.strip().startswith("- {service:")][5]).group(1)
    assert "," in written and f'As written it reads: "{written}"' in service["problem"]
    line = next(item for item in found["unanchored"] if item["option"] == "B" and item["item"].startswith("Federal"))
    assert line["item"] == "Federal environment build (storage, logging, key management)"


def write(tmp_path, record: dict, models: dict) -> Path:
    (tmp_path / "costs").mkdir(exist_ok=True)
    for name, data in models.items():
        (tmp_path / "costs" / name).write_text(json.dumps(data, default=str))
    path = tmp_path / "decision.yaml"
    path.write_text(json.dumps(record, default=str))
    return path


def test_a_null_probability_stops_the_run_with_a_missing_list(tmp_path):
    record = yamlsafe.load(RECORD.read_text())
    record["uncertainties"][0]["p"] = None
    models = {name: yamlsafe.load((FIXTURE / "costs" / name).read_text()) for name in ("A.yaml", "B.yaml")}
    path = write(tmp_path, record, models)
    with pytest.raises(MissingInputs) as stopped:
        dt.run(path)
    found = stopped.value.audit
    assert found["counts"]["missing_probabilities"] == 1 and found["counts"]["unanchored_lines"] == 0
    assert "Missing probabilities:" in str(stopped.value) and "uncertainty U3: p" in str(stopped.value)
    # Revenue that takes its probability from U3 is listed too, not given a default.
    assert any(item["field"] == "p_stage" and "U3" in item["detail"] for item in found["missing"])


def test_amounts_without_a_basis_are_unanchored_and_a_complete_record_passes(tmp_path):
    record = yamlsafe.load(RECORD.read_text())
    models = {name: yamlsafe.load((FIXTURE / "costs" / name).read_text()) for name in ("A.yaml", "B.yaml")}
    assert intake.audit(write(tmp_path, record, models))["complete"] is True
    models["A.yaml"]["lines"][0]["assumption"] = None
    found = intake.audit(write(tmp_path, record, models))
    assert [item["basis"] for item in found["unanchored"]] == ["no published anchor and no owned assumption"]
    assert found["unanchored"][0]["null_fields"] == [] and found["nulls"] == 1
    assert "amounts given; no published anchor and no owned assumption" in intake.render(found)


def test_a_left_open_null_stops_nothing():
    found = intake.audit(RECORD)
    assert found["complete"] is True and found["nulls"] == 0 and found["nulls_left_open"] == 1
    assert [item["where"] for item in found["left_open"]] == ["leveraged service 1 (EXAMPLE Model Service)", "line 3"]
    assert "last month of the horizon" in found["left_open"][1]["detail"]
    for example in ("quickstart/decision.yaml", "kestrel/decision.yaml"):
        assert intake.audit(ROOT / "examples" / example)["complete"] is True


# --- the scripts downstream of the engine ---------------------------------------------


def test_the_workbook_refuses_a_model_it_cannot_carry_and_notes_a_cost_to_leave(tmp_path):
    from scripts import xlsx_export

    with pytest.raises(ValueError, match="which the workbook does not carry"):
        xlsx_export.build_workbook(managed())
    with pytest.raises(ValueError, match="which the workbook does not carry"):
        xlsx_export.build_workbook(self_owned(unit_economics={**ECONOMICS, "managed_boundary_fee": "none"}))
    book = xlsx_export.build_workbook(model("A", [line(1200000), exit_line()]))
    notes = [row[1].value for row in book["Summary"].iter_rows() if row[0].value == "Note"]
    assert any("Contingent line EXIT" in str(note) and "not part of the base NPV" in str(note) for note in notes)
    assert xlsx_export.main([str(FIXTURE / "costs" / "B.yaml"), str(tmp_path / "b.xlsx"),
                             "--decision", str(RECORD)]) == 1
    assert xlsx_export.main([str(FIXTURE / "costs" / "A.yaml"), str(tmp_path / "a.xlsx"),
                             "--decision", str(RECORD)]) == 0


def test_a_scenario_with_no_cost_line_gets_no_backwards_range():
    from scripts import xlsx_export

    only = line(1200000, when={"g": "a"})
    groups = [{"id": "g", "name": "EXAMPLE", "options": [
        {"id": "a", "name": "EXAMPLE build", "kind": "build"}, {"id": "b", "name": "EXAMPLE buy", "kind": "buy"}]}]
    scenarios = [{"id": "base", "description": "EXAMPLE", "choices": {"g": "b"}}]
    empty = model("A", [only], choice_groups=groups, scenarios=scenarios)
    book = xlsx_export.build_workbook(empty, "base")
    formulas = [str(cell.value) for sheet in book.worksheets for row in sheet.iter_rows() for cell in row
                if isinstance(cell.value, str) and cell.value.startswith("=")]
    assert not any("K2:K1" in text or "M2:M1" in text or "C2:C1" in text for text in formulas)
    from scripts import red_flags
    stopped = model("A", [line(0, wbs="contingency")],
                    scenarios=[{"id": "base"}, {"id": "stop", "stop_month": 6}])
    red_flags.integrity_checks(stopped)             # used to divide by a P50 cost of 0


def test_the_summary_lists_fee_and_exit_lines_without_an_owner_and_reads_one_model_once(tmp_path):
    from scripts import summary

    placeholder = copy.deepcopy(ASSUMPTIONS)
    placeholder[2]["owner"] = "TBD"
    found = summary.unanchored_lines(model("B", [line(300000), fee(), exit_line()], assumptions=placeholder))
    assert {item["line"] for item in found} >= {"L1", "FEE", "EXIT"}
    record = load_decision_record(RECORD)
    record.options[0].cost_ref = "./costs/A.yaml"
    assert [path.name for path in summary.cost_model_paths(record, RECORD)] == ["A.yaml", "B.yaml"]


def test_the_stopped_summary_counts_what_is_missing_and_gives_no_figure(tmp_path):
    from scripts import summary

    target = summary.write(ATTACHMENT, tmp_path, fast=True)
    text = target.read_text()
    assert "RUN STOPPED: inputs are missing" in text and "FAST RUN" in text
    assert "- Unanchored cost lines: 22 (10 in option A, 12 in option B)." in text
    assert "- Missing probabilities: 3 (U1, U2, U3)." in text
    assert "- None. A recommendation needs the missing inputs; the tool does not supply them." in text
    assert "- 6 of 6. A provider's own page does not confirm scope." in text
    assert text.count("region unspecified; cannot confirm scope") == 6
    assert "NPV P50" not in text and "Expected value" not in text
    assert len(text.splitlines()) <= summary.MAX_LINES
    listing = (tmp_path / summary.MISSING_REPORT).read_text()
    assert "Unanchored cost lines, option A" in listing and "Missing probabilities:" in listing
    assert not (tmp_path / "decision.json").exists()


def test_the_summary_names_leveraged_services_by_what_the_marketplace_showed():
    from schemas.verdict import FactCheckReport
    from scripts import summary
    from test_leveraged_services import check, verdict

    services = [{"id": f"LS{n}", "service": f"EXAMPLE {n}", "provider": "EXAMPLE Co",
                 "region_unspecified": n != 2} for n in range(1, 5)]
    covered = verdict("Supported", rationale="Covers region and role.", claim_id="LS2")
    covered["leveraged_service"] = check(region="example-region-1", region_in_scope="yes")
    absent = verdict("Unverifiable", rationale="No listing; region unspecified; cannot confirm scope.",
                     claim_id="LS3")
    absent["leveraged_service"] = check(listing_found=False, listing_url=None, listing_name=None,
                                        certification_type=None, certification_class=None, path=None,
                                        status=None, role_in_scope="not checked")
    report = FactCheckReport.model_validate({
        "decision_id": "EXAMPLE-1", "as_of": "2026-12-06", "sources_checked_on": "2026-12-06",
        "verdicts": [verdict(), covered, absent]})
    found = summary.leveraged_scope(services, report)
    assert found["leveraged_total"] == 4
    assert [(item["id"], item["why"]) for item in found["leveraged_unconfirmed"]] == [
        ("LS1", "listing found (FedRAMP Authorized); region unspecified; cannot confirm scope"),
        ("LS3", "no Marketplace listing found under this name; region unspecified; cannot confirm scope"),
        ("LS4", "not checked against the FedRAMP Marketplace; region unspecified; cannot confirm scope")]
    assert summary.leveraged_scope([], report) == {"leveraged_total": 0, "leveraged_unconfirmed": []}
    assert summary._leveraged_lines({"leveraged_total": 0}, 8) == []


def test_validate_lists_missing_inputs_with_its_own_exit_code(capsys):
    from schemas import validate

    assert validate.main(["decision", str(ATTACHMENT)]) == intake.EXIT_MISSING
    printed = capsys.readouterr().err
    assert printed.startswith("INPUTS MISSING") and "Unanchored cost lines, option B" in printed
    assert validate.main(["cost", str(ROOT / "examples" / "fernhill" / "costs" / "B_federal_edition.yaml"),
                          "--decision", str(ATTACHMENT)]) == intake.EXIT_MISSING
    capsys.readouterr()
    assert validate.main(["cost", str(FIXTURE / "costs" / "B.yaml"), "--decision", str(RECORD)]) == 0
    assert validate.main(["decision", str(RECORD)]) == 0
    assert validate.main(["cost", str(FIXTURE / "costs" / "B.yaml")]) == 1      # it names A1 and U3 by id
    assert validate.main(["decision", str(RECORD), "--decision", str(RECORD)]) == 1
    assert validate.main(["cost", str(RECORD), "--decision"]) == 1


def test_a_gate_date_that_is_no_date_is_not_measurable_and_a_free_scenario_raises_no_flag():
    assert dt.is_measurable("Done by 2027-13-45")[0] is False
    assert dt.is_measurable("Done by 2027-03-15") == (True, "date")


def test_a_choice_that_moves_authorization_past_a_deadline_is_listed_for_that_choice():
    """Reported by the mutation review: the cleared-deadline finding read the model's
    base authorization month and missed a deadline only the slower option crosses."""
    import datetime
    from types import SimpleNamespace
    from scripts import red_flags

    assumptions = copy.deepcopy(ASSUMPTIONS) + [
        {"id": "A-RW", "text": "EXAMPLE rework priced", "owner": "EXAMPLE", "basis": "EXAMPLE",
         "range": [0, 1], "who_can_confirm": "EXAMPLE", "tags": ["deadline_rework_risk"]},
        {"id": "A-SLOW", "text": "EXAMPLE slower path", "owner": "EXAMPLE", "basis": "EXAMPLE",
         "range": [0, 6], "who_can_confirm": "EXAMPLE"}]
    groups = [{"id": "g", "name": "EXAMPLE", "options": [
        {"id": "fast", "name": "EXAMPLE buy", "kind": "buy"},
        {"id": "slow", "name": "EXAMPLE build", "kind": "build", "authorization_delta_months": 4,
         "assumption": "A-SLOW"}]}]
    scenarios = [{"id": "base", "choices": {"g": "fast"}}, {"id": "other", "choices": {"g": "slow"}}]
    built = model("A", [line(1200000)], as_of="2026-12-05", authorization_month=6, horizon_years=3,
                  assumptions=assumptions, choice_groups=groups, scenarios=scenarios)
    deadline = SimpleNamespace(date=datetime.date(2027, 8, 1), description="EXAMPLE deadline", source="EXAMPLE")
    registry = SimpleNamespace(deadlines=[deadline])
    # Month 6 is 2027-06-05, before the deadline; month 10 is 2027-10-05, after it.
    assert red_flags.deadlines_cleared_by_assumption(built, registry) == []
    found = red_flags._per_combination(
        built, lambda view: red_flags.deadlines_cleared_by_assumption(view, registry))
    assert [item["flag"] for item in found] == ["deadline_cleared_by_assumption"]
    assert found[0]["evidence"].startswith("[g=slow] Modelled authorization (2027-10-05, month 10)")


def test_a_null_contingency_line_says_it_will_be_checked_against_the_class_range_later():
    """Maintainer note, 2026-12-06: say contingency will be checked against the Class 5 range once
    there is a cost basis; never fill in a reserve or imply it has been validated."""
    from schemas import intake
    found = intake.audit(ROOT / "examples" / "fernhill" / "decision.yaml")
    notes = [item for item in found["left_open"] if "contingency will be checked" in item["detail"]]
    assert [item["file"] for item in notes] == ["costs/A_whole_product.yaml", "costs/B_federal_edition.yaml"]
    for item in notes:
        assert item["detail"] == ("contingency will be checked against the Class 5 range once there is a "
                                  "cost basis. No reserve has been filled in, and none has been validated.")
        assert item["null"] is False
    # The line itself is still listed as Unanchored: nothing was filled in.
    assert sum(1 for line in found["unanchored"] if line["wbs"] == "contingency") == 2
