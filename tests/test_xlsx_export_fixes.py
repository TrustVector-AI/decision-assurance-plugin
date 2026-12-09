"""xlsx export: fixes from the cost review. Each test name says what was wrong."""

from pathlib import Path

import yaml
from openpyxl import load_workbook

from schemas import CostModel
from scripts import xlsx_export
from test_cost_engine import base_model

ROOT = Path(__file__).resolve().parent.parent


def summary_of(book) -> dict:
    sheet = book["Summary"]
    return {sheet.cell(r, 1).value: sheet.cell(r, 2).value for r in range(2, 11)}


def inputs_of(book) -> dict:
    return {row[0]: row for row in book["Inputs"].iter_rows(min_row=2, values_only=True)}


# --- #DIV/0! when P50 is 0 ----------------------------------------------------------


def test_npv_at_p80_was_div_by_zero_when_cost_p50_is_zero(tmp_path):
    """Every line at 0 / 0 / 0: Cost P50 (Lines!K6) is 0, and the old formula
    `PV revenue - PV cost * P80 / P50` divides by it. The guarded formula returns
    PV revenue - PV cost, which is what the engine reports (scale of 1)."""
    data = base_model()
    for line in data["lines"]:
        line.update(low=0, likely=0, high=0)
    model = CostModel.model_validate(data)
    book = load_workbook(xlsx_export.export(model, tmp_path / "zero.xlsx", "with_revenue"))
    pv_revenue = "SUMPRODUCT(Monthly!$C$7:$N$7,Monthly!$C$9:$N$9)"
    pv_cost = "SUMPRODUCT(Monthly!$C$6:$N$6,Monthly!$C$9:$N$9)"
    assert summary_of(book)["NPV at P80 cost"] == (
        f"=IF(Lines!$K$6=0,{pv_revenue}-{pv_cost},"
        f"{pv_revenue}-{pv_cost}*Lines!$K$8/Lines!$K$6)"
    )


def test_scenario_that_is_charged_nothing_gets_the_guarded_formula(tmp_path):
    # The shipped "defer" example costs nothing: Cost P50 is Lines!K4 = 0.
    from schemas.loader import load_cost_model

    model = load_cost_model(ROOT / "examples" / "kestrel" / "costs" / "defer.yaml")
    book = load_workbook(xlsx_export.export(model, tmp_path / "defer.xlsx", "wait"))
    assert summary_of(book)["NPV at P80 cost"].startswith("=IF(Lines!$K$4=0,")


def test_formula_for_a_scenario_with_cost_is_unchanged(tmp_path):
    model = CostModel.model_validate(base_model())
    book = load_workbook(xlsx_export.export(model, tmp_path / "m1.xlsx", "with_revenue"))
    assert summary_of(book)["NPV at P80 cost"] == (
        "=SUMPRODUCT(Monthly!$C$7:$N$7,Monthly!$C$9:$N$9)"
        "-SUMPRODUCT(Monthly!$C$6:$N$6,Monthly!$C$9:$N$9)*Lines!$K$8/Lines!$K$6"
    )


# --- default scenario -----------------------------------------------------------------


def test_default_scenario_was_an_implicit_base_the_model_does_not_define(tmp_path, capsys):
    # M1 defines with_revenue, no_revenue and stop4, and nothing called `base`. Without
    # --scenario the export used to write a scenario called "base" that is none of them.
    path = tmp_path / "m1.yaml"
    path.write_text(yaml.safe_dump(base_model()), encoding="utf-8")
    target = tmp_path / "m1.xlsx"
    assert xlsx_export.main([str(path), str(target)]) == 0
    out = capsys.readouterr().out
    assert "(scenario with_revenue)" in out
    assert ("note: no scenario is called 'base'; exported the first scenario, 'with_revenue' "
            "(others: no_revenue, stop4). Use --scenario to choose.") in out
    book = load_workbook(target)
    assert inputs_of(book)["Scenario"][1] == "with_revenue"
    assert "exported the first scenario, 'with_revenue'" in inputs_of(book)["Scenario choice"][1]
    assert book["Summary"].cell(14, 1).value == "Scenario"
    assert book["Summary"].cell(14, 2).value.startswith("with_revenue (no scenario is called")


def test_default_scenario_failed_on_a_model_with_choices(tmp_path, capsys):
    # program.yaml has choice groups and no `base`: the default used to end in
    # "error: 'base'".
    cost = ROOT / "examples" / "kestrel" / "costs" / "program.yaml"
    target = tmp_path / "program.xlsx"
    assert xlsx_export.main([str(cost), str(target)]) == 0
    assert "exported the first scenario, 'self_inhouse_sponsor'" in capsys.readouterr().out
    assert inputs_of(load_workbook(target))["Scenario"][1] == "self_inhouse_sponsor"


def test_base_is_still_the_default_when_the_model_defines_it_or_has_no_scenarios(tmp_path, capsys):
    data = base_model()
    data["scenarios"].append({"id": "base"})
    assert xlsx_export.default_scenario_id(CostModel.model_validate(data)) == ("base", None)
    data = base_model()
    del data["scenarios"]
    model = CostModel.model_validate(data)
    assert xlsx_export.default_scenario_id(model) == ("base", None)
    book = load_workbook(xlsx_export.export(model, tmp_path / "base.xlsx"))
    assert inputs_of(book)["Scenario"][1] == "base"
    assert "Scenario choice" not in inputs_of(book)
    # A scenario asked for by name is exported without a note.
    path = tmp_path / "m1.yaml"
    path.write_text(yaml.safe_dump(base_model()), encoding="utf-8")
    assert xlsx_export.main([str(path), str(tmp_path / "s.xlsx"), "--scenario", "stop4"]) == 0
    out = capsys.readouterr().out
    assert "(scenario stop4)" in out and "note:" not in out


def test_unknown_scenario_error_names_the_scenario(tmp_path, capsys):
    cost = ROOT / "examples" / "quickstart" / "costs" / "A.yaml"
    assert xlsx_export.main([str(cost), str(tmp_path / "a.xlsx"), "--scenario", "nope"]) == 1
    assert "scenario 'nope' is not defined in the cost model" in capsys.readouterr().err


# --- cells no formula reads -------------------------------------------------------------


def test_cells_that_no_formula_reads_were_not_labelled(tmp_path):
    model = CostModel.model_validate(base_model(rate=0.10))
    book = load_workbook(xlsx_export.export(model, tmp_path / "m1.xlsx", "with_revenue"))
    inputs = book["Inputs"]
    assert inputs["D1"].value == "Use"
    # B2 discount rate, B3 z, B7 and B8 class edges are read by formulas.
    for cell in ("D2", "D3", "D7", "D8"):
        assert inputs[cell].value == "live input: formulas read this cell"
    # B4 horizon, B5 authorization month, B6 estimate class are read by none.
    assert [inputs[f"A{row}"].value for row in (4, 5, 6)] == [
        "Horizon (months)", "Authorization month", "Estimate class"]
    for cell in ("D4", "D5", "D6"):
        assert inputs[cell].value.startswith("for reference only: no formula reads this cell")
    assert book["Revenue"]["E1"].value == "start month (for reference only)"
    note = book["Summary"].cell(13, 2).value
    assert book["Summary"].cell(13, 1).value == "Note"
    assert "Cells marked 'for reference only'" in note
    assert "change the YAML and export again" in note


def test_no_formula_in_the_workbook_reads_a_cell_labelled_for_reference_only(tmp_path):
    """The label is a claim about the workbook, so check it: no formula on any sheet
    refers to Inputs B4, B5 or B6, or to the Revenue start-month column E."""
    model = CostModel.model_validate(base_model(rate=0.10))
    book = load_workbook(xlsx_export.export(model, tmp_path / "m1.xlsx", "with_revenue"))
    formulas = [
        cell.value
        for sheet in book.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if isinstance(cell.value, str) and cell.value.startswith("=")
    ]
    assert len(formulas) > 50
    for reference in ("Inputs!$B$4", "Inputs!$B$5", "Inputs!$B$6", "Revenue!$E"):
        assert not [f for f in formulas if reference in f], reference
    # and the cells labelled live are read
    for reference in ("Inputs!$B$2", "Inputs!$B$3", "Inputs!$B$7", "Inputs!$B$8"):
        assert [f for f in formulas if reference in f], reference
