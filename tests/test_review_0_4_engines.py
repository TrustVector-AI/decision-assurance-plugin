"""Engines review for 0.4: one test (or a few) per finding, each written before its fix.

Every number is an EXAMPLE placeholder chosen so the expected value can be worked out
by hand in the comment above it. Inputs are built in tmp_path or copied from
tests/fixtures/boundary; nothing here reads a shipped example except to confirm that
it still runs.
"""

from __future__ import annotations

import copy
import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas.cost_model import CostModel
from schemas.decision_record import DecisionRecord
from schemas.loader import load_cost_model, load_decision_record, resolve_payoff_ref
from scripts import cost_engine as ce
from scripts import decision_tree as dt
from scripts import red_flags as rf

ROOT = Path(__file__).resolve().parent.parent
BOUNDARY = ROOT / "tests" / "fixtures" / "boundary"
QUICKSTART = ROOT / "examples" / "quickstart" / "decision.yaml"

ASSUMPTIONS = [
    {"id": "A-DR", "text": "EXAMPLE rate", "owner": "EXAMPLE", "basis": "EXAMPLE", "range": [0, 0.2],
     "who_can_confirm": "EXAMPLE", "value": 0},
    {"id": "A-AUTH", "text": "EXAMPLE month", "owner": "EXAMPLE", "basis": "EXAMPLE", "range": [1, 20],
     "who_can_confirm": "EXAMPLE"},
    {"id": "A-X", "text": "EXAMPLE figures", "owner": "EXAMPLE", "basis": "EXAMPLE", "range": [0, 9e9],
     "who_can_confirm": "EXAMPLE"},
    {"id": "A-P", "text": "EXAMPLE chance the deal closes", "owner": "EXAMPLE", "basis": "EXAMPLE",
     "range": [0.3, 0.7], "who_can_confirm": "EXAMPLE"},
]


def cost_line(line_id="L1", amount=1200, **more):
    return {"id": line_id, "wbs": "engineering", "low": amount, "likely": amount, "high": amount,
            "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "A-X", **more}


def fee_line(fixed=120, share=0.10, minimum=0, **more):
    def triple(value):
        return {"low": value, "likely": value, "high": value}
    return {"id": "FEE", "wbs": "managed_boundary_fee", "fixed_annual": triple(fixed),
            "revenue_share_pct": triple(share), "annual_minimum": minimum, "timing": "recurring",
            "start_month": 1, "assumption": "A-X", **more}


def revenue(acv=1200, p_stage=0.5, **more):
    return {"id": "R1", "customer": "EXAMPLE", "acv": acv, "p_stage": p_stage, "ramp": [1],
            "earliest_month": 1, "depends_on_authorization": True, "assumption": "A-X", **more}


def model_data(model_id="M", lines=None, revenue_lines=None, **more) -> dict:
    return {"model_id": model_id, "horizon_years": 1, "estimate_class": 4, "discount_rate": "A-DR",
            "authorization_month": 1, "authorization_assumption": "A-AUTH",
            "lines": lines if lines is not None else [cost_line()],
            "revenue": [revenue()] if revenue_lines is None else revenue_lines,
            "assumptions": copy.deepcopy(ASSUMPTIONS), **more}


def model(**more) -> CostModel:
    return CostModel.model_validate(model_data(**more))


def flags(findings: list[dict]) -> list[str]:
    return [item["flag"] for item in findings]


def boundary_copy(tmp_path: Path, replace: dict[str, str] | None = None) -> Path:
    """A copy of tests/fixtures/boundary with text replaced in its decision.yaml."""
    folder = tmp_path / "case"
    shutil.copytree(BOUNDARY, folder)
    record = folder / "decision.yaml"
    text = record.read_text(encoding="utf-8")
    for old, new in (replace or {}).items():
        assert old in text, old
        text = text.replace(old, new)
    record.write_text(text, encoding="utf-8")
    return record


B_AS_CHANCE = (
    '  - {id: B, type: chance, uncertainty: U3, children: [B_deal, B_nodeal]}\n'
    '  - {id: B_deal, type: terminal, payoff_ref: "costs/B.yaml#npv_if_U3"}\n'
    '  - {id: B_nodeal, type: terminal, payoff_ref: "costs/B.yaml#npv_if_not_U3"}\n'
)
A_AS_CHANCE = (
    '  - {id: A, type: chance, uncertainty: U3, children: [A_deal, A_nodeal]}\n'
    '  - {id: A_deal, type: terminal, payoff_ref: "costs/A.yaml#npv_if_U3"}\n'
    '  - {id: A_nodeal, type: terminal, payoff_ref: "costs/A.yaml#npv_if_not_U3"}\n'
)


def problems_of(record: Path) -> str:
    with pytest.raises(dt.TreeValidationError) as stopped:
        dt.run(record)
    return "\n".join(stopped.value.problems)


# --- 1. a terminal's scenario against the chance nodes above it -----------------------


def test_a_terminal_under_a_chance_node_must_not_apply_its_probability_a_second_time(tmp_path):
    """A_deal sits on the branch where U3 is true but takes costs/A.yaml#base, where the
    revenue is still multiplied by U3's p. EV(A) came out as -300,000 instead of 600,000."""
    record = boundary_copy(tmp_path, {'"costs/A.yaml#npv_if_U3"': '"costs/A.yaml#base"'})
    text = problems_of(record)
    line = next(item for item in text.splitlines() if item.startswith("terminal A_deal"))
    assert "U3" in line and "costs/A.yaml#base" in line
    assert "costs/A.yaml#npv_if_U3" in line          # what to point it at
    assert "twice" in line


def test_a_scenario_that_takes_the_other_outcome_as_given_stops_the_run(tmp_path):
    """The two terminals of A swapped: the first child (U3 true) points at npv_if_not_U3."""
    record = boundary_copy(tmp_path, {
        '"costs/A.yaml#npv_if_U3"': '"costs/A.yaml#TEMP"',
        '"costs/A.yaml#npv_if_not_U3"': '"costs/A.yaml#npv_if_U3"',
        '"costs/A.yaml#TEMP"': '"costs/A.yaml#npv_if_not_U3"'})
    lines = problems_of(record).splitlines()
    deal = next(item for item in lines if item.startswith("terminal A_deal"))
    assert "U3" in deal and "costs/A.yaml#npv_if_not_U3" in deal and "costs/A.yaml#npv_if_U3" in deal
    nodeal = next(item for item in lines if item.startswith("terminal A_nodeal"))
    assert "U3" in nodeal and "costs/A.yaml#npv_if_U3" in nodeal


def test_a_terminal_outside_the_chance_node_cannot_hold_a_swept_probability_fixed(tmp_path):
    """B written as one terminal on costs/B.yaml#base. Its revenue hangs on U3 too, but
    the sweep of U3 moved A and held B fixed: a 720,000 value of information and a switch
    point at 0.6 that the same tree with a chance node on B does not have."""
    record = boundary_copy(tmp_path, {
        B_AS_CHANCE: '  - {id: B, type: terminal, payoff_ref: "costs/B.yaml#base"}\n'})
    text = problems_of(record)
    line = next(item for item in text.splitlines() if item.startswith("terminal B"))
    assert "U3" in line and "costs/B.yaml#base" in line
    assert "costs/B.yaml#npv_if_U3" in line and "costs/B.yaml#npv_if_not_U3" in line


def test_the_command_line_stops_and_names_the_terminal(tmp_path, capsys):
    record = boundary_copy(tmp_path, {'"costs/A.yaml#npv_if_U3"': '"costs/A.yaml#base"'})
    out = tmp_path / "out"
    assert dt.main([str(record), "--out", str(out)]) == 1
    assert "terminal A_deal" in capsys.readouterr().err
    assert (out / "stopped.md").is_file() and not (out / "decision.json").exists()
    assert "terminal A_deal" in (out / "stopped.md").read_text(encoding="utf-8")


def test_risk_adjusted_terminals_are_fine_when_no_chance_node_sweeps_the_uncertainty(tmp_path):
    """Both options as plain terminals on `base`: p is applied once, by the cost engine,
    and the tree has nothing to sweep. EV(A) = 0.5 x 3,600,000 - 1,200,000 = 600,000."""
    record = boundary_copy(tmp_path, {
        A_AS_CHANCE: '  - {id: A, type: terminal, payoff_ref: "costs/A.yaml#base"}\n',
        B_AS_CHANCE: '  - {id: B, type: terminal, payoff_ref: "costs/B.yaml#base"}\n'})
    result = dt.run(record)
    assert {row["option"]: round(row["ev_p50"]) for row in result["ev_table"]} == {
        "A": 600000, "B": 960000}


def test_the_fixture_and_the_quickstart_example_still_run_unchanged():
    result = dt.run(BOUNDARY / "decision.yaml")
    assert {row["option"]: round(row["ev_p50"]) for row in result["ev_table"]} == {
        "A": 600000, "B": 960000}
    assert dt.run(QUICKSTART)["recommended"]["p50"] == "B"


# --- 2. the by-year table adds up -----------------------------------------------------

ECONOMICS = {"revenue_per_tenant_month": 100, "model_call_cost_per_tenant_month": {"provider": 20},
             "hosting_cost_per_tenant_month": 10, "managed_boundary_fee": "none", "assumption": "A-X"}


def table_rows(text: str) -> tuple[list[str], list[list[str]]]:
    rows = [[cell.strip() for cell in line.strip("|").split("|")]
            for line in text.splitlines() if line.startswith("|") and "---" not in line]
    return rows[0], rows[1:]


def number(cell: str) -> float:
    return float(cell.replace(",", ""))


def test_the_by_year_total_net_is_the_sum_of_its_rows_with_unit_economics():
    """Two years. Revenue 1,200 x 0.5 = 600 a year; variable cost 30% of it = 180 a year;
    cost 1,200 in year 1. Net: 600 - 180 - 1,200 = -780 in year 1, 420 in year 2, -360 in
    all. The Total row said 1,200 - 1,200 = 0."""
    result = ce.evaluate(model(horizon_years=2, unit_economics=ECONOMICS))
    header, rows = table_rows(ce.render_by_year(result))
    net, revenue_col, cost = header.index("Net P50"), header.index("Revenue"), header.index("Cost P50")
    variable = header.index("Variable cost")
    assert [number(row[net]) for row in rows] == [-780, 420, -360]
    for row in rows:                      # every row adds up, the Total row included
        assert number(row[revenue_col]) - number(row[variable]) - number(row[cost]) == number(row[net])
    assert [row["variable_cost"] for row in result["by_year"]] == pytest.approx([180, 180])


def test_the_by_year_table_without_unit_economics_keeps_its_columns():
    result = ce.evaluate(model(horizon_years=2))
    header, rows = table_rows(ce.render_by_year(result))
    assert header == ["Year", "Months", "One-time P50", "Recurring P50", "Cost P50", "Cost P80",
                      "Revenue", "Net P50"]
    assert [number(row[-1]) for row in rows] == [-600, 600, 0]
    assert "variable_cost" not in result["by_year"][0]


# --- 3. after_authorization with a calendar end_month ---------------------------------


def after_authorization_model(**line_changes) -> CostModel:
    conmon = {"id": "CM", "wbs": "conmon", "low": 50, "likely": 50, "high": 50, "unit": "USD per month",
              "timing": "recurring", "start_month": 1, "after_authorization": True,
              "assumption": "A-X", **line_changes}
    return model(horizon_years=5, authorization_month=14, lines=[cost_line(), conmon])


def test_an_after_authorization_line_with_an_end_month_is_flagged_with_the_months_charged():
    """Authorization in month 14, end_month 24 meant as 24 months: charged in months 14
    to 24, which is 11 months."""
    findings = rf.integrity_checks(after_authorization_model(end_month=24))
    found = [item for item in findings if item["flag"] == "after_authorization_end_month"]
    assert len(found) == 1, flags(findings)
    evidence = found[0]["evidence"]
    assert "CM" in evidence and "month 24" in evidence and "11 month" in evidence
    assert "month 14" in evidence


def test_an_after_authorization_line_without_an_end_month_is_not_flagged():
    assert "after_authorization_end_month" not in flags(
        rf.integrity_checks(after_authorization_model()))


def test_a_line_that_is_never_charged_keeps_its_own_flag_only():
    findings = flags(rf.integrity_checks(after_authorization_model(end_month=12)))
    assert "line_never_charged" in findings and "after_authorization_end_month" not in findings


def test_the_integrity_flags_are_counted():
    assert rf.INTEGRITY_CHECK_COUNT == 15


# --- 4. the red-flag checks count the fee line ----------------------------------------


def fee_model(**more) -> CostModel:
    """One year. Engineering 1,000; contingency 250; fee: fixed 2,000 a year, no share,
    vendor named, no quote. Class 4 asks for contingency of at least 20% of base cost."""
    lines = [cost_line(amount=1000),
             cost_line("CONT", 250, wbs="contingency"),
             fee_line(fixed=2000, share=0, vendor="EXAMPLE Provider")]
    return model(lines=lines, **more)


def test_contingency_is_compared_with_a_base_that_includes_the_fee():
    """250 is 25% of the 1,000 line and passed. Against 1,000 + 2,000 it is 8.3%."""
    assert rf.contingency_share(fee_model()) == pytest.approx((250, 3000))
    found = [item for item in rf.contingency_below_class(fee_model())
             if item["flag"] == "contingency_below_class"]
    assert len(found) == 1 and "8.3%" in found[0]["evidence"]


def test_a_fee_line_with_a_vendor_and_no_quote_is_flagged():
    found = rf.vendor_line_without_quote(fee_model())
    assert len(found) == 1 and "FEE (EXAMPLE Provider)" in found[0]["evidence"]
    quoted = model(lines=[cost_line(), fee_line(vendor="EXAMPLE Provider", quotes=1)])
    assert rf.vendor_line_without_quote(quoted) == []


def test_the_stop_gate_evidence_quotes_the_scenario_cost_the_engine_reports():
    """Stopped after month 6: engineering 1,000 + contingency 250 + half a year of the fee
    1,000 = 2,250. The evidence said 1,250 and 20.0%; 250 / 2,250 is 11.1%."""
    stopped = fee_model(scenarios=[{"id": "stop6", "stop_month": 6, "revenue": "none"}])
    assert ce.evaluate(stopped, "stop6")["totals"]["cost_p50"] == pytest.approx(2250)
    found = [item for item in rf.integrity_checks(stopped)
             if item["flag"] == "contingency_charged_in_full_at_stop_gate"]
    assert len(found) == 1
    assert "2,250" in found[0]["evidence"] and "11.1%" in found[0]["evidence"]


def test_a_model_whose_only_cost_is_a_fee_does_not_spend_nothing():
    only_fee = model(lines=[cost_line(amount=0), fee_line(fixed=2000, share=0)], revenue_lines=[])
    assert rf.spends_nothing(only_fee) is False
    assert "no_contingency" in flags(rf.run_all(only_fee))
    free = model(lines=[cost_line(amount=0), fee_line(fixed=0, share=0.1)], revenue_lines=[])
    assert rf.spends_nothing(free) is True


# --- 5. `given` must name an uncertainty some revenue hangs on -------------------------


def test_a_scenario_given_that_no_revenue_hangs_on_is_rejected():
    with pytest.raises(ValidationError) as error:
        model(scenarios=[{"id": "typo", "given": {"U_DOES_NOT_EXIST": True}}])
    message = str(error.value)
    assert "scenario typo" in message and "U_DOES_NOT_EXIST" in message


def test_a_scenario_given_on_the_uncertainty_of_a_revenue_line_is_accepted():
    hanging = model(revenue_lines=[revenue(p_stage_uncertainty="U3")],
                    scenarios=[{"id": "deal", "given": {"U3": True}}])
    # Revenue counted in full: 1,200 against a cost of 1,200.
    assert ce.evaluate(hanging, "deal")["npv"]["p50"] == pytest.approx(0)
    assert hanging.scenario("npv_if_not_U3").given == {"U3": False}
    assert load_cost_model(BOUNDARY / "costs" / "A.yaml", BOUNDARY / "decision.yaml").revenue


# --- 6. cost_ref and payoff_ref stay inside the record's folder ------------------------


def outside_case(tmp_path: Path, reference: str) -> Path:
    """The boundary fixture with option B's model moved next to the record's folder and
    referred to by `reference`."""
    record = boundary_copy(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    shutil.copy(record.parent / "costs" / "B.yaml", elsewhere / "B.yaml")
    target = reference.format(elsewhere=elsewhere)
    record.write_text(record.read_text(encoding="utf-8").replace("costs/B.yaml", target),
                      encoding="utf-8")
    return record


@pytest.mark.parametrize("reference", ["../elsewhere/B.yaml", "{elsewhere}/B.yaml",
                                       "costs/../../elsewhere/B.yaml"])
def test_a_cost_model_outside_the_records_folder_stops_the_run(tmp_path, reference):
    record = outside_case(tmp_path, reference)
    with pytest.raises(ValueError) as stopped:
        dt.run(record)
    message = str(stopped.value)
    assert "outside the record's folder" in message
    assert "option B" in message and "terminal B_deal" in message
    with pytest.raises(ValueError, match="outside the record's folder"):
        load_decision_record(record)


def test_a_file_outside_the_folder_is_never_read_or_quoted(tmp_path, capsys):
    record = boundary_copy(tmp_path)
    secret = tmp_path / "secrets.txt"
    secret.write_text("api_key: EXAMPLE-SECRET-VALUE\npassword: [unclosed\n", encoding="utf-8")
    record.write_text(record.read_text(encoding="utf-8").replace("costs/B.yaml", "../secrets.txt"),
                      encoding="utf-8")
    out = tmp_path / "out"
    assert dt.main([str(record), "--out", str(out)]) == 1
    shown = capsys.readouterr().err + (out / "stopped.md").read_text(encoding="utf-8")
    assert "outside the record's folder" in shown
    assert "unclosed" not in shown and "EXAMPLE-SECRET-VALUE" not in shown


def test_the_readers_refuse_an_outside_path_on_their_own(tmp_path):
    record = boundary_copy(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    shutil.copy(record.parent / "costs" / "B.yaml", tmp_path / "elsewhere" / "B.yaml")
    with pytest.raises(ValueError, match="outside the record's folder"):
        resolve_payoff_ref(record, "../elsewhere/B.yaml#base")
    raw = yaml.safe_load(record.read_text(encoding="utf-8"))
    raw["options"][1]["cost_ref"] = "../elsewhere/B.yaml"
    inputs, problems = dt.input_hashes(DecisionRecord.model_validate(raw), record)
    assert any("outside the record's folder" in problem for problem in problems)
    assert all("elsewhere" not in item["path"] for item in inputs["cost_models"])


def test_a_path_that_leaves_and_comes_back_into_the_folder_is_still_read(tmp_path):
    record = boundary_copy(tmp_path, {"cost_ref: costs/B.yaml": "cost_ref: costs/../costs/B.yaml"})
    assert dt.run(record)["recommended"]["p50"] == "B"


# --- 7. a value of information that is not zero is not printed as zero ------------------


def small_unit_result() -> dict:
    """Amounts in millions. A: 1.0 with the sponsor, -0.6 without, p = 0.5, so 0.2. B: 0.1.
    Knowing first: 0.5 x 1.0 + 0.5 x 0.1 = 0.55, so the value of information is 0.35."""
    record = DecisionRecord.model_validate({
        "decision_id": "example-small-units", "as_of": "2026-12-05",
        "question": "EXAMPLE (amounts in USD millions)", "owner": "EXAMPLE Owner",
        "options": [{"id": "A", "name": "EXAMPLE go"}, {"id": "B", "name": "EXAMPLE wait"}],
        "uncertainties": [{"id": "U1", "name": "EXAMPLE sponsor", "p": 0.5, "basis": "assumption",
                           "owner": "EXAMPLE", "who_can_confirm": "EXAMPLE", "evidence_needed": "EXAMPLE"}],
        "tree": [{"id": "D", "type": "decision", "children": ["A", "B"]},
                 {"id": "A", "type": "chance", "uncertainty": "U1", "children": ["A_yes", "A_no"]},
                 {"id": "A_yes", "type": "terminal", "payoff_ref": "costs/A.yaml#yes"},
                 {"id": "A_no", "type": "terminal", "payoff_ref": "costs/A.yaml#no"},
                 {"id": "B", "type": "terminal", "payoff_ref": "costs/B.yaml#base"}]})
    payoffs = {"A_yes": 1.0, "A_no": -0.6, "B": 0.1}
    return dt.analyse(record, {"p50": payoffs, "p80": dict(payoffs)})


def test_a_small_value_of_information_is_printed_and_not_called_zero():
    result = small_unit_result()
    assert result["evpi"]["p50"][0]["evpi"] == pytest.approx(0.35)
    text, markdown = dt.render(result), dt.render_markdown(result)
    assert "no question changes the choice" not in text
    assert "No question changes the choice" not in markdown
    assert "U1 0.35" in text
    row = next(line for line in markdown.splitlines() if line.startswith("| 1 | U1"))
    assert "| 0.35 | 0.35 |" in row


def test_a_value_of_information_of_zero_still_says_so():
    result = dt.run(QUICKSTART)
    assert "no question changes the choice: every value of information is 0" in dt.render(result)
    assert "No question changes the choice" in dt.render_markdown(result)
    assert "1. U1 0  (p = 0.30" in dt.render(result)


# --- 8. a quote states p = 0 or p = 1 only in an explicit form --------------------------


@pytest.mark.parametrize("text, p", [
    ("Phase 1 of the pilot ends in 2027", 1.0),
    ("Table 0 lists the classes", 0.0),
    ("See section 1 and annex 0 of the rules", 1.0),
    ("See section 1 and annex 0 of the rules", 0.0),
])
def test_a_bare_one_or_zero_in_a_quote_does_not_state_a_certainty(text, p):
    assert dt.states_probability(text, p) is False


@pytest.mark.parametrize("text, p", [
    ("the requirement applies in 100% of cases", 1.0),
    ("100 percent of applicants", 1.0),
    ("with a probability of 1", 1.0),
    ("p = 1.0 under the rule", 1.0),
    ("0% of packages were accepted", 0.0),
    ("the probability is 0", 0.0),
    ("a probability of 0.0", 0.0),
    ("about 80 percent of the time", 0.8),
    ("a likelihood of .35", 0.35),
])
def test_an_explicit_statement_of_the_probability_still_counts(text, p):
    assert dt.states_probability(text, p) is True


# --- 9. sensitivity leaves out a probability the scenario takes as settled ---------------


def test_sensitivity_does_not_sweep_a_stage_probability_the_scenario_takes_as_given():
    """p_stage hangs on U3 and its assumption A-P runs from 0.3 to 0.7. In npv_if_U3 the
    revenue is counted in full, so there is nothing to sweep; in base there is."""
    hanging = model(revenue_lines=[revenue(p_stage_uncertainty="U3", assumption="A-P")])
    settled = ce.evaluate(hanging, "npv_if_U3")
    assert "p_stage:R1" not in [row["input"] for row in settled["assumption_sensitivity"]]
    reason = next(item for item in settled["assumption_sensitivity_not_computed"]
                  if item.startswith("p_stage:R1"))
    assert "U3" in reason
    base = ce.evaluate(hanging)
    row = next(item for item in base["assumption_sensitivity"] if item["input"] == "p_stage:R1")
    # Revenue 1,200 x p less a cost of 1,200: -840 at 0.3, -360 at 0.7.
    assert (row["npv_at_low"], row["npv_at_high"]) == pytest.approx((-840, -360))


# --- 10. the options matrix says when an option is never cash-negative -------------------


def test_the_options_matrix_says_never_negative_for_an_option_that_spends_nothing(tmp_path):
    folder = tmp_path / "case"
    (folder / "costs").mkdir(parents=True)
    spends = model_data("A")
    waits = model_data("D", lines=[cost_line(amount=0)], revenue_lines=[])
    for name, data in (("A", spends), ("D", waits)):
        (folder / "costs" / f"{name}.yaml").write_text(yaml.safe_dump(data, sort_keys=False),
                                                       encoding="utf-8")
    record = folder / "decision.yaml"
    record.write_text(yaml.safe_dump({
        "decision_id": "example-wait", "as_of": "2026-12-05", "question": "EXAMPLE: go or wait?",
        "owner": "EXAMPLE Owner",
        "options": [{"id": "A", "name": "EXAMPLE go", "cost_ref": "costs/A.yaml"},
                    {"id": "D", "name": "EXAMPLE wait", "cost_ref": "costs/D.yaml"}],
        "tree": [{"id": "D1", "type": "decision", "children": ["A", "D"]},
                 {"id": "A", "type": "terminal", "payoff_ref": "costs/A.yaml#base"},
                 {"id": "D", "type": "terminal", "payoff_ref": "costs/D.yaml#base"}],
    }, sort_keys=False), encoding="utf-8")
    result = dt.run(record)
    rows = {row["option"]: row for row in result["options_matrix"]}
    assert rows["D"]["payback_month_p50"] is None
    assert rows["D"]["payback_note_p50"] == ce.PAYBACK_NEVER_NEGATIVE
    markdown = dt.render_markdown(result)
    start = markdown.index("## Options matrix")
    matrix = [line for line in markdown[start:].splitlines() if line.startswith("| ")]
    wait = next(line for line in matrix if line.startswith("| D |"))
    go = next(line for line in matrix if line.startswith("| A |"))
    assert "| never negative |" in wait
    # A: 1,200 spent in month 1, 50 a month earned; 600 by month 12, so it never pays back.
    assert "| none |" in go and "never negative" not in go
