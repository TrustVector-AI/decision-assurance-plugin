"""Red flags: defects fixed in the existing checks, and the integrity checks.

Each test name says what was wrong. The fixture is clean_model() from test_red_flags
(authorization month 7, horizon 12 months). Its lines at PERT means:

    L1 readiness 220 in month 1          L4 conmon 10 a month from month 7 -> 60
    L2 staff 5.5 + 9 x 11 = 104.5        L5 hosting 5 a month -> 60
    L3 assessment 50 in month 6          L6 contingency 100 in month 1
    total 594.5
"""

import json
from pathlib import Path

import pytest

from schemas import CostModel, SourceRegistry
from scripts import cost_engine as ce
from scripts import red_flags as rf
from test_build_vs_buy import m2_data
from test_cost_engine import CLASS_TABLE
from test_red_flags import (
    assessment_anchored,
    clean_model,
    flags,
    model,
    record,
    registry,
    run,
    tagged_assumption,
)

ROOT = Path(__file__).resolve().parent.parent


def line(data: dict, line_id: str, **changes) -> dict:
    for item in data["lines"]:
        if item["id"] == line_id:
            item.update(changes)
    return data


def numeric_assumption(assumption_id: str, low: float, high: float, value=None) -> dict:
    data = tagged_assumption(assumption_id, [])
    data["range"] = [low, high]
    if value is not None:
        data["value"] = value
    return data


def integrity(data: dict, **kwargs) -> list[dict]:
    kwargs.setdefault("record", record())
    kwargs.setdefault("registry", registry())
    return rf.integrity_checks(model(data), **kwargs)


def one(findings: list[dict], flag: str) -> dict:
    found = [f for f in findings if f["flag"] == flag]
    assert len(found) == 1, flags(findings)
    return found[0]


def sound_model() -> dict:
    """clean_model with the two things the integrity checks object to put right:
    the staff line states its fte, no scenario stops with a full reserve, and the
    price basis (price year, real or nominal rate) is stated."""
    data = line(clean_model(), "L2", fte=1)
    data["scenarios"] = [s for s in data["scenarios"] if s["id"] != "stop4"]
    data["price_year"] = 2026
    data["rate_basis"] = "real"
    return data


# =============================================================================
# Defects fixed in the existing checks (run_all)
# =============================================================================


def test_staff_ramp_of_one_month_was_accepted_as_a_ramp():
    # ramp_months 1: month 1 is charged at min(1, 1 / 1) = 100%, so it is no ramp.
    data = line(clean_model(), "L2", start_month=1, ramp_months=1)
    staff = next(item for item in model(data).lines if item.id == "L2")
    assert ce.line_factors(staff, 12, None, 7)[0] == 1.0
    assert flags(rf.staff_at_full_from_month_one(model(data))) == ["staff_at_full_from_month_one"]
    assert "staff_at_full_from_month_one" in run(data)
    # ramp_months 2: month 1 at 50%. Still passes.
    assert rf.staff_at_full_from_month_one(model(line(clean_model(), "L2", start_month=1,
                                                      ramp_months=2))) == []


def test_staff_line_starting_with_authorization_was_flagged_as_month_one():
    # after_authorization with start_month 1 starts in the authorization month, 7 + 1 - 1 = 7.
    data = line(clean_model(), "L2", start_month=1, ramp_months=0, after_authorization=True)
    staff = next(item for item in model(data).lines if item.id == "L2")
    assert ce.line_start_month(staff, 7) == 7
    assert rf.staff_at_full_from_month_one(model(data)) == []


def test_assessment_every_36_months_was_counted_as_annual():
    data = line(clean_model(), "L3", period_months=36)
    findings = rf.run_all(model(data), record(), registry(), CLASS_TABLE)
    assert flags(findings) == ["missing_recurring_costs"]
    assert "annual assessment" in findings[0]["evidence"]
    assert "line L3 recurs every 36 months, not every 12" in findings[0]["evidence"]
    assert run(line(clean_model(), "L3", period_months=12)) == []


def test_zero_cost_recurring_line_satisfied_the_recurring_check():
    data = line(clean_model(), "L4", low=0, likely=0, high=0)
    finding = one(rf.missing_recurring_lines(model(data)), "missing_recurring_costs")
    assert "continuous monitoring (wbs: conmon)" in finding["evidence"]
    assert "line L4 is zero-cost or never charged inside the horizon" in finding["evidence"]
    assert "hosting" not in finding["evidence"]


def test_recurring_line_never_charged_in_the_horizon_satisfied_the_recurring_check():
    # Hosting from 7 months into authorization (month 7 + 7 - 1 = 13) of a 12-month
    # horizon is never charged.
    data = line(clean_model(), "L5", start_month=7, after_authorization=True)
    finding = one(rf.missing_recurring_lines(model(data)), "missing_recurring_costs")
    assert "federal hosting delta (wbs: hosting_delta)" in finding["evidence"]
    assert "line L5 is zero-cost or never charged inside the horizon" in finding["evidence"]


@pytest.mark.parametrize("field, value", [("owner", "TBD"), ("who_can_confirm", "n/a"),
                                          ("basis", "unknown")])
def test_deadline_check_was_suppressed_by_an_assumption_nobody_owns(field, value):
    # Authorization on 2027-07-05 is after the 2027-06-11 deadline.
    data = clean_model()
    rework = tagged_assumption("REWORK", ["deadline_rework_risk"])
    rework[field] = value
    data["assumptions"].append(rework)
    findings = rf.timeline_crosses_deadline(model(data), registry("2027-06-11"), record())
    assert flags(findings) == ["timeline_crosses_deadline"]
    assert "REWORK" in findings[0]["evidence"] and "placeholder" in findings[0]["evidence"]


def test_revenue_check_quoted_the_wrong_month_and_ignored_depends_on_authorization():
    data = clean_model()
    data["revenue"][0]["earliest_month"] = 3
    r1 = model(data).revenue[0]
    assert ce.revenue_start_month(r1, 7) == 7           # held back to authorization
    finding = one(rf.revenue_before_authorization(model(data), record()),
                  "revenue_before_authorization")
    assert finding["evidence"] == (
        "Authorization is modelled for month 7, but R1 starts month 3. Counted from month 7, "
        "not earlier: R1 (depends on authorization)."
    )
    data["revenue"][0]["depends_on_authorization"] = False
    r1 = model(data).revenue[0]
    assert ce.revenue_start_month(r1, 7) == 3           # really counted before authorization
    finding = one(rf.revenue_before_authorization(model(data), record()),
                  "revenue_before_authorization")
    assert finding["evidence"] == (
        "Authorization is modelled for month 7, but R1 starts month 3. Counted before "
        "authorization: R1 from month 3 (marked as not depending on authorization)."
    )


def t5_registry() -> SourceRegistry:
    return SourceRegistry.model_validate({
        "generated": "2026-12-05",
        "entries": [{"id": "t5-survey", "title": "EXAMPLE industry survey", "tier": "T5",
                     "url": "https://example.com/survey", "topics": ["example"],
                     "last_verified": "2026-12-05"}],
    })


def test_assessment_anchored_to_t5_fires_with_a_registry_that_has_a_t5_entry():
    """Not a fix: the check was right. The shipped registry has no T5 entry, so the
    check cannot fire on it today; this pins that it fires once a T5 entry exists."""
    data = assessment_anchored(clean_model(), "t5-survey")
    findings = rf.run_all(model(data), record(), t5_registry(), CLASS_TABLE)
    assert flags(findings) == ["assessment_anchored_to_t5"]
    assert "t5-survey" in findings[0]["evidence"]


def test_t5_anchor_is_not_reported_a_second_time_by_the_integrity_checks():
    data = assessment_anchored(sound_model(), "t5-survey")
    assert "assessment_anchored_without_written_quotes" not in flags(
        integrity(data, registry=t5_registry()))


# =============================================================================
# Integrity checks
# =============================================================================


def test_sound_model_raises_no_integrity_finding():
    assert integrity(sound_model()) == []
    assert rf.run_with_integrity(model(sound_model()), record(), registry(), CLASS_TABLE) == []


def test_integrity_findings_have_flag_evidence_and_fix():
    findings = integrity(clean_model(), registry=None)
    assert flags(findings) == ["staff_line_without_fte",
                               "contingency_charged_in_full_at_stop_gate", "price_basis_unstated",
                               "registry_not_loaded"]
    for item in findings:
        assert set(item) == {"flag", "evidence", "fix"}
        assert all(isinstance(v, str) and v for v in item.values())
    assert rf.INTEGRITY_CHECK_COUNT == 15


def test_run_all_is_unchanged_and_run_with_integrity_adds_to_it():
    m = model(clean_model())
    assert rf.run_all(m, record(), registry(), CLASS_TABLE) == []
    both = rf.run_with_integrity(m, record(), registry(), CLASS_TABLE)
    assert both == rf.run_all(m, record(), registry(), CLASS_TABLE) + rf.integrity_checks(
        m, record(), registry())


# --- 4 inputs replaced or dropped silently ---------------------------------------


def test_line_ending_before_its_start_after_authorization_was_dropped_silently():
    # L7 starts with authorization (month 7 + 1 - 1 = 7) but end_month is 5: never charged.
    data = sound_model()
    data["lines"].append(
        {"id": "L7", "wbs": "conmon", "low": 10, "likely": 10, "high": 10,
         "unit": "USD per month", "timing": "recurring", "start_month": 1, "end_month": 5,
         "after_authorization": True, "assumption": "X"})
    engine = ce.evaluate(model(data), "with_revenue", class_table=CLASS_TABLE)
    assert next(row for row in engine["lines"] if row["id"] == "L7")["total_mean"] == 0
    finding = one(integrity(data), "line_never_charged")
    assert finding["evidence"] == (
        "Never charged, so missing from every total: line L7 (conmon): its end_month 5 is "
        "before its start in month 7 (authorization month 7 + start_month 1 - 1); 10 per "
        "period at the PERT mean is left out."
    )


def test_line_starting_after_the_horizon_was_dropped_silently():
    # The schema rejects a start_month past the horizon, but not a line that starts
    # 7 months into authorization: month 7 + 7 - 1 = 13 of a 12-month horizon.
    data = line(sound_model(), "L5", start_month=7, after_authorization=True)
    finding = one(integrity(data), "line_never_charged")
    assert ("line L5 (hosting_delta): it starts in month 13 (authorization month 7 + "
            "start_month 7 - 1), after the 12-month horizon; 5 per period at the PERT mean "
            "is left out") in finding["evidence"]


def managed_delta(delta: int, assumption: dict | None = None) -> dict:
    data = m2_data()
    option = data["choice_groups"][1]["options"][1]
    option["authorization_delta_months"] = delta
    if assumption:
        data["assumptions"].append(assumption)
        option["assumption"] = assumption["id"]
    return data


def test_authorization_month_pushed_below_one_was_clamped_silently():
    # M2: authorization_month 12, the managed option takes 15 months off -> month -3.
    data = managed_delta(-15, numeric_assumption("DELTA", -20, -10))
    m = CostModel.model_validate(data)
    assert ce.evaluate(m, "managed_vendor", class_table=CLASS_TABLE)["authorization_month"] == 1
    finding = one(rf.integrity_checks(m), "authorization_month_below_one")
    assert finding["evidence"] == (
        "[scenario managed_vendor] The inputs put authorization before month 1: "
        "authorization_month 12 moved by the chosen options (-15 months) gives month -3; "
        "the engine uses month 1."
    )


def test_authorization_month_beyond_the_horizon_was_accepted_silently():
    data = sound_model()
    data["authorization_month"] = 13
    data["assumptions"][1]["range"] = [6, 18]
    finding = one(integrity(data), "authorization_beyond_horizon")
    assert "authorization is modelled for month 13 and the horizon is 12 months" in finding["evidence"]
    assert "authorization_beyond_horizon" not in flags(integrity(sound_model()))


def test_revenue_starting_beyond_the_horizon_was_dropped_silently():
    data = sound_model()
    data["revenue"][1]["earliest_month"] = 20
    finding = one(integrity(data), "revenue_starts_beyond_horizon")
    assert finding["evidence"] == (
        "Revenue that starts after the horizon: R2 earliest_month 20 against a horizon of "
        "12 months, so nothing is earned from it."
    )


def test_one_time_line_running_past_the_horizon_was_cut_short_silently():
    # L1 (220) spread over 6 months from month 10: months 10..15. Months 13..15 are past
    # the 12-month horizon, so 3 / 6 x 220 = 110 is never charged.
    data = line(sound_model(), "L1", start_month=10, duration_months=6)
    engine = ce.evaluate(model(data), "with_revenue", class_table=CLASS_TABLE)
    assert engine["totals"]["cost_p50"] == pytest.approx(594.5 - 110)
    finding = one(integrity(data), "one_time_line_runs_past_horizon")
    assert finding["evidence"] == (
        "One-time cost spread past the end of the horizon: line L1 is spread over months 10 "
        "to 15 but the horizon ends at month 12: 110 of 220 (PERT mean) is never charged."
    )
    # Months 7..12 fit exactly: nothing is left out.
    assert integrity(line(sound_model(), "L1", start_month=7, duration_months=6)) == []


def test_staff_line_without_fte_counted_as_zero_people_without_a_flag():
    data = sound_model()
    for item in data["lines"]:
        item.pop("fte", None)
    engine = ce.evaluate(model(data), "with_revenue", class_table=CLASS_TABLE)
    assert engine["staffing"]["peak_fte"] == 0              # 104.5 of staff cost, no people
    finding = one(integrity(data), "staff_line_without_fte")
    assert finding["evidence"] == (
        "Staff line(s) with no fte: L2 (104.5 over the horizon at the PERT mean)."
    )


def test_staff_line_whose_fte_and_quantity_disagree_had_no_flag():
    data = line(sound_model(), "L2", fte=2)                 # quantity is 1
    before = ce.evaluate(model(sound_model()), "with_revenue", class_table=CLASS_TABLE)
    after = ce.evaluate(model(data), "with_revenue", class_table=CLASS_TABLE)
    assert after["totals"]["cost_p50"] == before["totals"]["cost_p50"]   # cost is not changed
    finding = one(integrity(data), "staff_fte_differs_from_quantity")
    assert finding["evidence"] == (
        "Staff line(s) whose fte and quantity disagree: L2 has fte 2 and quantity 1 "
        "(unit 'USD per month')."
    )
    assert integrity(line(sound_model(), "L2", fte=3, quantity=3)) == []


# --- 3 values against the assumptions they cite -----------------------------------


def test_authorization_month_that_differs_from_its_assumption_value_had_no_flag():
    data = sound_model()
    data["assumptions"][1]["value"] = 9                     # AUTH says 9, the model says 7
    finding = one(integrity(data), "authorization_month_differs_from_assumption")
    assert finding["evidence"] == (
        "authorization_month is 7, but assumption AUTH (owner EXAMPLE) gives 9; the engine "
        "uses 7."
    )
    data["assumptions"][1]["value"] = 7
    assert integrity(data) == []


def test_authorization_month_outside_its_assumption_range_had_no_flag():
    data = sound_model()
    data["authorization_month"] = 5                         # AUTH range is [6, 12]
    finding = one(integrity(data), "authorization_month_differs_from_assumption")
    assert finding["evidence"] == (
        "authorization_month is 5, outside the range [6, 12] of assumption AUTH (owner EXAMPLE)."
    )


def test_line_values_outside_the_range_of_the_cited_assumption_had_no_flag():
    data = sound_model()
    data["assumptions"].append(numeric_assumption("Q", 80, 120))
    line(data, "L3", assumption="Q")                        # 50 / 50 / 50 against [80, 120]
    finding = one(integrity(data), "value_outside_assumption_range")
    assert finding["evidence"] == (
        "Value(s) outside the range of the assumption they cite: line L3 low 50, likely 50, "
        "high 50 against [80, 120] of assumption Q."
    )
    # Only the value outside the range is named: 90 / 100 / 130 against [80, 120].
    line(data, "L3", low=90, likely=100, high=130)
    assert "line L3 high 130 against [80, 120]" in one(
        integrity(data), "value_outside_assumption_range")["evidence"]
    line(data, "L3", low=80, likely=100, high=120)          # the ends are inside
    assert integrity(data) == []


def test_risk_p_and_revenue_p_stage_outside_the_cited_range_had_no_flag():
    data = sound_model()
    data["assumptions"] += [numeric_assumption("PR", 0.1, 0.3), numeric_assumption("PS", 0.3, 0.6)]
    data["risks"] = [{"id": "K1", "text": "EXAMPLE", "p": 0.5, "impact_low": 10,
                      "impact_likely": 10, "impact_high": 10, "owner": "EXAMPLE",
                      "assumption": "PR"}]
    data["revenue"][1]["assumption"] = "PS"                 # R2 p_stage 0.25
    findings = [f for f in integrity(data) if f["flag"] == "value_outside_assumption_range"]
    evidence = " ".join(f["evidence"] for f in findings)
    assert "risk K1 p 0.5 against [0.1, 0.3] of assumption PR" in evidence
    assert "revenue R2 p_stage 0.25 against [0.3, 0.6] of assumption PS" in evidence
    # A range that is not a probability (an amount) is not compared with a probability.
    data["assumptions"][-2]["range"] = [5, 20]
    data["assumptions"][-1]["range"] = [500, 2000]
    assert "value_outside_assumption_range" not in flags(integrity(data))


def test_authorization_delta_outside_the_cited_range_had_no_flag():
    # M2 as it stands: the managed option takes 4 months off and cites AUTH, range [6, 12].
    finding = one(rf.integrity_checks(CostModel.model_validate(m2_data())),
                  "value_outside_assumption_range")
    assert finding["evidence"] == (
        "[scenario managed_vendor] Value(s) outside the range of the assumption they cite: "
        "choice platform=managed authorization_delta_months -4 against [6, 12] of "
        "assumption AUTH."
    )
    inside = CostModel.model_validate(managed_delta(-4, numeric_assumption("DELTA", -6, -2)))
    assert "value_outside_assumption_range" not in flags(rf.integrity_checks(inside))


# --- 1 contingency at a stop gate ---------------------------------------------------


def test_stopped_scenario_charged_the_whole_reserve_without_a_flag():
    # stop4 is charged: L1 220 + L2 (5.5 + 11) 16.5 + L5 4 x 5 = 20 + L6 100 = 356.5.
    # The reserve is 100 / 356.5 = 28.05% of that.
    data = line(clean_model(), "L2", fte=1)
    engine = ce.evaluate(model(data), "stop4", class_table=CLASS_TABLE)
    assert engine["totals"]["cost_p50"] == pytest.approx(356.5)     # arithmetic not changed
    finding = one(integrity(data), "contingency_charged_in_full_at_stop_gate")
    assert finding["evidence"] == (
        "[scenario stop4] A stopped scenario is charged the whole reserve: stops after "
        "month 4 of 12 but is charged one-time contingency line L6 in full: 100 at the PERT "
        "mean, 28.1% of this scenario's P50 cost of 356.5."
    )


def test_reserve_that_is_spread_or_starts_after_the_gate_is_not_flagged():
    # Spread over 12 months: stop4 is charged 4 / 12 of it, not the whole.
    stated = {"price_year": 2026, "rate_basis": "real"}
    spread = line(line(clean_model(), "L2", fte=1), "L6", duration_months=12)
    assert integrity({**spread, **stated}) == []
    # Starting in month 6, after the gate: stop4 is charged none of it.
    later = line(line(clean_model(), "L2", fte=1), "L6", start_month=6)
    assert integrity({**later, **stated}) == []


# --- 7 anchors, quotes and the registry -----------------------------------------------


def test_assessment_anchored_to_a_registry_id_escaped_the_two_quote_rule():
    data = assessment_anchored(sound_model(), "vendor-blog")       # no quotes on L3
    t3 = registry(vendor_tier="T3")
    assert rf.run_all(model(data), record(), t3, CLASS_TABLE) == []     # as before
    finding = one(integrity(data, registry=t3), "assessment_anchored_without_written_quotes")
    assert "L3 (anchor 'vendor-blog', 0 written quote(s))" in finding["evidence"]
    assert "assessment_anchored_without_written_quotes" in flags(
        rf.run_with_integrity(model(data), record(), t3, CLASS_TABLE))
    line(data, "L3", quotes=2)
    assert integrity(data, registry=t3) == []


def test_missing_registry_skipped_the_deadline_and_anchor_checks_silently():
    finding = one(integrity(sound_model(), registry=None), "registry_not_loaded")
    assert "were NOT run" in finding["evidence"]
    assert "timeline_crosses_deadline" in finding["evidence"]
    assert "assessment_anchored_to_t5" in finding["evidence"]
    assert "registry_not_loaded" in flags(
        rf.run_with_integrity(model(sound_model()), record(), None, CLASS_TABLE))
    assert "registry_not_loaded" not in flags(integrity(sound_model()))


def test_cli_reports_a_missing_registry_as_a_finding(capsys, tmp_path):
    cost = str(ROOT / "examples" / "quickstart" / "costs" / "A.yaml")
    decision = str(ROOT / "examples" / "quickstart" / "decision.yaml")
    missing = str(tmp_path / "none.yaml")
    assert rf.main([cost, "--decision", decision, "--registry", missing, "--json"]) == 0
    found = flags(json.loads(capsys.readouterr().out))
    assert "registry_not_loaded" in found
    assert "timeline_crosses_deadline" not in found            # not run, and it says so
    assert rf.main([cost, "--decision", decision, "--registry", missing]) == 0
    text = capsys.readouterr().out
    assert "[registry_not_loaded]" in text and "were NOT run" in text


# --- the shipped examples ---------------------------------------------------------------


def example(*parts: str):
    from schemas.loader import load_cost_model
    return load_cost_model(ROOT.joinpath("examples", *parts))


def shipped_registry():
    from schemas.registry import load_registry
    return load_registry(ROOT / "references" / "source-registry.yaml")


def test_integrity_findings_on_example_a():
    """A.yaml: L07 is a staff line with no fte; L06 is 80,000 / 100,000 / 150,000 against
    A-QUOTES [150,000, 300,000]; stop_at_gate is charged the whole 200,000 reserve, which
    is 200,000 / 797,333.33 = 25.1% of its cost."""
    findings = rf.integrity_checks(example("quickstart", "costs", "A.yaml"), None, shipped_registry())
    # A.yaml states no price year or rate basis; none is invented for it.
    assert flags(findings) == ["staff_line_without_fte", "value_outside_assumption_range",
                               "contingency_charged_in_full_at_stop_gate", "price_basis_unstated"]
    assert "L07" in findings[0]["evidence"]
    assert ("line L06 low 80,000, likely 100,000 against [150,000, 300,000] of assumption "
            "A-QUOTES") in findings[1]["evidence"]
    assert findings[2]["evidence"].startswith("[scenario stop_at_gate] ")
    assert "L11 in full: 200,000 at the PERT mean, 25.1%" in findings[2]["evidence"]
    assert "797,333.33" in findings[2]["evidence"]


def test_integrity_findings_on_the_build_versus_buy_example():
    """program.yaml: each no-sponsor scenario stops after month 6 with its reserve charged
    in full: 1,700,000 / 2,548,916.67 = 66.7%; 1,700,000 / 2,493,416.67 = 68.2%;
    2,000,000 / 2,868,833.33 = 69.7%."""
    findings = rf.integrity_checks(example("kestrel", "costs", "program.yaml"), None,
                                   shipped_registry())
    # program.yaml states no price year or rate basis; none is invented for it.
    assert flags(findings) == ["contingency_charged_in_full_at_stop_gate"] * 3 + [
        "price_basis_unstated"]
    assert "[scenario self_inhouse_no_sponsor]" in findings[0]["evidence"]
    assert "CONT-S in full: 1,700,000 at the PERT mean, 66.7%" in findings[0]["evidence"]
    assert "CONT-S in full: 1,700,000 at the PERT mean, 68.2%" in findings[1]["evidence"]
    assert "CONT-M in full: 2,000,000 at the PERT mean, 69.7%" in findings[2]["evidence"]
    assert rf.integrity_checks(example("kestrel", "costs", "defer.yaml"), None,
                               shipped_registry()) == []
    assert flags(rf.integrity_checks(example("quickstart", "costs", "B.yaml"), None,
                                     shipped_registry())) == ["price_basis_unstated"]


# --- deadlines an owned assumption clears are still listed --------------------------


def _program():
    from schemas.loader import load_cost_model
    from schemas.registry import load_registry
    root = Path(__file__).resolve().parents[1]
    return (load_cost_model(root / "examples/kestrel/costs/program.yaml"),
            load_registry())


def test_deadlines_cleared_by_an_owned_assumption_were_not_listed_anywhere():
    model, registry = _program()
    # The overspend flag is silent, because an owner has priced the rework risk ...
    assert rf.timeline_crosses_deadline(model, registry) == []
    # ... and the dates are listed all the same, with who cleared them.
    [found] = rf.deadlines_cleared_by_assumption(model, registry)
    assert found["flag"] == "deadline_cleared_by_assumption"
    inside = [d for d in registry.deadlines
              if model.as_of < d.date <= rf.month_date(model.as_of, model.authorization_month)]
    assert inside and f"falls after {len(inside)} published deadline(s)" in found["evidence"]
    for deadline in inside:
        assert deadline.date.isoformat() in found["evidence"]
    assert "P-REWORK (owner: " in found["evidence"]
    # The full list gives them per combination of choices, because a choice can move
    # the authorization month: self-hosting keeps month 16, the managed platform
    # reaches month 10 and so clears one deadline fewer.
    cleared = [item for item in rf.run_with_integrity(model, None, registry)
               if item["flag"] == "deadline_cleared_by_assumption"]
    assert len(cleared) == 2 and all(item["evidence"].startswith("[") for item in cleared)
    assert cleared[0]["evidence"].endswith(found["evidence"]) and "platform=selfhost" in cleared[0]["evidence"]
    assert "platform=managed] Modelled authorization" in cleared[1]["evidence"]
    assert "month 10) falls after" in cleared[1]["evidence"]
    assert len(inside) > int(cleared[1]["evidence"].split("falls after ")[1].split(" ")[0])
    assert all(item["flag"] != "deadline_cleared_by_assumption" for item in rf.run_all(model, None, registry))


def test_a_deadline_is_reported_by_exactly_one_of_the_two_checks():
    model, registry = _program()
    # Take the owner away: the assumption no longer clears the flag, so the overspend
    # check reports the deadlines and the cleared-by finding has nothing to say.
    data = model.model_dump()
    for assumption in data["assumptions"]:
        if assumption["id"] == "P-REWORK":
            assumption["owner"] = "TBD"
    unowned = type(model).model_validate(data)
    assert [f["flag"] for f in rf.timeline_crosses_deadline(unowned, registry)] == [
        "timeline_crosses_deadline"]
    assert rf.deadlines_cleared_by_assumption(unowned, registry) == []
    # No registry: neither can say anything, and registry_not_loaded says so instead.
    assert rf.deadlines_cleared_by_assumption(model, None) == []
