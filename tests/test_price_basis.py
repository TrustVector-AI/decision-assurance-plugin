"""Price basis: price year, real or nominal discount rate, and per-line escalation.

The GAO Cost Estimating Guide and OMB Circular A-94 ask an estimate to state what
year's dollars it is in and to match the discount rate to the dollars: a real rate
with constant dollars, a nominal rate with inflated (escalated) dollars. Expected
values are worked by hand in the comments.
"""

import math

import pytest
from pydantic import ValidationError

from schemas.cost_model import CostModel
from scripts import cost_engine as ce
from scripts import red_flags as rf

CLASS_TABLE = {
    "registry_id": "aace-18r97",
    "classes": {
        4: {"stage": "EXAMPLE", "low": [-0.15, -0.30], "high": [0.20, 0.50],
            "source": "test table", "verified": False},
    },
}


def assumption(assumption_id: str, low="low", high="high", **fields) -> dict:
    data = {"id": assumption_id, "text": "EXAMPLE assumption", "owner": "EXAMPLE CFO",
            "basis": "EXAMPLE basis", "range": [low, high], "who_can_confirm": "EXAMPLE CFO"}
    data.update(fields)
    return data


def monthly(line_id: str, low: float, likely: float, high: float, **fields) -> dict:
    data = {"id": line_id, "wbs": "staff", "low": low, "likely": likely, "high": high,
            "unit": "USD per month", "timing": "recurring", "start_month": 1, "assumption": "X"}
    data.update(fields)
    return data


def model_data(years: int = 3, rate: float = 0.0, **overrides) -> dict:
    data = {
        "model_id": "PB",
        "horizon_years": years,
        "estimate_class": 4,
        "discount_rate": "DR",
        "lines": [monthly("L1", 1000, 1000, 1000, escalation_rate=0.03)],
        "assumptions": [assumption("DR", 0.0, 0.2, value=rate), assumption("X"),
                        assumption("AUTH", 1, 12)],
    }
    data.update(overrides)
    return data


def build(data: dict) -> CostModel:
    return CostModel.model_validate(data)


def evaluate(data: dict, scenario: str = "base", **kwargs) -> dict:
    return ce.evaluate(build(data), scenario, class_table=CLASS_TABLE, **kwargs)


def price_flags(data: dict) -> list[dict]:
    return [item for item in rf.integrity_checks(build(data), None, None)
            if item["flag"] in ("price_basis_unstated", "nominal_rate_constant_dollars")]


# --- schema ---------------------------------------------------------------------------


def test_the_new_fields_are_optional_and_default_to_unstated_and_no_escalation():
    data = model_data()
    data["lines"] = [monthly("L1", 1000, 1000, 1000)]
    model = build(data)
    assert model.price_year is None and model.rate_basis is None
    assert model.lines[0].escalation_rate == 0.0


@pytest.mark.parametrize("rate", [0.51, -0.21])
def test_an_escalation_rate_outside_minus_20_to_plus_50_percent_is_rejected(rate):
    data = model_data()
    data["lines"][0]["escalation_rate"] = rate
    with pytest.raises(ValidationError):
        build(data)


def test_rate_basis_is_real_or_nominal_only():
    with pytest.raises(ValidationError):
        build(model_data(rate_basis="mixed"))
    assert build(model_data(rate_basis="nominal", price_year=2026)).rate_basis == "nominal"


# --- escalation in the engine -------------------------------------------------------------


def test_escalation_compounds_once_per_model_year():
    # 1,000 a month at 3%: year 1 12,000; year 2 12,360; year 3 12,730.80 -> 37,090.80.
    result = evaluate(model_data())
    years = [row["cost_p50"] for row in result["by_year"]]
    assert years == pytest.approx([12000.0, 12360.0, 12730.8])
    assert result["totals"]["cost_p50"] == pytest.approx(37090.8)
    assert result["monthly"]["cost_p50"][11] == pytest.approx(1000.0)     # month 12, year 0
    assert result["monthly"]["cost_p50"][12] == pytest.approx(1030.0)     # month 13, year 1
    assert result["lines"][0]["escalation_rate"] == 0.03


def test_ten_years_at_three_percent_is_about_a_third_more_in_the_last_year():
    # 200,000 a year from 1 to 10 years: year 10 is 200,000 x 1.03^9 = 260,954.65.
    data = model_data(years=10)
    data["lines"] = [monthly("L1", 200000 / 12, 200000 / 12, 200000 / 12, escalation_rate=0.03)]
    years = [row["cost_p50"] for row in evaluate(data)["by_year"]]
    assert years[0] == pytest.approx(200000.0)
    assert years[9] == pytest.approx(200000 * 1.03 ** 9)
    assert years[9] / years[0] - 1 == pytest.approx(0.3048, abs=1e-4)


def test_no_escalation_leaves_the_factors_exactly_as_before():
    model = build(model_data(lines=[monthly("L1", 1, 2, 3, quantity=2, ramp_months=3)]))
    factors = ce.line_factors(model.lines[0], 36)
    assert factors == [2 * ramp for ramp in ce.line_ramps(model.lines[0], 36)]


def test_a_one_time_line_escalates_by_the_year_it_falls_in():
    line = {"id": "L1", "wbs": "assessment", "low": 100, "likely": 100, "high": 100,
            "unit": "USD", "timing": "one_time", "start_month": 25, "assumption": "X",
            "escalation_rate": 0.1}
    result = evaluate(model_data(lines=[line]))
    assert result["totals"]["cost_p50"] == pytest.approx(121.0)            # 100 x 1.1^2


def test_fte_is_not_escalated():
    result = evaluate(model_data(lines=[monthly("L1", 1000, 1000, 1000, fte=1,
                                                escalation_rate=0.1)]))
    assert result["staffing"]["fte_months"] == pytest.approx(36.0)
    assert result["staffing"]["steady_state_fte"] == pytest.approx(1.0)


def escalated_model() -> dict:
    """Two escalated lines with a range, a revenue line, authorization and a rate range,
    so every cost path has something to compute."""
    return model_data(
        rate=0.08,
        authorization_month=4,
        authorization_assumption="AUTH",
        lines=[
            monthly("L1", 800, 1000, 1500, escalation_rate=0.04, ramp_months=3),
            {"id": "L2", "wbs": "assessment", "low": 50000, "likely": 60000, "high": 90000,
             "unit": "USD per year", "timing": "recurring", "period_months": 12,
             "start_month": 2, "assumption": "X", "escalation_rate": 0.05},
            monthly("L3", 200, 200, 200, wbs="hosting_delta"),             # not escalated
        ],
        revenue=[{"id": "R1", "customer": "EXAMPLE Agency", "acv": 240000, "p_stage": 0.6,
                  "ramp": [0.5, 1.0], "earliest_month": 4, "depends_on_authorization": True,
                  "assumption": "X"}],
    )


def test_every_cost_path_agrees_on_escalated_lines():
    data = escalated_model()
    model = build(data)
    scenario = model.scenario("base")
    rate = model.discount_rate_value
    auth = ce.effective_authorization_month(model, scenario)
    result = evaluate(data)
    base_npv = result["npv"]["p50"]

    # 1. Escalated cost by hand, month by month, against evaluate's monthly stream.
    by_hand_pv = 0.0
    by_hand_total = 0.0
    for line in model.lines:
        mean = ce.pert_mean(line.low, line.likely, line.high)
        for index, ramp in enumerate(ce.line_ramps(line, model.horizon_months, None, auth)):
            amount = mean * line.quantity * ramp * (1 + line.escalation_rate) ** (index // 12)
            by_hand_total += amount
            by_hand_pv += amount * (1 + rate) ** (-(index + 1) / 12)
    assert result["totals"]["cost_p50"] == pytest.approx(by_hand_total)
    assert sum(result["monthly"]["cost_p50"]) == pytest.approx(by_hand_total)

    # 2. The sensitivity NPV (_npv_p50) at the model's own inputs is evaluate's NPV.
    assert ce._npv_p50(model, scenario, auth, rate) == pytest.approx(base_npv)
    pv_revenue = ce.present_value(result["monthly"]["revenue"], rate)
    assert pv_revenue - by_hand_pv == pytest.approx(base_npv)

    # 3. The tornado moves each line by (mean - low) x its escalated discounted units.
    for line, item in zip(model.lines, result["lines"]):
        pv_units = sum(
            line.quantity * ramp * (1 + line.escalation_rate) ** (index // 12)
            * (1 + rate) ** (-(index + 1) / 12)
            for index, ramp in enumerate(ce.line_ramps(line, model.horizon_months, None, auth)))
        assert item["pv_units"] == pytest.approx(pv_units)
        row = next((r for r in result["tornado"] if r["id"] == line.id), None)
        if row is not None and line.high > line.low:
            assert row["npv_at_low"] - base_npv == pytest.approx((item["pert_mean"] - line.low) * pv_units)

    # 4. Monte Carlo with every line fixed at its mean gives the analytic P50.
    fixed = escalated_model()
    for line in fixed["lines"]:
        mean = (line["low"] + 4 * line["likely"] + line["high"]) / 6
        line.update(low=mean, likely=mean, high=mean)
    simulated = ce.simulate(build(fixed), runs=20)
    assert simulated["npv_p50"] == pytest.approx(base_npv)
    assert simulated["cost_p50"] == pytest.approx(by_hand_total)

    # 5. The discount-rate sweep at the model's rate is the same NPV again.
    rows, _ = ce.assumption_sensitivity(model)
    swept = next(row for row in rows if row["input"] == "discount_rate")
    assert ce._npv_p50(model, scenario, auth, swept["low"]) == pytest.approx(swept["npv_at_low"])

    # 6. The red-flag totals read the same factors.
    staff = model.lines[0]
    assert ce.pert_mean(staff.low, staff.likely, staff.high) * sum(
        ce.line_factors(staff, model.horizon_months, None, auth)) == pytest.approx(
        result["lines"][0]["total_mean"])


# --- reporting ---------------------------------------------------------------------------


def test_the_result_states_the_price_basis_and_the_escalation():
    result = evaluate(escalated_model() | {"price_year": 2026, "rate_basis": "nominal"})
    basis = result["price_basis"]
    assert basis["price_year"] == 2026
    assert basis["rate_basis"] == "nominal"
    assert basis["stated"] is True
    assert basis["escalation_by_line"] == {"L1": 0.04, "L2": 0.05, "L3": 0.0}
    assert basis["escalated_lines"] == {"L1": 0.04, "L2": 0.05}
    assert "escalation" in result["method"]
    text = ce.render(result)
    assert "Price basis: price year 2026; rate basis nominal; escalated lines: L1 +4.0%/yr, L2 +5.0%/yr" in text


def test_an_unstated_basis_is_reported_as_not_stated():
    result = evaluate(model_data())
    assert result["price_basis"]["stated"] is False
    assert "Price basis: price year not stated; rate basis not stated" in ce.render(result)


# --- red flags ------------------------------------------------------------------------------


def test_a_missing_price_year_or_rate_basis_raises_price_basis_unstated():
    found = price_flags(model_data())
    assert [item["flag"] for item in found] == ["price_basis_unstated"]
    assert "price_year and rate_basis are missing" in found[0]["evidence"]
    assert "Do not pick one" in found[0]["fix"]
    only_year = price_flags(model_data(price_year=2026))
    assert [item["flag"] for item in only_year] == ["price_basis_unstated"]
    assert "rate_basis is missing" in only_year[0]["evidence"]
    assert price_flags(model_data(price_year=2026, rate_basis="real")) == []


def test_a_nominal_rate_on_constant_dollars_is_flagged():
    data = model_data(price_year=2026, rate_basis="nominal", rate=0.10)
    data["lines"][0]["escalation_rate"] = 0.0
    found = price_flags(data)
    assert [item["flag"] for item in found] == ["nominal_rate_constant_dollars"]
    assert "rate_basis is nominal (discount rate 0.1, assumption DR) over 3 years" in found[0]["evidence"]
    assert "2026 dollars" in found[0]["evidence"]
    assert "escalation_rate" in found[0]["fix"]


def test_a_nominal_rate_with_an_escalated_line_is_not_flagged():
    assert price_flags(model_data(price_year=2026, rate_basis="nominal")) == []


def test_a_real_rate_is_not_flagged_with_or_without_escalation():
    assert price_flags(model_data(price_year=2026, rate_basis="real")) == []      # escalated
    data = model_data(price_year=2026, rate_basis="real")
    data["lines"][0]["escalation_rate"] = 0.0
    assert price_flags(data) == []


def test_a_one_year_horizon_is_not_flagged_for_a_nominal_rate():
    data = model_data(years=1, price_year=2026, rate_basis="nominal")
    data["lines"][0]["escalation_rate"] = 0.0
    assert price_flags(data) == []


def test_a_model_that_spends_nothing_is_not_asked_for_a_price_basis():
    data = model_data(lines=[monthly("L1", 0, 0, 0)])
    assert price_flags(data) == []


def test_the_flags_are_in_the_integrity_list():
    assert "price_basis_unstated" in rf.INTEGRITY_FLAGS
    assert "nominal_rate_constant_dollars" in rf.INTEGRITY_FLAGS


def test_escalation_moves_npv_by_the_amount_worked_by_hand():
    # One 1,200-a-year line (100 a month) over 2 years at 0% discount: 10% escalation
    # adds 120 in year 2.
    flat = model_data(years=2, lines=[monthly("L1", 100, 100, 100)])
    grown = model_data(years=2, lines=[monthly("L1", 100, 100, 100, escalation_rate=0.1)])
    assert evaluate(flat)["npv"]["p50"] - evaluate(grown)["npv"]["p50"] == pytest.approx(120.0)
    assert math.isclose(evaluate(grown)["totals"]["cost_p50"], 2520.0)
