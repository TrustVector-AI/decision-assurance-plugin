"""Tests that close gaps found by mutation testing the cost side (QA review, 2026-12-05).

Each test names what would go wrong if the line it guards were changed. The comment
above each test gives the ids of the mutations it kills. Expected values are written by
hand, not computed by the code under test; the working is in the comments.

Covers schemas/cost_model.py, schemas/loader.py, scripts/cost_engine.py,
scripts/red_flags.py and scripts/xlsx_export.py.

Nothing here writes outside pytest's tmp_path: every command-line call reads a model
written there and names its own output file there.
"""

import datetime
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas.cost_model import CostLine, CostModel
from schemas.decision_record import DecisionRecord
from schemas.loader import load_yaml, split_payoff_ref
from schemas.registry import SourceRegistry
from scripts import cost_engine as ce
from scripts import red_flags as rf
from scripts import xlsx_export

# Class table used here, independent of the shipped YAML: class 4 runs -15%/-30% below
# and +20%/+50% above the point estimate.
CLASS_TABLE = {
    "registry_id": "aace-18r97",
    "classes": {
        4: {"stage": "EXAMPLE", "low": [-0.15, -0.30], "high": [0.20, 0.50],
            "source": "test table", "verified": False},
    },
}


# ---------------------------------------------------------------- helpers


def assumption(assumption_id: str, low="low", high="high", **fields) -> dict:
    data = {"id": assumption_id, "text": "EXAMPLE assumption", "owner": "EXAMPLE CFO",
            "basis": "EXAMPLE basis", "range": [low, high], "who_can_confirm": "EXAMPLE CFO"}
    data.update(fields)
    return data


def cost_line(line_id: str, amount: float = 100, **fields) -> dict:
    """A one-time line in month 1 whose low, likely and high are all `amount`."""
    data = {"id": line_id, "wbs": "readiness", "low": amount, "likely": amount, "high": amount,
            "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "X"}
    data.update(fields)
    return data


def monthly(line_id: str, amount: float = 10, **fields) -> dict:
    """A line charged `amount` every month from month 1."""
    return cost_line(line_id, amount, timing="recurring", unit="USD per month", **fields)


def revenue_line(revenue_id: str = "R1", **fields) -> dict:
    """1,200 a year (100 a month), certain, from month 1, not tied to authorization."""
    data = {"id": revenue_id, "customer": "EXAMPLE Agency", "acv": 1200, "p_stage": 1.0,
            "ramp": [1.0], "earliest_month": 1, "depends_on_authorization": False,
            "assumption": "X", "sponsor_uncertainty": "U1"}
    data.update(fields)
    return data


def plain(rate: float = 0.0, **overrides) -> dict:
    """One 100 line in month 1 over a 12-month horizon, no revenue, no authorization."""
    data = {
        "model_id": "QA",
        "horizon_years": 1,
        "estimate_class": 4,
        "discount_rate": "DR",
        "lines": [cost_line("L1")],
        "assumptions": [assumption("DR", 0.0, 0.5, value=rate), assumption("AUTH", 1, 24),
                        assumption("X")],
        # The price basis is stated, so price_basis_unstated does not fire.
        "price_year": 2026,
        "rate_basis": "real",
    }
    data.update(overrides)
    return data


def with_authorization(month: int = 6, **overrides) -> dict:
    return plain(authorization_month=month, authorization_assumption="AUTH", **overrides)


def build(data: dict) -> CostModel:
    return CostModel.model_validate(data)


def evaluate(data: dict, scenario: str = "base", **kwargs) -> dict:
    return ce.evaluate(build(data), scenario, class_table=CLASS_TABLE, **kwargs)


def rejected(data: dict, fragment: str) -> None:
    with pytest.raises(ValidationError) as error:
        build(data)
    assert fragment in str(error.value)


def flags(findings: list[dict]) -> list[str]:
    return [item["flag"] for item in findings]


def one(findings: list[dict], flag: str) -> dict:
    matches = [item for item in findings if item["flag"] == flag]
    assert len(matches) == 1, flags(findings)
    return matches[0]


def registry_data(*deadlines: str) -> dict:
    return {
        "generated": "2026-12-05",
        "entries": [{"id": "src-a", "title": "EXAMPLE source", "tier": "T2",
                     "url": "https://example.gov/a", "topics": ["example"],
                     "last_verified": "2026-12-05"}],
        "deadlines": [{"id": f"cutoff-{index}", "date": date,
                       "description": f"EXAMPLE cut-off {index}", "source": "src-a"}
                      for index, date in enumerate(deadlines, start=1)],
    }


def registry(*deadlines: str) -> SourceRegistry:
    return SourceRegistry.model_validate(registry_data(*deadlines))


def record_data(assumptions: list[dict] | None = None) -> dict:
    return {
        "decision_id": "example", "as_of": "2026-12-05", "question": "EXAMPLE",
        "owner": "EXAMPLE",
        "uncertainties": [{"id": "U1", "name": "EXAMPLE sponsor confirmed", "p": 0.3,
                           "basis": "assumption", "owner": "EXAMPLE",
                           "who_can_confirm": "EXAMPLE", "evidence_needed": "EXAMPLE"}],
        "assumptions": assumptions or [],
    }


def decision_record(assumptions: list[dict] | None = None) -> DecisionRecord:
    return DecisionRecord.model_validate(record_data(assumptions))


def write_model(folder: Path, data: dict, name: str = "model.yaml") -> Path:
    path = folder / name
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


# ================================================================ schemas/cost_model.py


# mutant C03
@pytest.mark.parametrize("likely", [50, 400])
def test_a_likely_value_outside_low_and_high_is_rejected(likely):
    data = plain(lines=[cost_line("L1", low=100, likely=likely, high=300)])
    rejected(data, "need low <= likely <= high")


# mutants C04, C05
@pytest.mark.parametrize("rate, high", [(1.0, 1.0), (8.0, 10.0)])
def test_a_discount_rate_of_one_or_a_percentage_is_rejected(rate, high):
    data = plain(assumptions=[assumption("DR", 0.0, high, value=rate), assumption("X")])
    rejected(data, "needs a value between 0 and 1")


# mutant C12
def test_a_scenario_may_stop_in_the_last_month_of_the_horizon():
    model = build(plain(scenarios=[{"id": "late_stop", "stop_month": 12}]))
    assert model.scenario("late_stop").stop_month == 12


# mutant C13
def test_a_recurring_line_may_end_in_the_month_it_starts():
    model = build(plain(lines=[monthly("L1", start_month=4, end_month=4)]))
    assert ce.line_factors(model.lines[0], 12) == [0, 0, 0, 1.0, 0, 0, 0, 0, 0, 0, 0, 0]


# mutant C15
def test_revenue_citing_an_assumption_that_is_not_defined_is_rejected():
    data = plain(revenue=[revenue_line(assumption="NOPE")])
    rejected(data, "revenue R1: assumption NOPE is not defined")


# mutants CM15, CM16, CM17
@pytest.mark.parametrize("field, value", [("end_month", 6), ("period_months", 12),
                                          ("ramp_months", 3)])
def test_a_one_time_line_cannot_carry_a_recurring_only_field(field, value):
    data = plain(lines=[cost_line("L1", **{field: value})])
    rejected(data, "apply to recurring lines only")


# mutant CM19
def test_an_after_authorization_line_may_end_before_its_start_count_so_the_checks_can_report_it():
    # start_month 5 counts from authorization (month 2), so the line would start in
    # calendar month 6; end_month 4 is a calendar month. The model must load so that
    # the integrity check can say the line is never charged.
    data = with_authorization(2, lines=[
        cost_line("L1"),
        monthly("K1", after_authorization=True, start_month=5, end_month=4)])
    found = one(rf.integrity_checks(build(data), registry=registry()), "line_never_charged")
    assert "line K1" in found["evidence"]
    assert "its end_month 4 is before its start in month 6" in found["evidence"]


def duplicated(kind: str) -> dict:
    risk = {"id": "RK1", "text": "EXAMPLE risk", "p": 0.5, "impact_low": 1, "impact_likely": 1,
            "impact_high": 1, "owner": "EXAMPLE", "assumption": "X"}
    group = {"id": "g", "name": "EXAMPLE choice", "options": [
        {"id": "a", "name": "EXAMPLE a", "kind": "build"},
        {"id": "b", "name": "EXAMPLE b", "kind": "buy"}]}
    data = plain()
    if kind == "line":
        data["lines"] = [cost_line("L1"), cost_line("L1", 50)]
    elif kind == "revenue":
        data["revenue"] = [revenue_line("R1"), revenue_line("R1", acv=600)]
    elif kind == "assumption":
        data["assumptions"].append(assumption("X"))
    elif kind == "scenario":
        data["scenarios"] = [{"id": "go"}, {"id": "go", "revenue": "none"}]
    elif kind == "risk":
        data["risks"] = [risk, dict(risk, p=0.1)]
    elif kind == "choice group":
        data["choice_groups"] = [group, group]
        data["scenarios"] = [{"id": "go", "choices": {"g": "a"}}]
    elif kind == "option in choice group g":
        group["options"].append({"id": "a", "name": "EXAMPLE a again", "kind": "buy"})
        data["choice_groups"] = [group]
        data["scenarios"] = [{"id": "go", "choices": {"g": "a"}}]
    return data


# mutants CM31, CM32, CM33, CM34, CM35, CM36, CM37
@pytest.mark.parametrize("kind, repeated", [
    ("line", "L1"), ("revenue", "R1"), ("assumption", "X"), ("scenario", "go"),
    ("risk", "RK1"), ("choice group", "g"), ("option in choice group g", "a")])
def test_an_id_used_twice_is_rejected(kind, repeated):
    rejected(duplicated(kind), f"duplicate {kind} id: {repeated}")


# mutant CM38
def test_an_after_authorization_line_counted_past_the_horizon_loads_so_the_checks_can_report_it():
    # Authorization in month 2 and start_month 13 put the line in calendar month 14.
    data = with_authorization(2, lines=[
        cost_line("L1"), monthly("K1", after_authorization=True, start_month=13)])
    found = one(rf.integrity_checks(build(data), registry=registry()), "line_never_charged")
    assert ("it starts in month 14 (authorization month 2 + start_month 13 - 1), after the "
            "12-month horizon") in found["evidence"]


def risk_entry(**fields) -> dict:
    data = {"id": "RK1", "text": "EXAMPLE risk", "p": 0.5, "impact_low": 100,
            "impact_likely": 200, "impact_high": 300, "owner": "EXAMPLE", "assumption": "X"}
    data.update(fields)
    return data


def choice_model(**overrides) -> dict:
    """plain() with one choice group `g` (a: build, b: buy) and scenarios go_a and go_b."""
    data = plain(
        choice_groups=[{"id": "g", "name": "EXAMPLE choice", "options": [
            {"id": "a", "name": "EXAMPLE build", "kind": "build"},
            {"id": "b", "name": "EXAMPLE buy", "kind": "buy"}]}],
        scenarios=[{"id": "go_a", "choices": {"g": "a"}}, {"id": "go_b", "choices": {"g": "b"}}],
    )
    data.update(overrides)
    return data


# mutant CM40
def test_a_risk_citing_an_assumption_that_is_not_defined_is_rejected():
    rejected(plain(risks=[risk_entry(assumption="NOPE")]),
             "risk RK1: assumption NOPE is not defined")


# mutant CM56
@pytest.mark.parametrize("likely", [50, 400])
def test_a_risk_whose_likely_impact_is_outside_low_and_high_is_rejected(likely):
    rejected(plain(risks=[risk_entry(impact_likely=likely)]),
             "need impact_low <= impact_likely <= impact_high")


# mutant CM41
def test_a_negative_discount_rate_is_rejected():
    data = plain(assumptions=[assumption("DR", -0.5, 0.5, value=-0.1), assumption("X")])
    rejected(data, "needs a value between 0 and 1")


# mutants CM42, CM43
@pytest.mark.parametrize("cited, message", [
    (None, "authorization_month needs an authorization_assumption"),
    ("NOPE", "authorization_assumption: assumption NOPE is not defined")])
def test_an_authorization_month_needs_an_assumption_that_exists(cited, message):
    rejected(plain(authorization_month=6, authorization_assumption=cited), message)


# mutant CM45
def test_a_scenario_that_stops_after_the_horizon_is_rejected():
    rejected(plain(scenarios=[{"id": "late", "stop_month": 13}]),
             "scenario late: stop_month is beyond the horizon")


# mutant CM46
def test_a_choice_option_citing_an_assumption_that_is_not_defined_is_rejected():
    data = choice_model()
    data["choice_groups"][0]["options"][0]["assumption"] = "NOPE"
    rejected(data, "choice g.a: assumption NOPE is not defined")


# mutant CM48
def test_a_choice_that_moves_authorization_needs_an_authorization_month_on_the_model():
    data = choice_model()
    data["choice_groups"][0]["options"][1].update(authorization_delta_months=-2,
                                                  assumption="AUTH")
    rejected(data, "choice g.b: authorization_delta_months needs an authorization_month")


# mutant CM52
def test_a_risk_whose_when_names_an_unknown_choice_group_is_rejected():
    rejected(choice_model(risks=[risk_entry(when={"nope": "a"})]),
             "risk RK1: unknown choice group 'nope'")


# mutant CM53
def test_a_scenario_that_picks_an_option_the_group_does_not_have_is_rejected():
    data = choice_model()
    data["scenarios"][0]["choices"] = {"g": "zzz"}
    rejected(data, "scenario go_a: 'zzz' is not an option of choice group 'g'")


# ================================================================ schemas/loader.py


# mutant LD01
def test_a_yaml_file_that_is_not_a_mapping_is_refused(tmp_path):
    path = tmp_path / "list.yaml"
    path.write_text("- model_id: QA\n- horizon_years: 1\n")
    with pytest.raises(ValueError, match="expected a YAML mapping at the top level"):
        load_yaml(path)


# mutant LD03
def test_a_payoff_ref_is_split_at_its_first_hash_and_keeps_its_file_when_there_is_none():
    assert split_payoff_ref("costs/A.yaml") == ("costs/A.yaml", "")
    assert split_payoff_ref("costs/A.yaml#stop#late") == ("costs/A.yaml", "stop#late")


# ================================================================ scripts/cost_engine.py


# mutant E27
def test_stopping_is_not_called_better_when_it_ties_with_carrying_on():
    value = ce.stage_gate_option_value(100, -300, -300, 0.3)
    assert value["stop_is_better_if_unfavorable"] is False
    assert value["option_value"] == 0


# mutants E43, CE96
def test_a_century_year_is_a_leap_year_only_when_divisible_by_400():
    assert ce.month_date(datetime.date(2099, 1, 31), 13) == datetime.date(2100, 2, 28)
    assert ce.month_date(datetime.date(2399, 1, 31), 13) == datetime.date(2400, 2, 29)


# mutant E62
def test_tornado_swing_uses_discounted_units():
    # One unit in month 12 at 12% a year is worth 1 / 1.12 today.
    # PERT mean = (1000 + 4 * 1120 + 1240) / 6 = 1120.
    # NPV = -1120 / 1.12 = -1000; at low +120 / 1.12; swing = (1240 - 1000) / 1.12.
    data = plain(rate=0.12, lines=[cost_line("L1", low=1000, likely=1120, high=1240,
                                             start_month=12)])
    row = evaluate(data)["tornado"][0]
    assert row["swing"] == pytest.approx(240 / 1.12)
    assert row["npv_at_low"] == pytest.approx(-1000 + 120 / 1.12)
    assert row["npv_at_high"] == pytest.approx(-1000 - 120 / 1.12)


# mutant CE01
def test_a_line_that_starts_with_authorization_cannot_be_scheduled_without_a_month():
    line = CostLine(**monthly("K1", after_authorization=True, start_month=2))
    assert ce.line_start_month(line, 6) == 7            # 6 + 2 - 1
    with pytest.raises(ValueError, match="line K1: after_authorization needs an authorization"):
        ce.line_start_month(line, None)


# mutant CE06
def test_a_when_clause_matches_whole_option_ids_only():
    assert ce.applies({"images": "inhouse"}, {"images": "inhouse"}) is True
    assert ce.applies({"images": "inhouse"}, {"images": "in"}) is False
    assert ce.applies({"images": ["inhouse", "vendor"]}, {"images": "vendor"}) is True


# mutant CE18
def test_a_cumulative_of_exactly_minus_one_cent_is_not_cash_negative():
    assert ce.payback_status([-0.01, 0.0]) == (None, "never cash-negative")
    assert ce.payback_status([-0.02, 0.0]) == (None, "does not pay back within the horizon")


# mutant CE23
def test_break_even_averages_only_the_customers_that_earn_something():
    # One customer worth 50 and one worth nothing: the average is 50, not 25.
    assert ce.break_even_customers(100, [50, 0]) == 2


# mutant CE29
def test_a_class_row_that_does_not_say_verified_is_not_verified():
    table = {"classes": {3: {"stage": "EXAMPLE", "low": [-0.1, -0.2], "high": [0.1, 0.3],
                             "source": "test table"}}}
    assert ce.class_bounds(3, table)["verified"] is False


# mutants CE31, CE32
def test_probabilities_of_exactly_one_and_zero_are_valid_for_the_option_value():
    value = ce.stage_gate_option_value(100, -300, -50, 1.0)
    assert (value["commit_now"], value["fund_to_gate"], value["option_value"]) == (100, 100, 0)
    # p = 0: committing now earns -300; funding to the gate earns max(-50, -300) = -50.
    value = ce.stage_gate_option_value(100, -300, -50, 0.0)
    assert (value["commit_now"], value["fund_to_gate"], value["option_value"]) == (-300, -50, 250)


# --- sensitivity to the assumptions the tornado leaves out


def sweep_model(**overrides) -> dict:
    """Monitoring at 10 a month from authorization (month 6, range 4 to 8) and revenue
    of 100 a month at p_stage 0.5 (range 0.25 to 0.75) from authorization. Rate 0.

    All 12 months: cost 7 x 10 = 70, revenue 7 x 50 = 350, NPV 280.
    Stopped after month 9: cost 4 x 10 = 40, revenue 4 x 50 = 200, NPV 160.
    """
    data = with_authorization(
        6,
        lines=[monthly("K1", 10, wbs="conmon", after_authorization=True)],
        revenue=[revenue_line("R1", p_stage=0.5, depends_on_authorization=True, assumption="P")],
        scenarios=[{"id": "all"}, {"id": "stop9", "stop_month": 9}],
        assumptions=[assumption("DR", 0.0, 0.0, value=0.0), assumption("AUTH", 4, 8),
                     assumption("P", 0.25, 0.75), assumption("X")],
    )
    data.update(overrides)
    return data


def swept(data: dict, scenario: str) -> tuple[dict, list[str]]:
    """({'<input> low': NPV, '<input> high': NPV}, reasons an input was not swept)."""
    result = evaluate(data, scenario)
    table = {}
    for row in result["assumption_sensitivity"]:
        table[f"{row['input']} low"] = row["npv_at_low"]
        table[f"{row['input']} high"] = row["npv_at_high"]
    return table, result["assumption_sensitivity_not_computed"]


# mutants CE33, CE36
def test_the_sensitivity_rows_of_a_stopped_scenario_stop_in_the_same_month():
    # Authorization in month 4: months 4..9, cost 60, revenue 300 -> 240.
    # Authorization in month 8: months 8..9, cost 20, revenue 100 -> 80.
    # p_stage 0.25: 4 x 25 - 40 = 60; p_stage 0.75: 4 x 75 - 40 = 260.
    table, skipped = swept(sweep_model(), "stop9")
    assert table == pytest.approx({
        "authorization_month low": 240, "authorization_month high": 80,
        "p_stage:R1 low": 60, "p_stage:R1 high": 260,
        "discount_rate low": 160, "discount_rate high": 160})
    assert skipped == []


def sweep_with_choices() -> dict:
    """sweep_model() with a choice: `a` is built in house (one-time 100), `b` is bought
    (one-time 50) and brings authorization forward 2 months (assumption DELTA, -3 to -1).
    R2 (100 a month, certain) is in the model but no scenario counts it.

    go_b: authorization month 6 - 2 = 4; cost 9 x 10 + 50 = 140; revenue 9 x 50 = 450;
    NPV 310.
    """
    data = sweep_model(
        choice_groups=[{"id": "g", "name": "EXAMPLE choice", "options": [
            {"id": "a", "name": "EXAMPLE build", "kind": "build"},
            {"id": "b", "name": "EXAMPLE buy", "kind": "buy", "authorization_delta_months": -2,
             "assumption": "DELTA"}]}],
        scenarios=[{"id": "go_a", "choices": {"g": "a"}, "revenue": ["R1"]},
                   {"id": "go_b", "choices": {"g": "b"}, "revenue": ["R1"]}],
    )
    data["lines"] += [cost_line("LA", 100, when={"g": "a"}), cost_line("LB", 50, when={"g": "b"})]
    data["revenue"].append(revenue_line("R2", assumption="P2"))
    data["assumptions"] += [assumption("DELTA", -3, -1), assumption("P2", 0.5, 1.0)]
    return data


# mutants CE34, CE35, CE38, CE44, CE45, CE49
def test_the_sensitivity_rows_follow_the_scenario_s_choices_and_counted_revenue():
    # go_b, one input moved at a time:
    #   AUTH 4 -> month 2: cost 11 x 10 + 50 = 160, revenue 550 -> 390
    #   AUTH 8 -> month 6: cost 7 x 10 + 50 = 120, revenue 350 -> 230
    #   DELTA -3 -> month 3: cost 10 x 10 + 50 = 150, revenue 500 -> 350
    #   DELTA -1 -> month 5: cost 8 x 10 + 50 = 130, revenue 400 -> 270
    #   p_stage 0.25: 9 x 25 - 140 = 85; p_stage 0.75: 9 x 75 - 140 = 535
    #   discount rate 0 at both ends: 310
    table, skipped = swept(sweep_with_choices(), "go_b")
    assert table == pytest.approx({
        "p_stage:R1 low": 85, "p_stage:R1 high": 535,
        "authorization_month low": 390, "authorization_month high": 230,
        "authorization_delta:g=b low": 350, "authorization_delta:g=b high": 270,
        "discount_rate low": 310, "discount_rate high": 310})
    assert skipped == []


# mutant CE42
def test_an_option_that_does_not_move_authorization_adds_no_sensitivity_row_or_reason():
    # go_a: authorization month 6; cost 7 x 10 + 100 = 170; revenue 350; NPV 180.
    table, skipped = swept(sweep_with_choices(), "go_a")
    assert sorted(table) == [
        "authorization_month high", "authorization_month low",
        "discount_rate high", "discount_rate low", "p_stage:R1 high", "p_stage:R1 low"]
    assert table["discount_rate low"] == pytest.approx(180)
    assert skipped == []


def with_range(data: dict, assumption_id: str, low: float, high: float) -> dict:
    for item in data["assumptions"]:
        if item["id"] == assumption_id:
            item["range"] = [low, high]
    return data


# mutants CE40, CE41, CE43, CE46, CE47, CE48
@pytest.mark.parametrize("assumption_id, low, high, row, reason", [
    ("AUTH", 4.5, 8, "authorization_month",
     "authorization_month: the range of assumption AUTH is not in whole months"),
    ("DELTA", -2.5, -1, "authorization_delta:g=b",
     "authorization_delta:g=b: the range of assumption DELTA is not in whole months"),
    ("DR", 0.0, 1.0, "discount_rate",
     "discount_rate: the range of assumption DR is not a rate between 0 and 1"),
    ("P", 0.5, 2.0, "p_stage:R1",
     "p_stage:R1: the range of assumption P is not a probability"),
])
def test_a_range_that_cannot_be_applied_is_reported_and_not_swept(assumption_id, low, high,
                                                                 row, reason):
    table, skipped = swept(with_range(sweep_with_choices(), assumption_id, low, high), "go_b")
    assert f"{row} low" not in table
    assert skipped == [reason]


# --- P50 against P80, staffing, WBS totals

# A one-time line of 0 / 100 / 200: PERT mean (0 + 400 + 200) / 6 = 100, sd 200 / 6 =
# 33.3333, so on its own P80 = 100 + 0.841621 x 33.3333 = 128.0540.
SPREAD = {"low": 0, "likely": 100, "high": 200}
SPREAD_P80 = 128.0540


def spread_line(line_id: str = "L1", **fields) -> dict:
    return cost_line(line_id, **{**SPREAD, **fields})


# mutants CE53, CE56
def test_each_year_s_p80_figures_are_the_p50_figures_scaled_by_p80_over_p50():
    # Year 1: one-time 100. Year 2: 10 a month = 120, revenue 100 a month = 1200.
    # P50 220, sigma 33.3333, P80 248.0540, scale 248.0540 / 220 = 1.127518.
    data = plain(horizon_years=2, lines=[spread_line(), monthly("L2", 10, start_month=13)],
                 revenue=[revenue_line(earliest_month=13)])
    first, second = evaluate(data)["by_year"]
    assert first["one_time_p80"] == pytest.approx(112.7518, abs=1e-3)
    assert first["net_p80"] == pytest.approx(-112.7518, abs=1e-3)
    assert second["recurring_p80"] == pytest.approx(135.3022, abs=1e-3)
    assert second["net_p50"] == pytest.approx(1080.0)
    assert second["net_p80"] == pytest.approx(1064.6978, abs=1e-3)


def slow_payback() -> dict:
    """100 at P50 (128.0540 at P80) in month 1, then 10 a month of certain revenue from
    month 2: 110 over the horizon.

    P50 cumulative: -100, -90, ..., -10 after month 10, 0 after month 11 -> payback 11.
    P80 cumulative ends at 110 - 128.0540 = -18.05 -> no payback inside the horizon.
    One won customer is worth 110: 100 / 110 -> 1 customer; 128.0540 / 110 -> 2.
    """
    return plain(lines=[spread_line()], revenue=[revenue_line(acv=120, earliest_month=2)])


# mutants CE68, CE75
def test_payback_and_break_even_at_p80_use_the_p80_cost():
    result = evaluate(slow_payback())
    assert result["payback_month"] == {"p50": 11, "p80": None}
    assert result["payback_note"] == {"p50": "pays back and stays positive",
                                      "p80": "does not pay back within the horizon"}
    assert result["break_even_customers"] == {"p50": 1, "p80": 2}


# mutants CE82, CE84
def test_the_comparison_row_carries_the_p80_payback_and_its_reason():
    row = ce.compare(build(slow_payback()), CLASS_TABLE)[0]
    assert (row["payback_month_p50"], row["payback_month_p80"]) == (11, None)
    assert row["payback_note_p50"] == "pays back and stays positive"
    assert row["payback_note_p80"] == "does not pay back within the horizon"


# mutant CE58
def test_staff_are_not_counted_after_a_scenario_stops():
    data = plain(lines=[monthly("ST", 10, wbs="staff", fte=2)],
                 scenarios=[{"id": "stop4", "stop_month": 4}])
    staffing = evaluate(data, "stop4")["staffing"]
    assert staffing["fte_months"] == 8            # 2 FTE x months 1..4
    assert staffing["steady_state_fte"] == 0
    assert staffing["fte_months_by_wbs"] == {"staff": 8}


# mutant CE60
def test_a_line_with_zero_fte_is_not_labor():
    data = plain(lines=[cost_line("L1", 100, fte=0), monthly("ST", 10, wbs="staff", fte=1)])
    assert evaluate(data)["totals"]["labor_p50"] == 120          # ST only: 12 x 10


# mutant CE65
def test_two_lines_in_one_wbs_element_are_added_together():
    data = plain(lines=[cost_line("L1", 100), cost_line("L2", 50), cost_line("L3", 7, wbs="gtm")])
    by_wbs = evaluate(data)["totals"]["by_wbs"]
    assert (by_wbs["readiness"], by_wbs["gtm"]) == (150, 7)


# mutant CE73
def test_missing_wbs_elements_are_judged_on_the_lines_the_scenario_uses():
    data = choice_model()
    data["lines"].append(cost_line("LA", 40, wbs="tooling", when={"g": "a"}))
    assert "tooling" not in evaluate(data, "go_a")["totals"]["missing_wbs"]
    assert evaluate(data, "go_b")["totals"]["missing_wbs"] == [
        "engineering", "hosting_delta", "tooling", "assessment", "staff", "conmon", "gtm",
        "opportunity_cost", "contingency"]


# --- authorization slip


def late_authorization() -> dict:
    """100 at P50 in month 1; authorization in month 8 of 12; 100 a month of certain
    revenue from authorization: months 8..12 = 500, NPV 400 at P50.

    Slip 3 -> month 11: revenue 200, loss 300, 100 a month.
    Slip 6 -> month 14, after the horizon: revenue 0, loss 500, 83.3333 a month.
    Slip 12 -> revenue 0, loss 500, 41.6667 a month.
    """
    return with_authorization(8, lines=[spread_line()],
                              revenue=[revenue_line(depends_on_authorization=True)])


# mutant CE79
def test_the_slip_table_gives_npv_at_p80_cost_as_well_as_at_p50():
    three, six, twelve = evaluate(late_authorization())["delay_sensitivity"]
    assert (three["npv_p50"], six["npv_p50"]) == pytest.approx((100, -100))
    assert three["npv_p80"] == pytest.approx(200 - SPREAD_P80, abs=1e-3)
    assert six["npv_p80"] == pytest.approx(-SPREAD_P80, abs=1e-3)
    assert twelve["cost_of_delay_per_month"] == pytest.approx(500 / 12)


# mutant CE81
def test_the_comparison_quotes_the_cost_of_delay_from_the_six_month_slip():
    row = ce.compare(build(late_authorization()), CLASS_TABLE)[0]
    assert row["cost_of_delay_per_month"] == pytest.approx(500 / 6)
    assert row["cost_of_delay_per_month_by_slip"] == pytest.approx(
        {"3": 100, "6": 500 / 6, "12": 500 / 12})


# --- Monte Carlo


# mutant CE78
def test_the_seed_given_to_evaluate_reaches_the_simulation():
    result = evaluate(plain(), monte_carlo=True, runs=20, seed=7)
    assert (result["monte_carlo"]["runs"], result["monte_carlo"]["seed"]) == (20, 7)


# mutants CE86, CE88
def test_the_simulation_stops_cost_and_revenue_in_the_scenario_s_stop_month():
    # Flat lines, so every draw is the same: 4 x 10 of cost and 4 x 100 of revenue.
    data = plain(lines=[monthly("L1", 10)], revenue=[revenue_line()],
                 scenarios=[{"id": "stop4", "stop_month": 4}])
    result = ce.simulate(build(data), "stop4", runs=20)
    assert (result["cost_p50"], result["cost_p80"]) == pytest.approx((40, 40))
    assert (result["npv_p50"], result["npv_p80"]) == pytest.approx((360, 360))


# mutant CE87
def test_the_simulation_draws_between_low_and_high_with_the_peak_at_likely():
    # Triangular on [0, 100] with its peak at 0: F(x) = 1 - (1 - x / 100)^2, so the
    # median is 100 x (1 - sqrt(0.5)) = 29.29 and the 80th percentile is
    # 100 x (1 - sqrt(0.2)) = 55.28.
    data = plain(lines=[cost_line("L1", low=0, likely=0, high=100)])
    result = ce.simulate(build(data), runs=10_000, seed=1)
    assert result["cost_p50"] == pytest.approx(29.29, abs=1.5)
    assert result["cost_p80"] == pytest.approx(55.28, abs=1.5)


# mutant CE90
def test_the_simulated_npv_discounts_the_cost():
    # 112 in month 12 at 12% a year is worth 112 / 1.12 = 100 today.
    data = plain(rate=0.12, lines=[cost_line("L1", 112, start_month=12)])
    result = ce.simulate(build(data), runs=20)
    assert result["cost_p50"] == pytest.approx(112)
    assert result["npv_p50"] == pytest.approx(-100)


# --- option value, text output, command line


# mutant CE94
def test_the_option_value_report_names_a_stop_scenario_that_is_not_defined():
    model = build(plain(scenarios=[{"id": "win"}, {"id": "lose", "revenue": "none"}]))
    with pytest.raises(ValueError, match="scenario 'nope' is not defined in QA"):
        ce.option_value_report(model, "win", "lose", "nope", 0.5)


# mutants CE98, CE100, CE102, CE103
def test_the_text_report_shows_p80_next_to_p50_and_what_is_missing_or_unverified():
    # slow_payback(): cost 100 / 128.05, NPV 110 - 100 = 10 / 110 - 128.05 = -18.05.
    text = ce.render(evaluate(slow_payback()))
    assert "  Cost P50 100   P80 128   (one-time 100, recurring 0)" in text
    assert "  NPV P50 10   P80 -18" in text
    assert ("  Missing WBS elements: engineering, hosting_delta, tooling, assessment, staff, "
            "conmon, gtm, opportunity_cost, contingency") in text
    assert "[class ranges not verified against source text]" in text
    verified = {"classes": {4: dict(CLASS_TABLE["classes"][4], verified=True)}}
    checked = ce.render(ce.evaluate(build(slow_payback()), class_table=verified))
    assert "not verified" not in checked


# mutants CE106, CE107
def test_the_comparison_table_shows_cost_and_npv_at_p80():
    table = ce.render_compare(ce.compare(build(slow_payback()), CLASS_TABLE))
    assert table.splitlines()[-1] == (
        "| base | n/a | n/a | 100 | 128 | 0 / 0 | 0 / 0 | 0.0 | 0.0 | 10 | -18 | 11 / none | 0 | n/a |")
    # Maintainer note, 2026-12-06: payback at P80 sits beside P50 (the docstring: no P80 payback).


# mutants CE104, CE105
def test_the_comparison_table_tells_no_payback_from_never_negative_and_zero_from_not_computed():
    # Cost only, authorization modelled but nothing hangs on it: a slip costs 0.
    costly = ce.render_compare(ce.compare(build(with_authorization(6)), CLASS_TABLE))
    assert costly.splitlines()[-1].endswith("| -100 | -100 | none / none | 0 | 0 / 0 |")
    # Revenue only: 12 x 100 and never cash-negative; no authorization, so no slip figure.
    free = plain(lines=[cost_line("L1", 0)], revenue=[revenue_line()])
    earning = ce.render_compare(ce.compare(build(free), CLASS_TABLE))
    assert earning.splitlines()[-1].endswith("| 1,200 | 1,200 | never negative / never negative | 0 | n/a |")


def run_engine(tmp_path, monkeypatch, capsys, data: dict, *args: str) -> tuple[int, str, str]:
    monkeypatch.chdir(tmp_path)
    code = ce.main([str(write_model(tmp_path, data)), *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# mutants CE109, CE116
def test_the_monte_carlo_switch_runs_ten_thousand_draws(tmp_path, monkeypatch, capsys):
    code, out, _ = run_engine(tmp_path, monkeypatch, capsys, plain(), "--monte-carlo", "--json")
    simulated = json.loads(out)["monte_carlo"]
    assert code == 0
    assert (simulated["runs"], simulated["cost_p50"]) == (10_000, 100)


# mutant CE110
def test_an_unknown_scenario_is_an_error_message_and_exit_code_1(tmp_path, monkeypatch, capsys):
    code, out, err = run_engine(tmp_path, monkeypatch, capsys, plain(), "--scenario", "nope")
    assert (code, out) == (1, "")
    assert err.startswith("error:") and "nope" in err


# mutants CE114, CE115
def test_the_compare_switch_prints_one_row_per_scenario_in_the_model_s_currency(
        tmp_path, monkeypatch, capsys):
    data = plain(currency="EUR", scenarios=[{"id": "go"}, {"id": "stop3", "stop_month": 3}])
    code, out, _ = run_engine(tmp_path, monkeypatch, capsys, data, "--compare")
    lines = out.splitlines()
    assert code == 0
    assert lines[0].startswith("Amounts in EUR. Cost, NPV, payback month and slip cost are calculated at P50 and at P80.")
    assert [line.split(" | ")[0] for line in lines[4:]] == ["| go", "| stop3"]


# ================================================================ scripts/red_flags.py


def sound(**overrides) -> dict:
    """A 12-month model that raises no overspend flag and no integrity finding.

    Base cost: L1 200 + ST 10 x (0.5 + 9) = 95 + AS 50 + CM 10 x 6 = 60 + HD 5 x 12 = 60
    -> 465. Contingency 100 -> 21.5% of base, above the class 4 floor of 20%.
    as_of 2026-12-05 and authorization month 7 -> authorized on 2027-07-05.
    """
    data = with_authorization(
        7,
        as_of="2026-12-05",
        lines=[
            cost_line("L1", 200),
            monthly("ST", 10, wbs="staff", start_month=3, ramp_months=2, fte=1),
            monthly("AS", 50, wbs="assessment", start_month=6, period_months=12, quotes=2),
            monthly("CM", 10, wbs="conmon", start_month=7),
            monthly("HD", 5, wbs="hosting_delta"),
            cost_line("CT", 100, wbs="contingency"),
        ],
        revenue=[
            revenue_line("R1", agency="EXAMPLE Agency One", earliest_month=7,
                         depends_on_authorization=True),
            revenue_line("R2", agency="EXAMPLE Agency Two", earliest_month=9,
                         depends_on_authorization=True),
        ],
    )
    data["assumptions"] += [
        assumption("FIPS", tags=["fips199_categorization"]),
        assumption("BOUNDARY", tags=["boundary_scope"]),
        assumption("NETTING", tags=["soc2_iso_netting"]),
    ]
    data.update(overrides)
    return data


def change(data: dict, line_id: str, **fields) -> dict:
    for line in data["lines"]:
        if line["id"] == line_id:
            line.update(fields)
            return data
    raise KeyError(line_id)


def overspend(data: dict, **kwargs) -> list[dict]:
    kwargs.setdefault("record", decision_record())
    kwargs.setdefault("registry", registry("2027-08-01"))
    return rf.run_all(build(data), class_table=CLASS_TABLE, **kwargs)


def integrity(data: dict, **kwargs) -> list[dict]:
    kwargs.setdefault("registry", registry("2027-08-01"))
    return rf.integrity_checks(build(data), **kwargs)


# mutant F06
def test_revenue_one_month_before_authorization_is_flagged():
    data = sound()
    data["revenue"][0]["earliest_month"] = 6          # authorization is month 7
    found = rf.revenue_before_authorization(build(data), decision_record())
    assert flags(found) == ["revenue_before_authorization"]
    assert "R1 starts month 6" in found[0]["evidence"]


# mutant F12
def test_contingency_exactly_at_the_class_floor_passes():
    data = sound()
    data["lines"].append(cost_line("L7", 35, wbs="tooling"))       # base 465 + 35 = 500
    model = build(data)
    assert rf.contingency_share(model) == (100.0, 500.0)           # exactly 20%
    assert rf.contingency_below_class(model, CLASS_TABLE) == []


# mutant F15
def test_a_deadline_on_the_as_of_date_is_not_inside_the_timeline():
    assert rf.timeline_crosses_deadline(build(sound()), registry("2026-12-05")) == []
    crossed = rf.timeline_crosses_deadline(build(sound()), registry("2026-12-06"))
    assert flags(crossed) == ["timeline_crosses_deadline"]


# mutant F17
def test_a_vendor_line_with_zero_quotes_is_flagged():
    data = sound()
    data["lines"].append(monthly("VN", 10, wbs="tooling", vendor="EXAMPLE Vendor", quotes=0))
    found = rf.vendor_line_without_quote(build(data))
    assert flags(found) == ["vendor_line_without_quote"]
    assert "VN (EXAMPLE Vendor)" in found[0]["evidence"]


# mutant F20
def test_contingency_equal_to_the_expected_risk_cost_passes():
    # Expected risk cost = 0.5 x 200 = 100 = the contingency line.
    risk = {"id": "RK1", "text": "EXAMPLE overrun", "p": 0.5, "impact_low": 200,
            "impact_likely": 200, "impact_high": 200, "owner": "EXAMPLE", "assumption": "X"}
    assert rf.contingency_below_expected_risk(build(sound(risks=[risk]))) == []
    risk["impact_high"] = 206                 # expected 0.5 x 201 = 100.5 > 100
    found = rf.contingency_below_expected_risk(build(sound(risks=[risk])))
    assert flags(found) == ["contingency_below_expected_risk"]


# mutants F21, F22
@pytest.mark.parametrize("low", [5, 0])
def test_a_model_with_cost_and_no_revenue_is_still_checked(low):
    data = sound(revenue=[])
    data["lines"] = [line for line in data["lines"] if line["id"] != "CM"]
    for line in data["lines"]:
        line["low"] = min(low, line["low"])
    assert rf.spends_nothing(build(data)) is False
    assert "missing_recurring_costs" in flags(overspend(data))


# mutant F24
def test_revenue_without_a_sponsor_uncertainty_is_flagged_without_a_decision_record():
    data = sound()
    del data["revenue"][0]["sponsor_uncertainty"]
    found = rf.revenue_before_authorization(build(data), None)
    assert flags(found) == ["revenue_without_sponsor_uncertainty"]
    assert found[0]["evidence"].endswith("decision record: R1.")


# mutant F26
def test_a_one_time_monitoring_line_does_not_count_as_recurring():
    data = change(sound(), "CM", timing="one_time", unit="USD")
    found = rf.missing_recurring_lines(build(data))
    assert flags(found) == ["missing_recurring_costs"]
    assert "continuous monitoring" in found[0]["evidence"]


# mutant F34
def test_agency_names_are_compared_without_case_or_padding():
    data = sound()
    data["revenue"][1]["agency"] = " example agency one "
    assert flags(rf.single_agency_pipeline(build(data))) == ["single_agency_pipeline"]


# --- placeholders and deadlines


def with_rework(data: dict, **fields) -> dict:
    """Add an assumption that prices the rework risk of crossing a deadline."""
    data["assumptions"].append(assumption("RW", tags=["deadline_rework_risk"], **fields))
    return data


# mutants RF01, RF02
@pytest.mark.parametrize("owner", ["TBC", "-"])
def test_a_rework_assumption_owned_by_a_placeholder_does_not_clear_the_deadline_flag(owner):
    model = build(with_rework(sound(), owner=owner))
    found = rf.timeline_crosses_deadline(model, registry("2027-06-01"))
    assert flags(found) == ["timeline_crosses_deadline"]
    assert rf.deadlines_cleared_by_assumption(model, registry("2027-06-01")) == []


# mutant RF03
def test_a_placeholder_is_recognised_with_spaces_around_it():
    assert rf.is_placeholder("  tbd ") is True
    assert rf.is_placeholder("EXAMPLE CFO") is False


# mutant RF22
@pytest.mark.parametrize("missing", ["as_of", "authorization_month"])
def test_no_cleared_deadline_is_listed_for_a_model_without_a_timeline(missing):
    data = with_rework(sound(revenue=[]))
    data[missing] = None
    if missing == "authorization_month":
        data["authorization_assumption"] = None
    assert rf.deadlines_cleared_by_assumption(build(data), registry("2027-06-01")) == []


# mutants RF25, RF26, RF27
@pytest.mark.parametrize("deadline, listed", [
    ("2026-12-05", False),          # the as_of date itself: not inside the timeline
    ("2026-12-06", True),
    ("2027-07-05", True),           # the authorization date itself: inside
    ("2027-07-06", False),
])
def test_cleared_deadlines_are_those_after_as_of_up_to_the_authorization_date(deadline, listed):
    found = rf.deadlines_cleared_by_assumption(build(with_rework(sound())), registry(deadline))
    assert flags(found) == (["deadline_cleared_by_assumption"] if listed else [])
    if listed:
        assert f"falls after 1 published deadline(s): {deadline}: EXAMPLE cut-off 1" in (
            found[0]["evidence"])
        assert found[0]["evidence"].endswith("priced in assumption RW (owner: EXAMPLE CFO).")


# mutant RF28
def test_cleared_deadlines_are_listed_in_date_order():
    found = rf.deadlines_cleared_by_assumption(
        build(with_rework(sound())), registry("2027-06-01", "2027-03-01"))
    evidence = found[0]["evidence"]
    assert "falls after 2 published deadline(s): 2027-03-01: EXAMPLE cut-off 2" in evidence
    assert evidence.index("2027-03-01") < evidence.index("2027-06-01")


# --- overspend checks, one line at a time


# mutant RF13
def test_a_one_time_staff_cost_in_month_one_is_not_staff_at_full_strength():
    data = sound()
    data["lines"].append(cost_line("S1", 50, wbs="staff", fte=1))
    assert rf.staff_at_full_from_month_one(build(data)) == []


# mutant RF17
def test_a_model_that_holds_only_a_reserve_is_not_short_of_contingency():
    model = build(plain(lines=[cost_line("CT", 100, wbs="contingency")]))
    assert rf.contingency_share(model) == (100.0, 0.0)
    assert rf.contingency_below_class(model, CLASS_TABLE) == []


def one_choice(option_id: str, *lines: dict) -> CostModel:
    """A model whose only scenario picks `option_id` in a group with options `a`
    (build) and `ab` (buy), so one id is the start of the other."""
    data = plain(
        choice_groups=[{"id": "g", "name": "EXAMPLE choice", "options": [
            {"id": "a", "name": "EXAMPLE build", "kind": "build"},
            {"id": "ab", "name": "EXAMPLE buy", "kind": "buy"}]}],
        scenarios=[{"id": "go", "choices": {"g": option_id}}],
    )
    data["lines"] += list(lines)
    return build(data)


# mutant RF30
def test_upkeep_for_one_option_does_not_count_for_an_option_whose_id_it_contains():
    upkeep_of_ab = monthly("LB", 10, wbs="staff", fte=1, when={"g": "ab"})
    found = rf.build_option_without_upkeep(one_choice("a", upkeep_of_ab))
    assert flags(found) == ["build_option_without_upkeep"]
    assert "(g=a)" in found[0]["evidence"]


# mutant RF31
def test_a_bought_option_is_not_asked_for_recurring_build_upkeep():
    fee = monthly("LB", 10, wbs="tooling", vendor="EXAMPLE Vendor", quotes=1, when={"g": "ab"})
    assert rf.build_option_without_upkeep(one_choice("ab", fee)) == []


# --- integrity checks


def moved_authorization(month: int, delta: int) -> dict:
    """choice_model() with authorization in `month` and option b moving it by `delta`."""
    data = choice_model(authorization_month=month, authorization_assumption="AUTH")
    data["choice_groups"][0]["options"][1].update(authorization_delta_months=delta,
                                                  assumption="DELTA")
    data["assumptions"].append(assumption("DELTA", -6, 6))
    return data


# mutants RF36, RF37
def test_a_choice_that_puts_authorization_in_month_zero_is_reported_and_month_one_is_not():
    found = integrity(moved_authorization(2, -2))
    assert flags(found) == ["authorization_month_below_one"]
    assert found[0]["evidence"] == (
        "[scenario go_b] The inputs put authorization before month 1: authorization_month 2 "
        "moved by the chosen options (-2 months) gives month 0; the engine uses month 1.")
    assert integrity(moved_authorization(3, -2)) == []


# mutant RF38
def test_authorization_in_the_last_month_of_the_horizon_is_inside_it():
    assert integrity(with_authorization(12)) == []
    late = with_authorization(13, horizon_years=1)
    assert flags(integrity(late)) == ["authorization_beyond_horizon"]


def extra_lines(*lines: dict, **overrides) -> dict:
    data = plain(**overrides)
    data["lines"] += list(lines)
    return data


# mutant RF40
def test_a_line_with_zero_quantity_is_not_reported_as_never_charged():
    assert integrity(extra_lines(cost_line("L2", 50, quantity=0))) == []


# mutant RF42
def test_a_spread_cost_that_starts_in_the_last_month_is_reported_as_cut_short():
    # 300 over months 12..14 of a 12-month horizon: one third is charged, 200 is not.
    found = integrity(extra_lines(cost_line("L2", 300, start_month=12, duration_months=3)))
    assert flags(found) == ["one_time_line_runs_past_horizon"]
    assert ("line L2 is spread over months 12 to 14 but the horizon ends at month 12: "
            "200 of 300 (PERT mean) is never charged") in found[0]["evidence"]


# mutants RF44, RF45
@pytest.mark.parametrize("staff", [
    monthly("ST", 0, wbs="staff"),                         # costs nothing, so no people
    cost_line("ST", 50, wbs="staff", fte=2),               # one-time: quantity is not headcount
])
def test_staff_lines_that_cannot_mislead_the_headcount_are_not_reported(staff):
    assert integrity(extra_lines(staff)) == []


# mutant RF49
def test_an_assessment_anchor_missing_from_the_registry_is_left_to_the_overspend_check():
    data = change(sound(), "AS", anchor="not-in-registry", assumption=None, quotes=None)
    assert integrity(data) == []
    assert flags(rf.assessment_anchored_to_t5(build(data), registry())) == [
        "assessment_anchor_not_in_registry"]


# mutants RF50, RF51, RF58
def test_values_on_the_edge_of_the_cited_range_are_inside_it():
    # Risk p 0.5 against [0.5, 0.9]; authorization month 6 against [6, 12]; a choice
    # that moves authorization by -2 against [-2, 6].
    data = moved_authorization(6, -2)
    data["risks"] = [risk_entry(p=0.5, assumption="PR")]
    data["assumptions"].append(assumption("PR", 0.5, 0.9))
    with_range(with_range(data, "AUTH", 6, 12), "DELTA", -2, 6)
    assert integrity(data) == []


# mutants RF52, RF53, RF54
@pytest.mark.parametrize("reserve, stop_month", [
    (cost_line("CT", 50, wbs="contingency"), 12),          # stops with the horizon
    (monthly("CT", 5, wbs="contingency", end_month=2), 6),  # recurring, over before the stop
    (cost_line("CT", 50, wbs="contingency", quantity=0), 6),   # charged nothing at all
])
def test_reserves_that_a_stop_does_not_cut_short_are_not_reported(reserve, stop_month):
    data = extra_lines(reserve, scenarios=[{"id": "go"}, {"id": "halt", "stop_month": stop_month}])
    assert integrity(data) == []


# mutant RF55
def test_revenue_that_starts_in_the_last_month_of_the_horizon_is_inside_it():
    assert integrity(plain(revenue=[revenue_line(earliest_month=12)])) == []
    found = integrity(plain(revenue=[revenue_line(earliest_month=13)]))
    assert flags(found) == ["revenue_starts_beyond_horizon"]


# mutant RF57
def test_an_authorization_month_later_than_its_assumption_s_value_is_reported():
    data = with_authorization(6)
    data["assumptions"][1]["value"] = 5
    found = integrity(data)
    assert flags(found) == ["authorization_month_differs_from_assumption"]
    assert found[0]["evidence"] == (
        "authorization_month is 6, but assumption AUTH (owner EXAMPLE CFO) gives 5; the "
        "engine uses 6.")


# mutant RF59
def test_a_model_that_spends_nothing_is_not_told_the_registry_is_missing():
    assert rf.integrity_checks(build(plain(lines=[cost_line("L1", 0)])), registry=None) == []
    assert flags(rf.integrity_checks(build(plain()), registry=None)) == ["registry_not_loaded"]


# --- every check is wired into the lists the command line prints


# mutant RF81
def test_run_all_raises_the_deadline_flag():
    assert overspend(sound()) == []                  # the deadline 2027-08-01 is not crossed
    found = overspend(sound(), registry=registry("2027-06-01"))
    assert flags(found) == ["timeline_crosses_deadline"]
    assert "(2027-07-05, month 7) falls after 1 published deadline(s): 2027-06-01" in (
        found[0]["evidence"])


# mutant RF82
def test_run_all_raises_the_vendor_quote_flag():
    data = sound()
    data["lines"].append(monthly("VN", 1, wbs="tooling", vendor="EXAMPLE Vendor"))
    assert flags(overspend(data)) == ["vendor_line_without_quote"]


def sound_with_choices(*left_out: str) -> dict:
    """sound() with a choice between building (a) and buying (b), each fully costed:
    a has recurring upkeep staff; b has a quoted vendor fee and internal effort."""
    data = sound(
        choice_groups=[{"id": "g", "name": "EXAMPLE choice", "options": [
            {"id": "a", "name": "EXAMPLE build", "kind": "build"},
            {"id": "b", "name": "EXAMPLE buy", "kind": "buy"}]}],
        scenarios=[{"id": "go_a", "choices": {"g": "a"}}, {"id": "go_b", "choices": {"g": "b"}}],
    )
    data["lines"] += [
        monthly("UA", 1, wbs="staff", fte=1, start_month=2, when={"g": "a"}),
        monthly("FB", 1, wbs="tooling", vendor="EXAMPLE Vendor", quotes=1, when={"g": "b"}),
        monthly("EB", 1, wbs="staff", fte=1, start_month=2, when={"g": "b"}),
    ]
    data["lines"] = [line for line in data["lines"] if line["id"] not in left_out]
    return data


# mutants RF83, RF84
def test_run_all_raises_the_build_and_buy_flags_for_the_combination_they_apply_to():
    assert overspend(sound_with_choices()) == []
    built = overspend(sound_with_choices("UA"))
    assert flags(built) == ["build_option_without_upkeep"]
    assert built[0]["evidence"].startswith("[g=a] In-house option 'EXAMPLE build' (g=a)")
    bought = overspend(sound_with_choices("FB"))
    assert flags(bought) == ["buy_option_without_vendor_price"]
    assert bought[0]["evidence"].startswith("[g=b] Bought option 'EXAMPLE buy' (g=b)")


# mutant RF64
def test_a_rework_assumption_in_the_decision_record_lists_the_deadlines_it_clears():
    record = decision_record([assumption("RW", tags=["deadline_rework_risk"])])
    found = rf.run_with_integrity(build(sound()), record, registry("2027-06-01"), CLASS_TABLE)
    assert flags(found) == ["deadline_cleared_by_assumption"]


def run_red_flags(tmp_path, monkeypatch, capsys, data: dict, deadline: str) -> tuple:
    monkeypatch.chdir(tmp_path)
    decision = tmp_path / "decision.yaml"
    decision.write_text(yaml.safe_dump(record_data(), sort_keys=False))
    registry_file = tmp_path / "registry.yaml"
    registry_file.write_text(yaml.safe_dump(registry_data(deadline), sort_keys=False))
    code = rf.main([str(write_model(tmp_path, data)), "--decision", str(decision),
                    "--registry", str(registry_file), "--json"])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# mutants RF66, RF67
def test_the_command_line_reads_the_decision_record_and_the_registry_it_is_given(
        tmp_path, monkeypatch, capsys):
    # R1 points at U9, which the decision record does not define; the registry holds a
    # deadline a month before the modelled authorization.
    data = sound()
    data["revenue"][0]["sponsor_uncertainty"] = "U9"
    code, out, _ = run_red_flags(tmp_path, monkeypatch, capsys, data, "2027-06-01")
    assert code == 0
    assert flags(json.loads(out)) == ["revenue_without_sponsor_uncertainty",
                                      "timeline_crosses_deadline"]


# mutant RF69
def test_the_command_line_reports_an_invalid_model_and_exits_1(tmp_path, monkeypatch, capsys):
    data = change(sound(), "L1", likely=900)
    code, out, err = run_red_flags(tmp_path, monkeypatch, capsys, data, "2027-08-01")
    assert (code, out) == (1, "")
    assert err.startswith("error:") and "need low <= likely <= high" in err


# ================================================================ scripts/xlsx_export.py


def two_year_book(scenario: str):
    """10 a month of cost; revenue of 100 a month from month 3 at half rate in its first
    contract year (months 3..14) and full rate after. Scenario stop14 stops after month 14.

    Monthly sheet: row 2 cost L1, row 3 revenue R1, row 4 Cost P50, row 5 Revenue,
    row 6 Net P50, row 7 Discount factor; month m is in column m + 2 (month 14 = P,
    month 15 = Q, month 24 = Z). Lines sheet: L1 in row 2, Cost P50 in K4.
    """
    data = plain(horizon_years=2, lines=[monthly("L1", 10)],
                 revenue=[revenue_line(ramp=[0.5, 1.0], earliest_month=3)],
                 scenarios=[{"id": "all"}, {"id": "stop14", "stop_month": 14}])
    return xlsx_export.build_workbook(build(data), scenario)


HALF_RATE = "=Revenue!$C$2/12*Revenue!$D$2*0.5"
FULL_RATE = "=Revenue!$C$2/12*Revenue!$D$2*1.0"


# mutants XL09, XL17
def test_the_workbook_of_a_stopped_scenario_charges_nothing_after_the_stop_month():
    book = two_year_book("stop14")
    assert book["Lines"]["H2"].value == 14                       # units: months 1..14
    cost = book["Monthly"]
    assert (cost["P2"].value, cost["Q2"].value, cost["Z2"].value) == ("=Lines!$I$2*1.0", 0, 0)


# mutants XL19, XL21, XL22
def test_the_workbook_revenue_runs_from_its_start_to_the_stop_month_by_contract_year():
    stopped = two_year_book("stop14")["Monthly"]
    assert [stopped[f"{column}3"].value for column in ("D", "E", "O", "P", "Q")] == [
        0, HALF_RATE, HALF_RATE, HALF_RATE, 0]               # months 2, 3, 13, 14, 15
    running = two_year_book("all")["Monthly"]
    assert [running[f"{column}3"].value for column in ("P", "Q", "Z")] == [
        HALF_RATE, FULL_RATE, FULL_RATE]                     # months 14, 15, 24


# mutant XL11
def test_the_workbook_variance_is_the_square_of_the_line_s_total_sd():
    lines = two_year_book("all")["Lines"]
    assert (lines["L2"].value, lines["M2"].value) == ("=J2*H2", "=L2^2")


# mutants XL32, XL33, XL34, XL35, XL43
def test_the_workbook_summary_reads_the_right_class_edge_and_the_revenue_row():
    book = two_year_book("all")
    inputs = book["Inputs"]
    assert (inputs["A7"].value, inputs["A8"].value) == (
        "Class low edge (wide)", "Class high edge (wide)")
    summary = {row[0].value: row[1].value for row in book["Summary"].iter_rows(min_row=2)
               if row[0].value and row[0].value != "Note"}
    pv_revenue = "SUMPRODUCT(Monthly!$C$5:$Z$5,Monthly!$C$7:$Z$7)"
    pv_cost = "SUMPRODUCT(Monthly!$C$4:$Z$4,Monthly!$C$7:$Z$7)"
    assert summary["Risk-adjusted revenue"] == "=SUM(Monthly!$C$5:$Z$5)"
    assert summary["Cost at class low edge"] == "=Lines!$K$4*(1+Inputs!$B$7)"
    assert summary["Cost at class high edge"] == "=Lines!$K$4*(1+Inputs!$B$8)"
    assert summary["NPV at class low edge"] == f"={pv_revenue}-{pv_cost}*(1+Inputs!$B$7)"
    assert summary["NPV at class high edge"] == f"={pv_revenue}-{pv_cost}*(1+Inputs!$B$8)"


# mutants XL40, XL41
@pytest.mark.parametrize("problem", ["missing file", "invalid model"])
def test_the_export_command_exits_1_without_a_workbook_when_the_model_cannot_be_read(
        problem, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "absent.yaml"
    if problem == "invalid model":
        source = write_model(tmp_path, plain(lines=[cost_line("L1", low=100, likely=50,
                                                              high=300)]))
    output = tmp_path / "out" / "cost_model.xlsx"
    assert xlsx_export.main([str(source), str(output)]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("error:") and captured.out == ""
    assert not output.exists()
