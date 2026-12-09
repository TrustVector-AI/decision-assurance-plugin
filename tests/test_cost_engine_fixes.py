"""Cost engine: fixes from the cost review. Each test name says what was wrong.

Expected values are worked out by hand in the comments, on M1 from test_cost_engine
(discount rate 0 unless a test says otherwise):

    L1 one-time, month 1: 220 (sd 46.6667)
    L2 staff from month 3, ramp 2: 5.5 in month 3, 11 a month in months 4..12 -> 104.5
       (sd 1.6667 x 9.5 = 15.8333)
    L3 assessment, 50 in month 6
    Cost P50 374.5; sigma 49.2795; Cost P80 415.9747; P80 / P50 = 1.1107469
    R1 from authorization month 7: 25 a month in months 7..12 -> 150
"""

import json
import re

import pytest
import yaml

from schemas import CostModel
from scripts import cost_engine as ce
from test_cost_engine import CLASS_TABLE, base_model, evaluate, m1


def with_lines(data: dict, **changes_by_id) -> dict:
    for line in data["lines"]:
        line.update(changes_by_id.get(line["id"], {}))
    return data


# --- 5 payback -------------------------------------------------------------------


def test_payback_on_round_numbers_was_missed_by_a_float_residue():
    # 100,000 out in month 1, then 100,000 / 12 back in each of months 2..13.
    # The cumulative is exactly 0 after month 13. A naive running sum ends a hair below
    # zero, so the old code said "no payback".
    stream = [-100000.0] + [100000 / 12] * 12
    assert ce.payback_month(stream) == 13
    assert ce.payback_status(stream) == (13, "pays back and stays positive")
    # 1 out, then ten payments of 0.1: back to zero in month 11.
    assert ce.payback_month([-1.0] + [0.1] * 10) == 11


def test_payback_within_one_cent_counts_as_paid_back():
    # -100.00 then +99.995: the cumulative is -0.005, inside the one-cent tolerance.
    assert ce.payback_status([-100.0, 99.995]) == (2, "pays back and stays positive")
    # -100.00 then +99.98: the cumulative is -0.02, outside it.
    assert ce.payback_status([-100.0, 99.98]) == (None, "does not pay back within the horizon")


def test_program_that_ends_cash_negative_reported_a_payback_month():
    # cumulative: -100, +50, -50. It crosses zero in month 2 but ends the horizon at -50.
    assert ce.payback_status([-100, 150, -100]) == (None, "does not pay back within the horizon")
    assert ce.payback_month([-100, 150, -100]) is None


def test_payback_is_the_month_after_which_the_cumulative_stays_non_negative():
    # cumulative: -100, +50, -50, +10. The last negative month is 3, so payback is 4,
    # not the first crossing in month 2.
    assert ce.payback_status([-100, 150, -100, 60]) == (4, "pays back and stays positive")


def test_program_that_is_never_cash_negative_reported_a_payback_month():
    # cumulative: 10, 5, 25: never below zero. The old code returned month 2.
    assert ce.payback_status([10, -5, 20]) == (None, "never cash-negative")
    assert ce.payback_status([0, 0, 10]) == (None, "never cash-negative")
    assert ce.payback_status([0.0] * 12) == (None, "never cash-negative")


def test_payback_note_in_the_result_for_all_three_cases():
    # M1 as it stands: cost 374.5 against revenue 150 -> still negative at month 12.
    result = evaluate(m1())
    assert result["payback_month"] == {"p50": None, "p80": None}
    assert result["payback_note"] == {
        "p50": "does not pay back within the horizon",
        "p80": "does not pay back within the horizon",
    }
    # Costs set to zero: net cash is the revenue, never negative.
    free = {"low": 0, "likely": 0, "high": 0}
    result = evaluate(CostModel.model_validate(
        with_lines(base_model(), L1=free, L2=free, L3=free)))
    assert result["payback_month"] == {"p50": None, "p80": None}
    assert result["payback_note"] == {"p50": "never cash-negative", "p80": "never cash-negative"}
    # R1 at 12,000 a year, ramp 1: 12000 / 12 * 0.5 = 500 a month from month 7.
    # Cumulative cost to month 7 at P50: 220 + 5.5 + 4 x 11 + 50 = 319.5 -> +180.5.
    # At P80: 319.5 x 1.1107469 = 354.88 -> +145.12. Month 6 is negative in both.
    data = base_model()
    data["revenue"][0].update(acv=12000, ramp=1)
    result = evaluate(CostModel.model_validate(data))
    assert result["payback_month"] == {"p50": 7, "p80": 7}
    assert result["payback_note"] == {
        "p50": "pays back and stays positive",
        "p80": "pays back and stays positive",
    }
    row = ce.compare(CostModel.model_validate(data), class_table=CLASS_TABLE)[0]
    assert (row["payback_month_p50"], row["payback_note_p50"]) == (7, "pays back and stays positive")


def test_payback_note_is_shown_in_the_text_output():
    text = ce.render(evaluate(m1()))
    assert "Payback month P50 none (does not pay back within the horizon)" in text


# --- 4 revenue lines counted -------------------------------------------------------


def test_scenario_revenue_default_was_invisible_in_the_output():
    data = base_model()
    data["scenarios"].append({"id": "plain"})                    # no `revenue` key
    data["scenarios"].append({"id": "picked", "revenue": ["R1"]})
    model = CostModel.model_validate(data)
    assert evaluate(model, "plain")["revenue_counted"] == {
        "setting": "all", "stated_in_scenario": False, "lines": ["R1"],
    }
    assert evaluate(model, "with_revenue")["revenue_counted"] == {
        "setting": "all", "stated_in_scenario": True, "lines": ["R1"],
    }
    assert evaluate(model, "no_revenue")["revenue_counted"] == {
        "setting": "none", "stated_in_scenario": True, "lines": [],
    }
    assert evaluate(model, "picked")["revenue_counted"] == {
        "setting": "listed", "stated_in_scenario": True, "lines": ["R1"],
    }
    assert "not stated in the scenario so the default applies" in ce.render(evaluate(model, "plain"))
    rows = {row["scenario"]: row for row in ce.compare(model, class_table=CLASS_TABLE)}
    assert rows["no_revenue"]["revenue_lines_counted"] == []
    assert rows["plain"]["revenue_lines_counted"] == ["R1"]


def test_authorization_month_held_at_one_is_visible_next_to_the_unclamped_month():
    # authorization_month 2 slipped by -5 months: the inputs say month -3, the engine
    # uses month 1. Both are in the output.
    result = evaluate(m1(authorization_month=2), authorization_shift=-5)
    assert result["authorization_month"] == 1
    assert result["authorization_month_unclamped"] == -3
    assert evaluate(m1())["authorization_month_unclamped"] == 7


# --- 1 contingency convention -------------------------------------------------------


def test_contingency_convention_was_not_stated_in_the_output():
    data = base_model()
    data["lines"].append(
        {"id": "L6", "wbs": "contingency", "low": 100, "likely": 100, "high": 100,
         "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "X"})
    model = CostModel.model_validate(data)
    result = evaluate(model, "stop4")
    sentence = ("A one-time contingency line is charged in full in its start month, "
                "including in a scenario that stops before the horizon.")
    assert result["contingency_convention"] == sentence
    assert result["method"]["contingency"] == sentence
    assert result["stop_month"] == 4
    # stop4 is charged L1 220 + L2 (5.5 + 11) 16.5 + contingency 100 = 336.5;
    # the reserve is 100 / 336.5 = 29.72% of that scenario's cost.
    assert result["totals"]["cost_p50"] == pytest.approx(336.5)
    assert result["risk"]["contingency_p50"] == pytest.approx(100.0)
    assert result["risk"]["contingency_share_of_cost"] == pytest.approx(100 / 336.5)
    assert "Stops after month 4; contingency charged 100 (29.7% of this scenario's cost)" in ce.render(result)


# --- 2 P80 disclosure ---------------------------------------------------------------


def test_p80_method_was_not_disclosed():
    method = evaluate(m1())["method"]
    assert "sum of the PERT means" in method["p50"]
    assert "0.8416 standard deviations" in method["p80"]
    assert "every line is assumed to vary independently" in method["p80"]
    assert "bounds of each line's range" in method["bounds"]
    assert "narrower than it would be if they moved together" in method["shared_basis"]
    # M1's three lines cite three different bases, so there is no group to list.
    assert method["shared_basis_groups"] == []
    text = ce.render(evaluate(m1()))
    assert "Method:" in text and method["p80"] in text and method["shared_basis"] in text


def test_lines_sharing_an_anchor_are_listed_with_a_separate_what_if_p80():
    # L2 now cites the same anchor as L1.
    #   reported (independent): sigma = sqrt(46.6667^2 + 15.8333^2) = 49.2795
    #                           P80 = 374.5 + 0.8416212 x 49.2795 = 415.9747   (unchanged)
    #   what-if (L1 and L2 move together): sigma = 46.6667 + 15.8333 = 62.5
    #                           P80 = 374.5 + 0.8416212 x 62.5 = 427.1013
    data = with_lines(base_model(), L2={"anchor": "gsa-calc"})
    result = evaluate(CostModel.model_validate(data))
    assert result["totals"]["cost_p80"] == pytest.approx(415.9747, abs=1e-3)
    groups = result["method"]["shared_basis_groups"]
    assert [(g["basis"], g["lines"]) for g in groups] == [("anchor:gsa-calc", ["L1", "L2"])]
    assert groups[0]["sigma_if_independent"] == pytest.approx(49.2795, abs=1e-3)
    assert groups[0]["sigma_if_together"] == pytest.approx(62.5)
    what_if = result["what_if_shared_basis_moves_together"]
    assert what_if["what_if"] is True
    assert what_if["note"].startswith("What-if, for information only; it is not the reported P80.")
    assert what_if["sigma"] == pytest.approx(62.5)
    assert what_if["cost_p80"] == pytest.approx(427.1013, abs=1e-3)
    # NPV at that P80, rate 0: 150 - 427.1013 = -277.1013
    assert what_if["npv_p80"] == pytest.approx(-277.1013, abs=1e-3)
    text = ce.render(result)
    assert "Lines sharing anchor:gsa-calc: L1, L2" in text
    assert "What-if only, not the reported P80" in text
    # With no shared basis the what-if equals the reported P80.
    plain = evaluate(m1())
    assert plain["what_if_shared_basis_moves_together"]["cost_p80"] == pytest.approx(
        plain["totals"]["cost_p80"])


def test_monte_carlo_p80_was_not_labelled_as_a_different_distribution():
    result = evaluate(m1(), monte_carlo=True, runs=200)
    mc = result["monte_carlo"]
    assert mc["distribution"] == "triangular"
    assert mc["label"] == "Monte Carlo, triangular sampling"
    assert mc["comparable_with_analytic_p50_p80"] is False
    assert "not comparable with the analytic P50 and P80" in mc["note"]
    text = ce.render(result)
    assert "Monte Carlo, triangular sampling (200 runs" in text
    assert "not comparable with the analytic P50 and P80" in text


# --- 6 sensitivity to assumptions ----------------------------------------------------


def sensitivity_model() -> CostModel:
    """M1 with R1 citing an assumption PS whose range is a probability, [0.2, 0.8]."""
    data = base_model()
    data["assumptions"].append(
        {"id": "PS", "text": "EXAMPLE stage probability", "owner": "EXAMPLE Sales",
         "basis": "EXAMPLE", "range": [0.2, 0.8], "who_can_confirm": "EXAMPLE"})
    data["revenue"][0]["assumption"] = "PS"
    return CostModel.model_validate(data)


def test_tornado_left_out_authorization_month_discount_rate_and_p_stage():
    """At rate 0, NPV = revenue - 374.5.

    p_stage R1 over [0.2, 0.8]: revenue = 6 months x 1200 / 12 x p x 0.5 = 300 p
        p 0.2 -> 60 -> NPV -314.5;  p 0.8 -> 240 -> NPV -134.5;  swing 180
    authorization month over [6, 12] (assumption AUTH):
        month 6 -> revenue months 6..12 = 7 x 25 = 175 -> NPV -199.5
        month 12 -> revenue month 12 only = 25 -> NPV -349.5;  swing 150
    discount rate over [0, 0.25] (assumption DR), with q = 1.25^(-1/12) = 0.981576:
        rate 0 -> NPV 150 - 374.5 = -224.5
        rate 0.25 -> PV cost = 220 q + 5.5 q^3 + 11 (q^4 + ... + q^12) + 50 q^6
                             = 215.9467 + 5.2016 + 11 x 7.764909 + 44.7214 = 351.2837
                     PV revenue = 25 (q^7 + ... + q^12) = 25 x 5.030949 = 125.7737
                     NPV = -225.5100;  swing 1.0100
    """
    result = evaluate(sensitivity_model())
    rows = result["assumption_sensitivity"]
    assert [row["input"] for row in rows] == ["p_stage:R1", "authorization_month", "discount_rate"]
    p_stage, auth, rate = rows
    assert (p_stage["assumption"], p_stage["owner"]) == ("PS", "EXAMPLE Sales")
    assert (p_stage["current"], p_stage["low"], p_stage["high"]) == (0.5, 0.2, 0.8)
    assert p_stage["npv_at_low"] == pytest.approx(-314.5)
    assert p_stage["npv_at_high"] == pytest.approx(-134.5)
    assert p_stage["swing"] == pytest.approx(180.0)
    assert (auth["assumption"], auth["current"], auth["low"], auth["high"]) == ("AUTH", 7, 6, 12)
    assert auth["npv_at_low"] == pytest.approx(-199.5)
    assert auth["npv_at_high"] == pytest.approx(-349.5)
    assert auth["swing"] == pytest.approx(150.0)
    assert (rate["assumption"], rate["low"], rate["high"]) == ("DR", 0.0, 0.25)
    assert rate["npv_at_low"] == pytest.approx(-224.5)
    assert rate["npv_at_high"] == pytest.approx(-225.5100, abs=2e-3)
    assert rate["swing"] == pytest.approx(1.0100, abs=2e-3)
    assert result["assumption_sensitivity_not_computed"] == []
    assert "p_stage:R1" in ce.render(result)


def test_assumption_without_a_numeric_range_is_reported_as_not_swept():
    # In M1 as it stands R1 cites X, whose range is ["low", "high"].
    result = evaluate(m1())
    assert [row["input"] for row in result["assumption_sensitivity"]] == [
        "authorization_month", "discount_rate"]
    assert result["assumption_sensitivity_not_computed"] == [
        "p_stage:R1: assumption X has no numeric range"]


def test_tornado_rows_are_unchanged_and_contingency_is_marked():
    data = base_model()
    data["lines"].append(
        {"id": "L6", "wbs": "contingency", "low": 50, "likely": 100, "high": 150,
         "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "X"})
    tornado = evaluate(CostModel.model_validate(data))["tornado"]
    # Swing = (high - low) x units at rate 0: L1 140 x 2 = 280; L6 100; L2 10 x 9.5 = 95; L3 0.
    assert [(row["id"], round(row["swing"], 6)) for row in tornado] == [
        ("L1", 280.0), ("L6", 100.0), ("L2", 95.0), ("L3", 0.0)]
    assert {row["id"]: row["is_contingency"] for row in tornado} == {
        "L1": False, "L6": True, "L2": False, "L3": False}
    assert "[contingency reserve, not a driver]" in ce.render(evaluate(CostModel.model_validate(data)))


# --- 8 script paths the skill needs ---------------------------------------------------


def test_one_time_and_recurring_split_at_p80_was_missing():
    # One-time 220, recurring 154.5; each times P80 / P50 = 415.9747 / 374.5 = 1.1107469.
    totals = evaluate(m1())["totals"]
    assert totals["one_time_p80"] == pytest.approx(244.3643, abs=1e-3)
    assert totals["recurring_p80"] == pytest.approx(171.6104, abs=1e-3)
    assert totals["one_time_p80"] + totals["recurring_p80"] == pytest.approx(totals["cost_p80"])
    row = ce.compare(m1(), class_table=CLASS_TABLE)[0]
    assert row["one_time_p80"] == pytest.approx(244.3643, abs=1e-3)
    assert ("Share of the total P80 (an allocation, not a percentile of each): one-time 244, "
            "recurring 172") in ce.render(evaluate(m1()))


def test_cost_by_year_table_was_missing():
    """M1 over two years (horizon 24 months).

    Year 1: L1 220 + L2 104.5 + L3 50 (month 6) = 374.5; revenue months 7..12 = 150
    Year 2: L2 12 x 11 = 132 + L3 50 (month 18) = 182
            revenue months 13..18 at 25 = 150, months 19..24 at 1200 / 12 x 0.5 x 1.0 = 50 -> 300; 450
    Totals: P50 556.5; sigma = sqrt(46.6667^2 + (1.6667 x 21.5)^2) = sqrt(2177.7778 + 1284.0278)
            = 58.8371; P80 = 556.5 + 0.8416212 x 58.8371 = 606.0186; P80 / P50 = 1.0889822
    Year 2 at P80 = 182 x 1.0889822 = 198.1948; year 1 = 374.5 x 1.0889822 = 407.8238
    """
    result = evaluate(m1(horizon_years=2))
    year1, year2 = result["by_year"]
    assert (year1["year"], year1["first_month"], year1["last_month"]) == (1, 1, 12)
    assert (year2["year"], year2["first_month"], year2["last_month"]) == (2, 13, 24)
    assert year1["cost_p50"] == pytest.approx(374.5)
    assert year2["cost_p50"] == pytest.approx(182.0)
    assert (year1["one_time_p50"], year1["recurring_p50"]) == pytest.approx((220.0, 154.5))
    assert (year2["one_time_p50"], year2["recurring_p50"]) == pytest.approx((0.0, 182.0))
    assert year1["cost_p80"] == pytest.approx(407.8238, abs=1e-3)
    assert year2["cost_p80"] == pytest.approx(198.1948, abs=1e-3)
    assert year2["recurring_p80"] == pytest.approx(198.1948, abs=1e-3)
    assert (year1["revenue"], year2["revenue"]) == pytest.approx((150.0, 450.0))
    assert (year1["net_p50"], year2["net_p50"]) == pytest.approx((-224.5, 268.0))
    assert year1["by_wbs"] == {
        "readiness": {"one_time_p50": pytest.approx(220.0), "recurring_p50": 0.0,
                      "cost_p50": pytest.approx(220.0)},
        "staff": {"one_time_p50": 0.0, "recurring_p50": pytest.approx(104.5),
                  "cost_p50": pytest.approx(104.5)},
        "assessment": {"one_time_p50": 0.0, "recurring_p50": pytest.approx(50.0),
                       "cost_p50": pytest.approx(50.0)},
    }
    assert set(year2["by_wbs"]) == {"staff", "assessment"}
    assert year2["by_wbs"]["staff"]["cost_p50"] == pytest.approx(132.0)
    # The years add up to the totals.
    assert sum(year["cost_p50"] for year in result["by_year"]) == pytest.approx(556.5)
    assert sum(year["cost_p80"] for year in result["by_year"]) == pytest.approx(
        result["totals"]["cost_p80"])


def test_by_year_flag_prints_the_table(tmp_path, capsys):
    # Same two-year M1 as above; amounts are printed to the whole unit.
    path = tmp_path / "m1.yaml"
    path.write_text(yaml.safe_dump(base_model(horizon_years=2)), encoding="utf-8")
    assert ce.main([str(path), "--scenario", "with_revenue", "--by-year"]) == 0
    text = capsys.readouterr().out
    assert "| 1 | 1-12 | 220 | 154 | 374 | 408 | 150 | -224 |" in text
    assert "| 2 | 13-24 | 0 | 182 | 182 | 198 | 450 | 268 |" in text
    assert "| Total | 1-24 | 220 | 336 | 556 | 606 | 600 | 44 |" in text
    assert ce.main([str(path), "--scenario", "with_revenue", "--by-year", "--json"]) == 0
    table = json.loads(capsys.readouterr().out)
    assert table["scenario"] == "with_revenue"
    assert [year["cost_p50"] for year in table["by_year"]] == pytest.approx([374.5, 182.0])


def test_cost_of_slip_for_3_6_and_12_months_was_not_in_the_result():
    """Rate 0. Authorization month 7 -> revenue 150, NPV -224.5.

    slip 3 -> month 10: revenue months 10..12 = 75; NPV -299.5; loss 75; 25 a month
    slip 6 -> month 13, past the horizon: revenue 0; NPV -374.5; loss 150; 25 a month
    slip 12 -> month 19: revenue 0; loss 150; 12.5 a month
    """
    result = evaluate(m1())
    rows = result["delay_sensitivity"]
    assert [row["slip_months"] for row in rows] == [3, 6, 12]
    assert [row["authorization_month"] for row in rows] == [10, 13, 19]
    assert [row["npv_loss_p50"] for row in rows] == pytest.approx([75.0, 150.0, 150.0])
    assert [row["cost_of_delay_per_month"] for row in rows] == pytest.approx([25.0, 25.0, 12.5])
    assert rows == ce.delay_sensitivity(m1(), "with_revenue", class_table=CLASS_TABLE)
    assert ce.compare(m1(), class_table=CLASS_TABLE)[0]["cost_of_delay_per_month_by_slip"] == {
        "3": pytest.approx(25.0), "6": pytest.approx(25.0), "12": pytest.approx(12.5)}
    # Slip costs revenue, not cost, so the P80 loss equals the P50 loss here.
    assert [row["cost_of_delay_per_month_p80"] for row in rows] == pytest.approx([25.0, 25.0, 12.5])
    assert ("3-month slip 25 at P50, 25 at P80; 6-month slip 25 at P50, 25 at P80; "
            "12-month slip 12 at P50, 12 at P80") in ce.render(result)
    # A slipped evaluation does not carry a slip table of its own.
    assert evaluate(m1(), authorization_shift=3)["delay_sensitivity"] == []


def test_stage_gate_option_value_had_no_command_line_path(tmp_path, capsys):
    """Rate 0, p(favourable) = 0.5.

    NPV with_revenue = 150 - 374.5 = -224.5; no_revenue = -374.5
    stop4 cost = 220 + 5.5 + 11 = 236.5 -> NPV -236.5
    commit now   = 0.5 x -224.5 + 0.5 x -374.5 = -299.5
    fund to gate = 0.5 x -224.5 + 0.5 x max(-374.5, -236.5) = -230.5
    option value = -230.5 - -299.5 = 69.0
    At P80: with_revenue 150 - 415.9747 = -265.9747; no_revenue -415.9747;
        stop4 sigma = sqrt(46.6667^2 + (1.6667 x 1.5)^2) = 46.7336,
        P80 = 236.5 + 0.8416212 x 46.7336 = 275.8320 -> NPV -275.8320
        commit now = -340.9747; fund to gate = 0.5 x -265.9747 + 0.5 x -275.8320 = -270.9034
        option value = 70.0713
    """
    path = tmp_path / "m1.yaml"
    path.write_text(yaml.safe_dump(base_model()), encoding="utf-8")
    args = [str(path), "--option-value", "with_revenue", "no_revenue", "stop4",
            "--p-favorable", "0.5"]
    assert ce.main(args + ["--json"]) == 0
    value = json.loads(capsys.readouterr().out)
    assert (value["favorable"], value["unfavorable"], value["stop_at_gate"]) == (
        "with_revenue", "no_revenue", "stop4")
    assert value["p_favorable"] == 0.5
    assert value["p50"]["commit_now"] == pytest.approx(-299.5)
    assert value["p50"]["fund_to_gate"] == pytest.approx(-230.5)
    assert value["p50"]["option_value"] == pytest.approx(69.0)
    assert value["p80"]["option_value"] == pytest.approx(70.0713, abs=1e-3)
    assert ce.main(args) == 0
    text = capsys.readouterr().out
    assert re.search(r"At P50 cost: commit now -300, fund to gate -230, option value 69\b", text)
    # An unknown scenario is an error, and the tool never supplies the probability.
    assert ce.main([str(path), "--option-value", "with_revenue", "nope", "stop4",
                    "--p-favorable", "0.5"]) == 1
    assert "scenario 'nope' is not defined" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        ce.main([str(path), "--option-value", "with_revenue", "no_revenue", "stop4"])


# --- nothing that was right has moved ---------------------------------------------------


def test_figures_that_were_right_are_unchanged():
    result = evaluate(m1())
    assert result["totals"]["cost_p50"] == pytest.approx(374.5)
    assert result["totals"]["cost_p80"] == pytest.approx(415.9747, abs=1e-3)
    assert result["npv"]["p50"] == pytest.approx(-224.5)
    assert result["npv"]["p80"] == pytest.approx(150 - 415.9747, abs=1e-3)
