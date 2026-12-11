"""Stage-gate option value when stopping beats even a good result, and the exit-cost
stress case's P80 as one distribution rather than the sum of two P80s.

Expected values are worked by hand in the comments.
"""

import math

import pytest

from schemas.cost_model import CostModel
from scripts import cost_engine as ce

Z80 = ce.Z80

CLASS_TABLE = {
    "registry_id": "aace-18r97",
    "classes": {
        4: {"stage": "EXAMPLE", "low": [-0.15, -0.30], "high": [0.20, 0.50],
            "source": "test table", "verified": False},
    },
}


# --- stage gate ---------------------------------------------------------------------------


def test_stopping_can_beat_the_favourable_outcome():
    # favourable 100, unfavourable -300, stop at the gate 150, p 0.3.
    # Commit now: 0.3 x 100 + 0.7 x -300 = -180.
    # Fund to the gate: 0.3 x max(150, 100) + 0.7 x max(150, -300) = 150.
    # (The old formula carried on after a good result: 0.3 x 100 + 0.7 x 150 = 135.)
    value = ce.stage_gate_option_value(100, -300, 150, 0.3)
    assert value["commit_now"] == pytest.approx(-180)
    assert value["fund_to_gate"] == pytest.approx(150)
    assert value["option_value"] == pytest.approx(330)
    assert value["stop_is_better_if_favorable"] is True
    assert value["stop_is_better_if_unfavorable"] is True


def test_carrying_on_after_a_good_result_is_unchanged_when_it_beats_stopping():
    # favourable 100 > stop -120: 0.3 x 100 + 0.7 x max(-120, -300) = 30 - 84 = -54.
    value = ce.stage_gate_option_value(100, -300, -120, 0.3)
    assert value["fund_to_gate"] == pytest.approx(-54)
    assert value["stop_is_better_if_favorable"] is False
    assert value["stop_is_better_if_unfavorable"] is True


def test_the_option_value_is_never_negative():
    for favourable, unfavourable, stop, p in [(100, -300, 150, 0.3), (5, 1, 3, 0.5),
                                              (-10, -20, 0, 0.9), (50, 40, 60, 0.0)]:
        assert ce.stage_gate_option_value(favourable, unfavourable, stop, p)["option_value"] >= 0


def test_the_option_value_method_states_the_max_on_both_branches():
    data = {
        "model_id": "SG", "horizon_years": 1, "estimate_class": 4, "discount_rate": "DR",
        "lines": [{"id": "L1", "wbs": "readiness", "low": 100, "likely": 100, "high": 100,
                   "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "X"}],
        "assumptions": [
            {"id": "DR", "text": "EXAMPLE", "owner": "EXAMPLE CFO", "basis": "EXAMPLE",
             "range": [0, 0.2], "who_can_confirm": "EXAMPLE CFO", "value": 0.0},
            {"id": "X", "text": "EXAMPLE", "owner": "EXAMPLE CFO", "basis": "EXAMPLE",
             "range": ["low", "high"], "who_can_confirm": "EXAMPLE CFO"}],
        "scenarios": [{"id": "good"}, {"id": "bad"}, {"id": "stop"}],
    }
    report = ce.option_value_report(CostModel.model_validate(data), "good", "bad", "stop", 0.5)
    assert "max(stop, favourable)" in report["method"]
    assert "max(stop, unfavourable)" in report["method"]
    assert "stop_is_better_if_favorable" in report["p50"]


# --- exit-cost stress case ------------------------------------------------------------------


def stress_model(rate: float = 0.0) -> dict:
    """One 1,000-mean cost line with sd 200 (400 / 1,000 / 1,600) and one exit line with
    mean 300 and sd 33.33 (200 / 300 / 400), paid in the last month; no revenue."""
    return {
        "model_id": "ST", "horizon_years": 1, "estimate_class": 4, "discount_rate": "DR",
        "lines": [
            {"id": "L1", "wbs": "engineering", "low": 400, "likely": 1000, "high": 1600,
             "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "X"},
            {"id": "EXIT", "wbs": "exit_cost", "low": 200, "likely": 300, "high": 400,
             "unit": "USD", "timing": "contingent", "assumption": "X"},
        ],
        "assumptions": [
            {"id": "DR", "text": "EXAMPLE", "owner": "EXAMPLE CFO", "basis": "EXAMPLE",
             "range": [0, 0.2], "who_can_confirm": "EXAMPLE CFO", "value": rate},
            {"id": "X", "text": "EXAMPLE", "owner": "EXAMPLE CFO", "basis": "EXAMPLE",
             "range": ["low", "high"], "who_can_confirm": "EXAMPLE CFO"}],
    }


def evaluate(data: dict) -> dict:
    return ce.evaluate(CostModel.model_validate(data), class_table=CLASS_TABLE)


def test_the_stress_case_p80_combines_the_two_spreads_in_quadrature():
    # P80 cost = 1,000 + 300 + Z80 x sqrt(200^2 + 33.33^2) = 1,300 + Z80 x 202.76.
    result = evaluate(stress_model())
    stress = result["exit_cost"]["stress_case"]
    combined = 1300 + Z80 * math.sqrt(200 ** 2 + (200 / 6) ** 2)
    assert stress["npv_p80"] == pytest.approx(-combined)
    assert stress["pv_cost_p80"] == pytest.approx(combined)
    assert stress["sd_cost_pv"] == pytest.approx(200)
    assert stress["sd_exit_pv"] == pytest.approx(200 / 6)
    assert stress["npv_p50"] == pytest.approx(-1300)
    # Adding the two P80s gives 1,300 + Z80 x 233.33: a larger P80 cost than the combined one.
    summed = 1300 + Z80 * (200 + 200 / 6)
    assert -stress["npv_p80"] < summed
    assert "independent" in stress["note"] and "not the sum of the two P80s" in stress["note"]


def test_the_stress_case_reads_the_cost_spread_from_the_reported_p80():
    # With discounting the program's PV P80 is PV P50 x (P80 / P50); the sd the stress
    # case uses is (PV P80 - PV P50) / Z80, and the exit sd is discounted to its month.
    result = evaluate(stress_model(rate=0.10))
    stress = result["exit_cost"]["stress_case"]
    pv_cost_p50 = -result["npv"]["p50"]
    pv_cost_p80 = -result["npv"]["p80"]
    sd_cost = (pv_cost_p80 - pv_cost_p50) / Z80
    exit_df = ce.discount_factor(12, 0.10)
    sd_exit = 200 / 6 * exit_df
    assert stress["sd_cost_pv"] == pytest.approx(sd_cost)
    assert stress["sd_exit_pv"] == pytest.approx(sd_exit)
    expected = pv_cost_p50 + 300 * exit_df + Z80 * math.sqrt(sd_cost ** 2 + sd_exit ** 2)
    assert stress["npv_p80"] == pytest.approx(-expected)


def test_with_no_cost_spread_the_stress_case_p80_is_the_exit_p80():
    data = stress_model()
    data["lines"][0].update(low=1000, likely=1000, high=1000)
    stress = evaluate(data)["exit_cost"]["stress_case"]
    report = evaluate(data)["exit_cost"]
    assert stress["npv_p80"] == pytest.approx(-(1000 + report["pv_p80"]))
