"""Build-versus-buy choices, staffing, risk and cost of delay. Hand-computed.

Model M2 (24 months, discount rate 0, every three-point estimate flat so P80 = P50).
Two choice groups:

    images:   vendor (buy)    | inhouse (build)
    platform: selfhost (build) | managed (buy, authorization 4 months earlier)

Authorization month 12 (8 under `managed`).

Lines (amount per month unless one-time):
    C1  always            one-time m1                 100
    CT  always            contingency, one-time m1     60
    I1  images=vendor     vendor fee 10/m, m1..24     240   vendor, 1 quote
    I1b images=vendor     staff 2/m, m1..24, 0.25 FTE  48
    I2  images=inhouse    one-time 80 over m1..4, 2 FTE 80
    I3  images=inhouse    staff 5/m, m5..24, 0.5 FTE  100
    P1  platform=selfhost one-time 600 over m2..7, 3 FTE 600
    P2  platform=selfhost hosting 20/m, m4..24        420
    P3  platform=selfhost staff 30/m from m2, ramp 2, 2 FTE: 15 + 22 * 30 = 675
    P4  platform=managed  vendor fee 70/m, m1..24    1680   vendor, 1 quote
    P5  platform=managed  staff 15/m, m1..24, 1 FTE   360
    K1  always            conmon 10/m from the authorization month
                          selfhost: m12..24 = 130; managed: m8..24 = 170
Revenue R1: 1200 a year, certain, from authorization
                          selfhost: 13 months = 1300; managed: 17 months = 1700
Risks: RK1 (platform=selfhost) p 0.5, impact 100/200/300 -> PERT 200 -> 100, delay 2 months
       RK2 (always)            p 0.2, impact 50          -> 10

    self + inhouse: 100 + 60 + 80 + 100 + 600 + 420 + 675 + 130 = 2165; NPV 1300 - 2165 = -865
    self + vendor:  100 + 60 + 240 + 48 + 600 + 420 + 675 + 130 = 2273; NPV -973
    managed+vendor: 100 + 60 + 240 + 48 + 1680 + 360 + 170      = 2658; NPV 1700 - 2658 = -958
"""

import copy

import pytest
from pydantic import ValidationError

from schemas import CostModel
from scripts import cost_engine as ce
from scripts import red_flags as rf
from test_cost_engine import ASSUMPTIONS, CLASS_TABLE


def flat(amount: float) -> dict:
    return {"low": amount, "likely": amount, "high": amount}


def m2_data() -> dict:
    return {
        "model_id": "M2",
        "as_of": "2026-12-05",
        "horizon_years": 2,
        "estimate_class": 4,
        "discount_rate": "DR",
        "authorization_month": 12,
        "authorization_assumption": "AUTH",
        "choice_groups": [
            {"id": "images", "name": "EXAMPLE hardened images", "options": [
                {"id": "vendor", "name": "EXAMPLE vendor images", "kind": "buy"},
                {"id": "inhouse", "name": "EXAMPLE in-house images", "kind": "build"},
            ]},
            {"id": "platform", "name": "EXAMPLE environment", "options": [
                {"id": "selfhost", "name": "EXAMPLE self-hosted", "kind": "build"},
                {"id": "managed", "name": "EXAMPLE third-party platform", "kind": "buy",
                 "authorization_delta_months": -4, "assumption": "AUTH"},
            ]},
        ],
        "lines": [
            {"id": "C1", "wbs": "readiness", **flat(100), "unit": "USD", "timing": "one_time",
             "start_month": 1, "assumption": "X"},
            {"id": "CT", "wbs": "contingency", **flat(60), "unit": "USD", "timing": "one_time",
             "start_month": 1, "assumption": "X"},
            {"id": "I1", "wbs": "tooling", **flat(10), "unit": "USD per month",
             "timing": "recurring", "start_month": 1, "assumption": "X",
             "vendor": "EXAMPLE Image Vendor", "quotes": 1, "when": {"images": "vendor"}},
            {"id": "I1b", "wbs": "staff", **flat(2), "unit": "USD per month",
             "timing": "recurring", "start_month": 1, "assumption": "X", "fte": 0.25,
             "when": {"images": "vendor"}},
            {"id": "I2", "wbs": "engineering", **flat(80), "unit": "USD", "timing": "one_time",
             "start_month": 1, "duration_months": 4, "assumption": "X", "fte": 2,
             "when": {"images": "inhouse"}},
            {"id": "I3", "wbs": "staff", **flat(5), "unit": "USD per month",
             "timing": "recurring", "start_month": 5, "assumption": "X", "fte": 0.5,
             "when": {"images": "inhouse"}},
            {"id": "P1", "wbs": "engineering", **flat(600), "unit": "USD", "timing": "one_time",
             "start_month": 2, "duration_months": 6, "assumption": "X", "fte": 3,
             "when": {"platform": "selfhost"}},
            {"id": "P2", "wbs": "hosting_delta", **flat(20), "unit": "USD per month",
             "timing": "recurring", "start_month": 4, "assumption": "X",
             "when": {"platform": "selfhost"}},
            {"id": "P3", "wbs": "staff", **flat(30), "unit": "USD per month",
             "timing": "recurring", "start_month": 2, "ramp_months": 2, "assumption": "X",
             "fte": 2, "when": {"platform": ["selfhost"]}},
            {"id": "P4", "wbs": "hosting_delta", **flat(70), "unit": "USD per month",
             "timing": "recurring", "start_month": 1, "assumption": "X",
             "vendor": "EXAMPLE Platform Vendor", "quotes": 1, "when": {"platform": "managed"}},
            {"id": "P5", "wbs": "staff", **flat(15), "unit": "USD per month",
             "timing": "recurring", "start_month": 1, "assumption": "X", "fte": 1,
             "when": {"platform": "managed"}},
            {"id": "K1", "wbs": "conmon", **flat(10), "unit": "USD per month",
             "timing": "recurring", "start_month": 1, "after_authorization": True,
             "assumption": "X"},
        ],
        "revenue": [
            {"id": "R1", "customer": "EXAMPLE Agency", "acv": 1200, "p_stage": 1.0, "ramp": 1,
             "earliest_month": 1, "depends_on_authorization": True, "assumption": "X",
             "sponsor_uncertainty": "U1"},
        ],
        "risks": [
            {"id": "RK1", "text": "EXAMPLE build overruns", "p": 0.5, "impact_low": 100,
             "impact_likely": 200, "impact_high": 300, "delay_months": 2, "owner": "EXAMPLE",
             "assumption": "X", "when": {"platform": "selfhost"}},
            {"id": "RK2", "text": "EXAMPLE audit finding", "p": 0.2, "impact_low": 50,
             "impact_likely": 50, "impact_high": 50, "owner": "EXAMPLE", "assumption": "X"},
        ],
        "assumptions": copy.deepcopy(ASSUMPTIONS),
        "scenarios": [
            {"id": "self_inhouse", "choices": {"images": "inhouse", "platform": "selfhost"}},
            {"id": "self_vendor", "choices": {"images": "vendor", "platform": "selfhost"}},
            {"id": "managed_vendor", "choices": {"images": "vendor", "platform": "managed"}},
        ],
    }


def m2(data: dict | None = None) -> CostModel:
    data = data or m2_data()
    for assumption in data["assumptions"]:
        if assumption["id"] == "AUTH":
            assumption["range"] = [6, 18]
    return CostModel.model_validate(data)


def evaluate(scenario: str, model: CostModel | None = None, **kwargs) -> dict:
    return ce.evaluate(model or m2(), scenario, class_table=CLASS_TABLE, **kwargs)


def rejects(data: dict, fragment: str) -> None:
    with pytest.raises(ValidationError) as caught:
        m2(data)
    assert fragment in str(caught.value)


# --- which lines count ----------------------------------------------------------


def test_applies():
    choices = {"images": "vendor", "platform": "selfhost"}
    assert ce.applies(None, choices)
    assert ce.applies({"images": "vendor"}, choices)
    assert not ce.applies({"images": "inhouse"}, choices)
    assert ce.applies({"platform": ["selfhost", "hybrid"]}, choices)
    assert not ce.applies({"images": "vendor", "platform": "managed"}, choices)


def test_only_lines_for_the_chosen_options_are_counted():
    ids = [row["id"] for row in evaluate("self_inhouse")["lines"]]
    assert ids == ["C1", "CT", "I2", "I3", "P1", "P2", "P3", "K1"]
    ids = [row["id"] for row in evaluate("managed_vendor")["lines"]]
    assert ids == ["C1", "CT", "I1", "I1b", "P4", "P5", "K1"]


# --- cost, NPV and time to authorization ------------------------------------------


def test_cost_and_npv_per_combination():
    assert evaluate("self_inhouse")["totals"]["cost_p50"] == pytest.approx(2165)
    assert evaluate("self_vendor")["totals"]["cost_p50"] == pytest.approx(2273)
    assert evaluate("managed_vendor")["totals"]["cost_p50"] == pytest.approx(2658)
    assert evaluate("self_inhouse")["npv"]["p50"] == pytest.approx(1300 - 2165)
    assert evaluate("self_vendor")["npv"]["p50"] == pytest.approx(1300 - 2273)
    assert evaluate("managed_vendor")["npv"]["p50"] == pytest.approx(1700 - 2658)


def test_choice_moves_the_authorization_month_and_what_hangs_on_it():
    selfhost = evaluate("self_vendor")
    managed = evaluate("managed_vendor")
    assert selfhost["authorization_month"] == 12
    assert managed["authorization_month"] == 8
    # conmon starts in the authorization month: 13 months vs 17 months at 10
    assert selfhost["totals"]["by_wbs"]["conmon"] == pytest.approx(130)
    assert managed["totals"]["by_wbs"]["conmon"] == pytest.approx(170)
    assert selfhost["totals"]["revenue_risk_adjusted"] == pytest.approx(1300)
    assert managed["totals"]["revenue_risk_adjusted"] == pytest.approx(1700)
    assert managed["monthly"]["revenue"][6] == 0 and managed["monthly"]["revenue"][7] == 100


def test_one_time_line_is_spread_over_its_duration():
    line = next(l for l in m2().lines if l.id == "P1")
    factors = ce.line_factors(line, 24)
    assert factors[0] == 0
    assert factors[1:7] == pytest.approx([1 / 6] * 6)        # months 2..7
    assert sum(factors) == pytest.approx(1.0)
    # stopping at month 4 spends only three of the six months
    assert sum(ce.line_factors(line, 24, stop_month=4)) == pytest.approx(0.5)


def test_vendor_and_labor_split():
    assert evaluate("self_inhouse")["totals"]["vendor_p50"] == 0
    assert evaluate("self_inhouse")["totals"]["labor_p50"] == pytest.approx(80 + 100 + 600 + 675)
    assert evaluate("managed_vendor")["totals"]["vendor_p50"] == pytest.approx(240 + 1680)
    assert evaluate("managed_vendor")["totals"]["labor_p50"] == pytest.approx(48 + 360)


# --- staffing -------------------------------------------------------------------


def test_staffing_profile_self_hosted_with_in_house_images():
    # m1: I2 2 -> 2
    # m2: I2 2 + P1 3 + P3 at half ramp 1 -> 6
    # m3, m4: 2 + 3 + 2 -> 7
    # m5..7: I3 0.5 + P1 3 + P3 2 -> 5.5
    # m8..24: I3 0.5 + P3 2 -> 2.5
    result = evaluate("self_inhouse")
    fte = result["monthly"]["fte"]
    assert fte[:8] == pytest.approx([2, 6, 7, 7, 5.5, 5.5, 5.5, 2.5])
    assert fte[-1] == pytest.approx(2.5)
    staffing = result["staffing"]
    assert staffing["peak_fte"] == pytest.approx(7)
    assert staffing["peak_month"] == 3
    assert staffing["steady_state_fte"] == pytest.approx(2.5)
    # 2 + 6 + 7 + 7 + 3 * 5.5 + 17 * 2.5 = 81
    assert staffing["fte_months"] == pytest.approx(81)
    assert staffing["fte_months_by_wbs"] == {
        "engineering": pytest.approx(2 * 4 + 3 * 6),          # 26
        "staff": pytest.approx(0.5 * 20 + 1 + 2 * 22),        # 55
    }


def test_staffing_profile_managed_platform():
    staffing = evaluate("managed_vendor")["staffing"]
    assert staffing["peak_fte"] == pytest.approx(1.25)        # I1b 0.25 + P5 1
    assert staffing["peak_month"] == 1
    assert staffing["fte_months"] == pytest.approx(1.25 * 24)


def test_fte_does_not_change_cost():
    data = m2_data()
    for line in data["lines"]:
        line.pop("fte", None)
    assert evaluate("self_inhouse", m2(data))["totals"]["cost_p50"] == pytest.approx(2165)


# --- risk -----------------------------------------------------------------------


def test_risk_register_expected_cost_and_delay():
    risk = evaluate("self_inhouse")["risk"]
    # RK1: 0.5 * (100 + 800 + 300) / 6 = 100; RK2: 0.2 * 50 = 10
    assert [row["id"] for row in risk["items"]] == ["RK1", "RK2"]
    assert risk["items"][0]["expected_cost"] == pytest.approx(100)
    assert risk["expected_cost"] == pytest.approx(110)
    assert risk["expected_delay_months"] == pytest.approx(1.0)
    assert risk["contingency_p50"] == pytest.approx(60)
    assert risk["contingency_minus_expected_cost"] == pytest.approx(-50)


def test_risks_follow_the_choices():
    risk = evaluate("managed_vendor")["risk"]
    assert [row["id"] for row in risk["items"]] == ["RK2"]
    assert risk["expected_cost"] == pytest.approx(10)
    assert risk["expected_delay_months"] == 0


def test_expected_risk_cost_is_not_subtracted_from_npv():
    data = m2_data()
    data["risks"] = []
    assert evaluate("self_inhouse", m2(data))["npv"]["p50"] == pytest.approx(1300 - 2165)


# --- cost of delay ----------------------------------------------------------------


def test_delay_sensitivity():
    # managed + vendor, slip 3 months: authorization month 11.
    # conmon 14 months = 140 (30 less), revenue 14 months = 1400 (300 less)
    # NPV = 1400 - (2658 - 30) = -1228; loss = -958 - -1228 = 270; 90 a month
    rows = ce.delay_sensitivity(m2(), "managed_vendor", (3,), CLASS_TABLE)
    assert rows == [
        {
            "slip_months": 3,
            "authorization_month": 11,
            "npv_p50": pytest.approx(-1228),
            "npv_p80": pytest.approx(-1228),
            "npv_loss_p50": pytest.approx(270),
            "npv_loss_p80": pytest.approx(270),          # no line has a range: P80 = P50
            "cost_of_delay_per_month": pytest.approx(90),
            "cost_of_delay_per_month_p80": pytest.approx(90),
        }
    ]


def test_delay_sensitivity_without_an_authorization_month_is_empty():
    data = m2_data()
    data["choice_groups"][1]["options"][1].pop("authorization_delta_months")
    data["lines"] = [l for l in data["lines"] if l["id"] != "K1"]
    data["revenue"] = []
    del data["authorization_month"], data["authorization_assumption"]
    assert ce.delay_sensitivity(m2(data), "self_vendor") == []


# --- comparison table -------------------------------------------------------------


def test_compare_rows():
    rows = {row["scenario"]: row for row in ce.compare(m2(), CLASS_TABLE)}
    assert list(rows) == ["self_inhouse", "self_vendor", "managed_vendor"]
    managed = rows["managed_vendor"]
    assert managed["choices"] == {"images": "vendor", "platform": "managed"}
    assert managed["authorization_month"] == 8
    assert managed["cost_p50"] == pytest.approx(2658)
    assert managed["vendor_p50"] == pytest.approx(1920)
    assert managed["peak_fte"] == pytest.approx(1.25)
    assert managed["npv_p50"] == pytest.approx(-958)
    assert managed["expected_risk_cost"] == pytest.approx(10)
    # slip 6 months: 6 * 100 revenue lost, 6 * 10 conmon saved -> 540 / 6 = 90 a month
    assert managed["cost_of_delay_per_month"] == pytest.approx(90)
    assert rows["self_inhouse"]["peak_fte"] == pytest.approx(7)


def test_compare_renders_a_markdown_table():
    text = ce.render_compare(ce.compare(m2(), CLASS_TABLE))
    lines = text.splitlines()
    assert lines[2].startswith("| Scenario | Choices | Auth. month | Cost P50 |")
    assert "| managed_vendor | images=vendor, platform=managed | 8 | 2,658 |" in text
    assert len(lines) == 4 + 3


def test_monte_carlo_uses_the_chosen_lines():
    result = evaluate("managed_vendor", monte_carlo=True, runs=20)["monte_carlo"]
    assert result["cost_p50"] == pytest.approx(2658)
    assert result["npv_p50"] == pytest.approx(-958)


def test_resolved_view():
    view = ce.resolved(m2(), "managed_vendor")
    assert view.authorization_month == 8
    assert [line.id for line in view.lines] == ["C1", "CT", "I1", "I1b", "P4", "P5", "K1"]
    assert [risk.id for risk in view.risks] == ["RK2"]


# --- schema rules -----------------------------------------------------------------


def test_when_must_name_a_known_group_and_option():
    data = m2_data()
    data["lines"][2]["when"] = {"imagez": "vendor"}
    rejects(data, "unknown choice group 'imagez'")
    data = m2_data()
    data["lines"][2]["when"] = {"images": "bespoke"}
    rejects(data, "'bespoke' is not an option of choice group 'images'")


def test_every_scenario_must_choose_in_every_group():
    data = m2_data()
    del data["scenarios"][0]["choices"]["platform"]
    rejects(data, "no choice made for group(s) ['platform']")


def test_model_with_choices_needs_explicit_scenarios():
    data = m2_data()
    data["scenarios"] = []
    rejects(data, "must define its scenarios")
    with pytest.raises(KeyError):
        m2().scenario("base")


def test_authorization_delta_needs_an_owned_assumption():
    data = m2_data()
    del data["choice_groups"][1]["options"][1]["assumption"]
    rejects(data, "needs an owned assumption")


def test_after_authorization_needs_an_authorization_month():
    data = m2_data()
    data["choice_groups"][1]["options"][1].pop("authorization_delta_months")
    data["revenue"] = []
    del data["authorization_month"], data["authorization_assumption"]
    rejects(data, "after_authorization needs an authorization_month")


def test_duration_is_for_one_time_lines_only():
    data = m2_data()
    data["lines"][3]["duration_months"] = 3
    rejects(data, "duration_months applies to one-time lines only")


def test_risk_impacts_must_be_ordered():
    data = m2_data()
    data["risks"][0]["impact_low"] = 500
    rejects(data, "impact_low <= impact_likely <= impact_high")


# --- red flags --------------------------------------------------------------------


def flags(findings: list[dict]) -> list[str]:
    return [item["flag"] for item in findings]


def view(scenario: str, data: dict | None = None) -> CostModel:
    model = m2(data)
    return ce.resolved(model, scenario).model_copy(update={"scenarios": [model.scenario(scenario)]})


def test_complete_options_raise_no_build_or_buy_flags():
    for scenario in ("self_inhouse", "self_vendor", "managed_vendor"):
        model = view(scenario)
        assert rf.build_option_without_upkeep(model) == []
        assert rf.buy_option_without_vendor_price(model) == []
        assert rf.vendor_line_without_quote(model) == []


def test_in_house_option_without_recurring_staff_is_flagged():
    data = m2_data()
    data["lines"] = [l for l in data["lines"] if l["id"] != "I3"]
    findings = rf.build_option_without_upkeep(view("self_inhouse", data))
    assert flags(findings) == ["build_option_without_upkeep"]
    assert "images=inhouse" in findings[0]["evidence"]


def test_bought_option_without_a_vendor_priced_line_is_flagged():
    data = m2_data()
    for line in data["lines"]:
        if line["id"] == "P4":
            del line["vendor"], line["quotes"]
    findings = rf.buy_option_without_vendor_price(view("managed_vendor", data))
    assert flags(findings) == ["buy_option_without_vendor_price"]
    assert "platform=managed" in findings[0]["evidence"]


def test_bought_option_without_internal_effort_is_flagged():
    data = m2_data()
    data["lines"] = [l for l in data["lines"] if l["id"] != "I1b"]
    assert flags(rf.buy_option_without_vendor_price(view("managed_vendor", data))) == [
        "buy_option_without_internal_effort"
    ]


def test_vendor_line_without_a_written_quote_is_flagged():
    data = m2_data()
    for line in data["lines"]:
        if line["id"] == "I1":
            del line["quotes"]
    findings = rf.vendor_line_without_quote(view("self_vendor", data))
    assert flags(findings) == ["vendor_line_without_quote"]
    assert "I1 (EXAMPLE Image Vendor)" in findings[0]["evidence"]


def test_contingency_below_expected_risk():
    findings = rf.contingency_below_expected_risk(view("self_inhouse"))
    assert flags(findings) == ["contingency_below_expected_risk"]
    assert "110" in findings[0]["evidence"] and "60" in findings[0]["evidence"]
    assert rf.contingency_below_expected_risk(view("managed_vendor")) == []


def test_run_all_checks_each_combination_and_says_where_a_finding_applies():
    findings = rf.run_all(m2(), class_table=CLASS_TABLE)
    by_flag = {item["flag"]: item for item in findings}
    # holds for the two self-hosted combinations only, so it is prefixed
    assert by_flag["contingency_below_expected_risk"]["evidence"].startswith(
        "[images=inhouse, platform=selfhost; images=vendor, platform=selfhost] "
    )
    # holds everywhere, so it is reported once with no prefix
    assert not by_flag["no_fips199_categorization"]["evidence"].startswith("[")
    assert flags(findings).count("no_fips199_categorization") == 1
    for item in findings:
        assert set(item) == {"flag", "evidence", "fix"}


def test_combinations_are_the_distinct_choices_in_use():
    assert rf.choice_combinations(m2()) == [
        ("self_inhouse", {"images": "inhouse", "platform": "selfhost"}),
        ("self_vendor", {"images": "vendor", "platform": "selfhost"}),
        ("managed_vendor", {"images": "vendor", "platform": "managed"}),
    ]


# --- the worked example -----------------------------------------------------------

from pathlib import Path

from schemas.loader import load_cost_model, load_decision_record, resolve_payoff_ref
from schemas.registry import load_registry
from scripts import xlsx_export

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "kestrel"


def test_example_is_valid_and_every_payoff_resolves():
    record = load_decision_record(EXAMPLE / "decision.yaml")
    assert [o.id for o in record.options] == ["A", "B", "C", "D"]
    for node in record.tree:
        if node.type == "terminal":
            model, scenario = resolve_payoff_ref(EXAMPLE / "decision.yaml", node.payoff_ref)
            assert model.scenario(scenario).id == scenario


def test_example_holds_placeholders_only():
    for path in (EXAMPLE / "decision.yaml", *sorted((EXAMPLE / "costs").glob("*.yaml"))):
        text = path.read_text()
        assert text.startswith("# EXAMPLE")
        for line in text.splitlines():
            for key in ("name:", "text:", "description:", "customer:", "vendor:", "owner:"):
                if line.strip().startswith(key) and "choice_groups" not in line:
                    value = line.split(key, 1)[1]
                    assert "EXAMPLE" in value or value.strip() in (
                        "Hardened container images",
                        "Authorized environment",
                    ), line


def test_example_compares_three_ways_to_build_or_buy():
    model = load_cost_model(EXAMPLE / "costs" / "program.yaml")
    rows = {row["scenario"]: row for row in ce.compare(model)}
    assert len(rows) == 6
    assert rows["self_inhouse_sponsor"]["authorization_month"] == 16
    assert rows["platform_vendor_sponsor"]["authorization_month"] == 10
    assert rows["self_inhouse_sponsor"]["vendor_p50"] == 0
    assert rows["platform_vendor_sponsor"]["vendor_p50"] > rows["self_vendor_sponsor"]["vendor_p50"] > 0
    assert rows["platform_vendor_sponsor"]["peak_fte"] < rows["self_vendor_sponsor"]["peak_fte"]
    assert rows["self_inhouse_sponsor"]["peak_fte"] > rows["self_vendor_sponsor"]["peak_fte"]
    # stopping at the gate costs less than carrying on, and earns nothing
    for stem in ("self_inhouse", "self_vendor", "platform_vendor"):
        assert rows[f"{stem}_no_sponsor"]["cost_p50"] < rows[f"{stem}_sponsor"]["cost_p50"]
        assert rows[f"{stem}_no_sponsor"]["revenue_risk_adjusted"] == 0


def test_example_red_flags_are_only_the_one_it_is_meant_to_show():
    model = load_cost_model(EXAMPLE / "costs" / "program.yaml")
    record = load_decision_record(EXAMPLE / "decision.yaml")
    findings = rf.run_all(model, record, load_registry())
    assert flags(findings) == ["revenue_before_authorization"]
    # the self-hosted paths authorize after the customers' earliest start; the platform path does not
    assert findings[0]["evidence"].startswith(
        "[images=inhouse, platform=selfhost; images=vendor, platform=selfhost] "
    )


def test_example_exports_to_a_workbook(tmp_path):
    model = load_cost_model(EXAMPLE / "costs" / "program.yaml")
    target = xlsx_export.export(model, tmp_path / "cost_model.xlsx", "platform_vendor_sponsor")
    from openpyxl import load_workbook

    book = load_workbook(target)
    ids = [row[0].value for row in book["Lines"].iter_rows(min_row=2) if row[0].value]
    assert "PLAT" in ids and "ENG" not in ids
    assert book["Inputs"]["B5"].value == 10
