"""Cost engine tests. Every expected value below was worked out by hand; the working
is in the comments so a reviewer can redo it without running the code."""

import datetime
import json
from pathlib import Path

import pytest

from schemas import CostModel
from schemas.loader import load_cost_model
from scripts import cost_engine as ce

ROOT = Path(__file__).resolve().parent.parent

ASSUMPTIONS = [
    {
        "id": "DR",
        "text": "EXAMPLE discount rate",
        "owner": "EXAMPLE CFO",
        "basis": "EXAMPLE",
        "range": [0.0, 0.25],
        "who_can_confirm": "EXAMPLE CFO",
        "value": 0.0,
    },
    {
        "id": "AUTH",
        "text": "EXAMPLE authorization month",
        "owner": "EXAMPLE",
        "basis": "EXAMPLE",
        "range": [6, 12],
        "who_can_confirm": "EXAMPLE",
    },
    {
        "id": "X",
        "text": "EXAMPLE generic assumption",
        "owner": "EXAMPLE",
        "basis": "EXAMPLE",
        "range": ["low", "high"],
        "who_can_confirm": "EXAMPLE",
    },
]

# Class table used by the tests, independent of the shipped YAML.
CLASS_TABLE = {
    "registry_id": "aace-18r97",
    "classes": {
        4: {"stage": "EXAMPLE", "low": [-0.15, -0.30], "high": [0.20, 0.50],
            "source": "test table", "verified": False},
    },
}


def base_model(rate: float = 0.0, **overrides) -> dict:
    """M1: three lines and one revenue line over a 12-month horizon.

    L1 one-time, month 1, quantity 2, 60/100/200:
        PERT = (60 + 400 + 200) / 6 = 110; sd = 140 / 6 = 23.3333
        total = 220; total sd = 46.6667
    L2 recurring from month 3, ramp 2, quantity 1, 8/10/18:
        PERT = (8 + 40 + 18) / 6 = 11; sd = 10 / 6 = 1.6667
        month 3 at 1/2, months 4..12 at 1 -> 0.5 + 9 = 9.5 units
        total = 104.5; total sd = 15.8333
    L3 recurring every 12 months from month 6, 50/50/50: one charge of 50, sd 0
    Cost P50 = 220 + 104.5 + 50 = 374.5
    sigma = sqrt(46.6667^2 + 15.8333^2) = sqrt(2177.7778 + 250.6944) = 49.2795
    Cost P80 = 374.5 + 0.841621 * 49.2795 = 415.9747

    R1 acv 1200, p_stage 0.5, ramp [0.5, 1.0], earliest month 3, needs authorization
    (month 7): months 7..12 at 1200/12 * 0.5 * 0.5 = 25 -> 150
    """
    data = {
        "model_id": "M1",
        "horizon_years": 1,
        "estimate_class": 4,
        "discount_rate": "DR",
        "authorization_month": 7,
        "authorization_assumption": "AUTH",
        "lines": [
            {"id": "L1", "wbs": "readiness", "low": 60, "likely": 100, "high": 200,
             "unit": "USD", "quantity": 2, "timing": "one_time", "start_month": 1,
             "anchor": "gsa-calc"},
            {"id": "L2", "wbs": "staff", "low": 8, "likely": 10, "high": 18,
             "unit": "USD per month", "timing": "recurring", "start_month": 3,
             "ramp_months": 2, "anchor": "bls-oews"},
            {"id": "L3", "wbs": "assessment", "low": 50, "likely": 50, "high": 50,
             "unit": "USD", "timing": "recurring", "start_month": 6,
             "period_months": 12, "assumption": "X", "quotes": 2},
        ],
        "revenue": [
            {"id": "R1", "customer": "EXAMPLE Agency", "acv": 1200, "p_stage": 0.5,
             "ramp": [0.5, 1.0], "earliest_month": 3, "depends_on_authorization": True,
             "assumption": "X", "sponsor_uncertainty": "U1"},
        ],
        "assumptions": [dict(a) for a in ASSUMPTIONS],
        "scenarios": [
            {"id": "with_revenue", "revenue": "all"},
            {"id": "no_revenue", "revenue": "none"},
            {"id": "stop4", "revenue": "none", "stop_month": 4},
        ],
    }
    data["assumptions"][0]["value"] = rate
    data.update(overrides)
    return data


def m1(rate: float = 0.0, **overrides) -> CostModel:
    return CostModel.model_validate(base_model(rate, **overrides))


def evaluate(model: CostModel, scenario: str = "with_revenue", **kwargs) -> dict:
    return ce.evaluate(model, scenario, class_table=CLASS_TABLE, **kwargs)


# --- three-point estimates ----------------------------------------------------


def test_pert_mean_and_sd():
    assert ce.pert_mean(60, 100, 200) == pytest.approx(110.0)
    assert ce.pert_mean(8, 10, 18) == pytest.approx(11.0)
    assert ce.pert_sd(60, 200) == pytest.approx(23.33333, abs=1e-5)
    assert ce.pert_mean(50, 50, 50) == 50.0


def test_z80_constant():
    assert ce.Z80 == pytest.approx(0.841621, abs=1e-6)


# --- schedules ----------------------------------------------------------------


def test_one_time_line_is_charged_once_times_quantity():
    line = m1().lines[0]
    factors = ce.line_factors(line, 12)
    assert factors == [2.0] + [0.0] * 11


def test_recurring_line_respects_start_month_and_ramp():
    line = m1().lines[1]
    factors = ce.line_factors(line, 12)
    assert factors == [0, 0, 0.5, 1, 1, 1, 1, 1, 1, 1, 1, 1]
    assert sum(factors) == 9.5


def test_annual_line_is_charged_every_twelve_months():
    data = base_model()
    data["horizon_years"] = 3
    line = CostModel.model_validate(data).lines[2]
    factors = ce.line_factors(line, 36)
    charged = [i + 1 for i, f in enumerate(factors) if f]
    assert charged == [6, 18, 30]


def test_end_month_and_stop_month_cut_a_recurring_line():
    data = base_model()
    data["lines"][1]["end_month"] = 5
    line = CostModel.model_validate(data).lines[1]
    assert sum(ce.line_factors(line, 12)) == 0.5 + 1 + 1          # months 3, 4, 5
    assert sum(ce.line_factors(line, 12, stop_month=4)) == 1.5    # months 3, 4


def test_one_time_line_after_stop_month_is_not_charged():
    data = base_model()
    data["lines"][0]["start_month"] = 6
    line = CostModel.model_validate(data).lines[0]
    assert sum(ce.line_factors(line, 12, stop_month=4)) == 0


def test_revenue_never_starts_before_authorization():
    model = m1()
    stream = ce.revenue_stream(model.revenue[0], 12, model.authorization_month)
    assert stream[:6] == [0.0] * 6            # months 1..6: nothing, although earliest is 3
    assert stream[6:] == [25.0] * 6           # months 7..12
    assert ce.revenue_start_month(model.revenue[0], 7) == 7


def test_revenue_that_does_not_need_authorization_starts_at_earliest_month():
    data = base_model()
    data["revenue"][0]["depends_on_authorization"] = False
    model = CostModel.model_validate(data)
    stream = ce.revenue_stream(model.revenue[0], 12, model.authorization_month)
    assert stream[:2] == [0.0, 0.0]
    assert sum(stream) == 10 * 25.0           # months 3..12


def test_revenue_ramp_steps_up_each_contract_year():
    data = base_model()
    data["horizon_years"] = 2
    model = CostModel.model_validate(data)
    stream = ce.revenue_stream(model.revenue[0], 24, model.authorization_month)
    # months 7..18 at 25, months 19..24 at 1200/12 * 0.5 * 1.0 = 50
    assert stream[6:18] == [25.0] * 12
    assert stream[18:] == [50.0] * 6
    assert sum(stream) == 600.0


def test_won_customer_revenue_ignores_stage_probability():
    model = m1()
    won = ce.revenue_stream(model.revenue[0], 12, 7, risk_adjusted=False)
    assert sum(won) == 300.0                  # 6 months at 1200/12 * 0.5 ramp


# --- totals -------------------------------------------------------------------


def test_line_totals():
    lines = {row["id"]: row for row in evaluate(m1())["lines"]}
    assert lines["L1"]["total_mean"] == pytest.approx(220.0)
    assert lines["L1"]["total_sd"] == pytest.approx(46.66667, abs=1e-5)
    assert lines["L2"]["units"] == 9.5
    assert lines["L2"]["total_mean"] == pytest.approx(104.5)
    assert lines["L2"]["total_sd"] == pytest.approx(15.83333, abs=1e-5)
    assert lines["L3"]["total_mean"] == 50.0
    assert lines["L3"]["total_sd"] == 0.0
    assert lines["L1"]["basis"] == "anchor:gsa-calc"
    assert lines["L3"]["basis"] == "assumption:X"


def test_p50_and_p80_totals():
    totals = evaluate(m1())["totals"]
    assert totals["cost_p50"] == pytest.approx(374.5)
    assert totals["sigma"] == pytest.approx(49.2795, abs=1e-4)
    assert totals["cost_p80"] == pytest.approx(415.9747, abs=1e-3)
    assert totals["one_time_p50"] == pytest.approx(220.0)
    assert totals["recurring_p50"] == pytest.approx(154.5)
    assert totals["revenue_risk_adjusted"] == pytest.approx(150.0)


def test_monthly_streams():
    monthly = evaluate(m1())["monthly"]
    # month: 1 -> 220 (L1); 3 -> 5.5; 4, 5 -> 11; 6 -> 11 + 50; 7..12 -> 11
    assert monthly["cost_p50"] == pytest.approx([220, 0, 5.5, 11, 11, 61, 11, 11, 11, 11, 11, 11])
    assert monthly["one_time_p50"][0] == 220
    assert sum(monthly["recurring_p50"]) == pytest.approx(154.5)
    assert sum(monthly["cost_p80"]) == pytest.approx(415.9747, abs=1e-3)
    # P80 stream is the P50 stream scaled by P80 / P50
    assert monthly["cost_p80"][0] / monthly["cost_p50"][0] == pytest.approx(415.9747 / 374.5, abs=1e-5)
    assert monthly["net_p50"][6] == pytest.approx(25 - 11)


def test_totals_by_wbs_and_missing_elements():
    totals = evaluate(m1())["totals"]
    assert totals["by_wbs"]["readiness"] == pytest.approx(220.0)
    assert totals["by_wbs"]["staff"] == pytest.approx(104.5)
    assert totals["by_wbs"]["assessment"] == 50.0
    assert totals["by_wbs"]["conmon"] == 0.0
    assert totals["missing_wbs"] == [
        "engineering", "hosting_delta", "tooling", "conmon", "gtm",
        "opportunity_cost", "contingency",
    ]


def test_scenarios_change_revenue_and_stop_costs():
    model = m1()
    assert evaluate(model, "no_revenue")["npv"]["p50"] == pytest.approx(-374.5)
    # stop at month 4: L1 220 + L2 (5.5 + 11) = 236.5; L3 (month 6) never charged
    stopped = evaluate(model, "stop4")
    assert stopped["totals"]["cost_p50"] == pytest.approx(236.5)
    assert stopped["npv"]["p50"] == pytest.approx(-236.5)


def test_implicit_base_scenario_includes_all_revenue():
    data = base_model()
    del data["scenarios"]
    result = ce.evaluate(CostModel.model_validate(data), class_table=CLASS_TABLE)
    assert result["scenario"] == "base"
    assert result["totals"]["revenue_risk_adjusted"] == pytest.approx(150.0)


def test_unknown_scenario_raises():
    with pytest.raises(KeyError):
        evaluate(m1(), "nope")


# --- NPV, payback, break-even ---------------------------------------------------


def test_npv_at_zero_discount_rate():
    npv = evaluate(m1())["npv"]
    assert npv["p50"] == pytest.approx(150 - 374.5)             # -224.5
    assert npv["p80"] == pytest.approx(150 - 415.9747, abs=1e-3)


def test_discount_factor():
    assert ce.discount_factor(12, 0.12) == pytest.approx(1 / 1.12)
    assert ce.discount_factor(6, 0.21) == pytest.approx(1 / 1.1)   # sqrt(1.21) = 1.1
    assert ce.discount_factor(24, 0.10) == pytest.approx(1 / 1.21)


def test_npv_discounts_by_month():
    # One cost of 1120 in month 12 at 12% -> PV 1000.
    # Revenue acv 2688, p 1, from month 12 -> 224 in month 12 -> PV 200.
    data = base_model(rate=0.12)
    data["authorization_month"] = None
    data["authorization_assumption"] = None
    data["lines"] = [
        {"id": "L1", "wbs": "readiness", "low": 1120, "likely": 1120, "high": 1120,
         "unit": "USD", "timing": "one_time", "start_month": 12, "assumption": "X"}
    ]
    data["revenue"] = [
        {"id": "R1", "customer": "EXAMPLE", "acv": 2688, "p_stage": 1.0, "ramp": 1,
         "earliest_month": 12, "depends_on_authorization": False, "assumption": "X"}
    ]
    result = evaluate(CostModel.model_validate(data))
    assert result["npv"]["p50"] == pytest.approx(200 - 1000)
    assert result["npv"]["p80"] == pytest.approx(200 - 1000)      # no spread, so P80 = P50


def test_payback_month():
    # -100 in month 1, then +30 a month: -70, -40, -10, +20 -> month 5
    assert ce.payback_month([-100, 30, 30, 30, 30, 30]) == 5
    assert ce.payback_month([-100, 30, 30]) is None
    assert ce.payback_month([0, 0, 10]) is None                   # no outflow yet
    assert ce.payback_month([-50, 50]) == 2


def test_payback_from_model():
    data = base_model()
    data["authorization_month"] = None
    data["authorization_assumption"] = None
    data["lines"] = [
        {"id": "L1", "wbs": "readiness", "low": 100, "likely": 100, "high": 100,
         "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "X"}
    ]
    data["revenue"] = [
        {"id": "R1", "customer": "EXAMPLE", "acv": 360, "p_stage": 1.0, "ramp": 1,
         "earliest_month": 2, "depends_on_authorization": False, "assumption": "X"}
    ]
    result = evaluate(CostModel.model_validate(data))
    assert result["payback_month"] == {"p50": 5, "p80": 5}
    assert evaluate(m1())["payback_month"] == {"p50": None, "p80": None}


def test_break_even_customers():
    assert ce.break_even_customers(1000, [400, 200]) == 4         # 1000 / 300 = 3.33 -> 4
    assert ce.break_even_customers(900, [300]) == 3
    assert ce.break_even_customers(1000, []) is None
    assert ce.break_even_customers(1000, [0.0]) is None
    # M1: one won customer is worth 300; 374.5 / 300 and 415.97 / 300 both round up to 2
    assert evaluate(m1())["break_even_customers"] == {"p50": 2, "p80": 2}


# --- estimate class -------------------------------------------------------------


def test_class_bounds_from_table():
    bounds = ce.class_bounds(4, CLASS_TABLE)
    assert (bounds["low_narrow"], bounds["low_wide"]) == (-0.15, -0.30)
    assert (bounds["high_narrow"], bounds["high_wide"]) == (0.20, 0.50)
    assert bounds["verified"] is False
    assert bounds["registry_id"] == "aace-18r97"


def test_class_range_edges():
    c = evaluate(m1())["class_range"]
    assert c["cost_low_wide"] == pytest.approx(374.5 * 0.70)      # 262.15
    assert c["cost_high_wide"] == pytest.approx(374.5 * 1.50)     # 561.75
    assert c["npv_low_wide"] == pytest.approx(150 - 262.15)
    assert c["npv_high_wide"] == pytest.approx(150 - 561.75)
    assert c["cost_high_narrow"] == pytest.approx(374.5 * 1.20)


def test_shipped_class_table_has_five_sourced_rows():
    table = ce.load_class_table()
    assert sorted(table["classes"]) == [1, 2, 3, 4, 5]
    for row in table["classes"].values():
        assert row["source"]
        assert isinstance(row["verified"], bool)
        assert row["low"][0] <= 0 and row["high"][0] >= 0
    assert ce.class_bounds(5)["high_wide"] == 1.00


# --- tornado --------------------------------------------------------------------


def test_tornado_ranking():
    rows = evaluate(m1())["tornado"]
    assert [r["id"] for r in rows] == ["L1", "L2", "L3"]
    # L1: NPV at low = -224.5 + (110 - 60) * 2 = -124.5; at high = -224.5 - 90 * 2 = -404.5
    assert rows[0]["npv_at_low"] == pytest.approx(-124.5)
    assert rows[0]["npv_at_high"] == pytest.approx(-404.5)
    assert rows[0]["swing"] == pytest.approx(280.0)
    # L2: (11 - 8) * 9.5 = 28.5 up, (18 - 11) * 9.5 = 66.5 down -> swing 95
    assert rows[1]["swing"] == pytest.approx(95.0)
    assert rows[2]["swing"] == 0.0


def test_tornado_keeps_the_top_five():
    data = base_model()
    for i in range(4, 10):
        data["lines"].append(
            {"id": f"L{i}", "wbs": "tooling", "low": 1, "likely": 2, "high": 3 + i,
             "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "X"}
        )
    rows = evaluate(CostModel.model_validate(data))["tornado"]
    assert len(rows) == 5
    assert rows[0]["id"] == "L1"


# --- Monte Carlo ----------------------------------------------------------------


def test_percentile_interpolates():
    assert ce.percentile([5, 1, 3, 2, 4], 0.5) == 3
    assert ce.percentile([1, 2, 3, 4, 5], 0.8) == pytest.approx(4.2)
    assert ce.percentile([7], 0.8) == 7


def test_monte_carlo_is_off_by_default():
    assert evaluate(m1())["monte_carlo"] is None


def test_monte_carlo_is_reproducible_and_bounded():
    first = evaluate(m1(), monte_carlo=True, runs=2000)["monte_carlo"]
    second = evaluate(m1(), monte_carlo=True, runs=2000)["monte_carlo"]
    assert first == second
    assert first["seed"] == ce.DEFAULT_SEED and first["runs"] == 2000
    # cheapest possible: 60*2 + 8*9.5 + 50 = 246; dearest: 200*2 + 18*9.5 + 50 = 621
    assert 246 <= first["cost_p50"] <= first["cost_p80"] <= 621
    assert first["npv_p80"] <= first["npv_p50"]


def test_monte_carlo_on_a_model_with_no_spread_is_exact():
    data = base_model()
    for line in data["lines"]:
        line["low"] = line["high"] = line["likely"]
    result = evaluate(CostModel.model_validate(data), monte_carlo=True, runs=50)["monte_carlo"]
    # 100*2 + 10*9.5 + 50 = 345
    assert result["cost_p50"] == pytest.approx(345.0)
    assert result["cost_p80"] == pytest.approx(345.0)
    assert result["npv_p50"] == pytest.approx(150 - 345.0)


# --- option value ---------------------------------------------------------------


def test_stage_gate_option_value():
    # commit now: 0.3 * 100 + 0.7 * -300 = -180
    # fund to gate: 0.3 * 100 + 0.7 * max(-120, -300) = -54
    result = ce.stage_gate_option_value(100, -300, -120, 0.3)
    assert result["commit_now"] == pytest.approx(-180)
    assert result["fund_to_gate"] == pytest.approx(-54)
    assert result["option_value"] == pytest.approx(126)
    assert result["stop_is_better_if_unfavorable"] is True


def test_option_value_is_zero_when_stopping_is_worse():
    result = ce.stage_gate_option_value(100, -300, -400, 0.3)
    assert result["option_value"] == pytest.approx(0)
    assert result["stop_is_better_if_unfavorable"] is False


def test_option_value_rejects_bad_probability():
    with pytest.raises(ValueError):
        ce.stage_gate_option_value(1, 1, 1, 1.5)


def test_option_value_from_model_scenarios():
    # favourable -224.5, unfavourable -374.5, stop at month 4 -236.5, p = 0.4
    # commit now = 0.4 * -224.5 + 0.6 * -374.5 = -314.5
    # fund to gate = 0.4 * -224.5 + 0.6 * -236.5 = -231.7
    result = ce.option_value_for(m1(), "with_revenue", "no_revenue", "stop4", 0.4)
    assert result["commit_now"] == pytest.approx(-314.5)
    assert result["fund_to_gate"] == pytest.approx(-231.7)
    assert result["option_value"] == pytest.approx(82.8)


def test_scenario_npv_levels():
    assert ce.scenario_npv(m1(), "no_revenue", "p50") == pytest.approx(-374.5)
    assert ce.scenario_npv(m1(), "no_revenue", "p80") == pytest.approx(-415.9747, abs=1e-3)
    with pytest.raises(ValueError):
        ce.scenario_npv(m1(), "no_revenue", "p99")


# --- dates ----------------------------------------------------------------------


def test_month_date():
    assert ce.month_date(datetime.date(2026, 12, 5), 1) == datetime.date(2027, 1, 5)
    assert ce.month_date(datetime.date(2026, 12, 5), 14) == datetime.date(2028, 2, 5)
    assert ce.month_date(datetime.date(2027, 1, 31), 1) == datetime.date(2027, 2, 28)
    assert ce.month_date(datetime.date(2027, 1, 31), 13) == datetime.date(2028, 2, 29)


# --- shipped example and CLI ------------------------------------------------------


def test_example_model_evaluates_for_every_scenario():
    model = load_cost_model(ROOT / "examples" / "quickstart" / "costs" / "A.yaml")
    with_sponsor = ce.evaluate(model, "npv_if_U1")
    without = ce.evaluate(model, "npv_if_not_U1")
    stopped = ce.evaluate(model, "stop_at_gate")
    assert with_sponsor["totals"]["missing_wbs"] == []
    assert with_sponsor["npv"]["p50"] > without["npv"]["p50"]
    assert stopped["totals"]["cost_p50"] < without["totals"]["cost_p50"]
    assert with_sponsor["npv"]["p80"] < with_sponsor["npv"]["p50"]
    json.dumps(with_sponsor)                  # result is JSON-serialisable


def test_cli(capsys):
    path = str(ROOT / "examples" / "quickstart" / "costs" / "A.yaml")
    assert ce.main([path, "--scenario", "npv_if_U1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["scenario"] == "npv_if_U1"
    assert ce.main([path]) == 0
    assert "Tornado" in capsys.readouterr().out
    assert ce.main(["does-not-exist.yaml"]) == 1


def test_engine_makes_no_network_imports():
    source = open(ce.__file__, encoding="utf-8").read()
    for banned in ("urllib", "requests", "http.client", "socket", "httpx"):
        assert banned not in source
