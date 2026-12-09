"""xlsx export: inputs are values, everything derived is a live formula."""

from openpyxl import load_workbook

from schemas import CostModel
from scripts import xlsx_export
from test_cost_engine import base_model


def workbook(tmp_path, scenario="with_revenue"):
    model = CostModel.model_validate(base_model(rate=0.10))
    path = xlsx_export.export(model, tmp_path / "out" / "cost_model.xlsx", scenario)
    return load_workbook(path)          # formulas are kept as strings


def test_sheets(tmp_path):
    assert workbook(tmp_path).sheetnames == ["Summary", "Inputs", "Lines", "Revenue", "Monthly"]


def test_inputs_are_values(tmp_path):
    inputs = workbook(tmp_path)["Inputs"]
    assert inputs["A2"].value == "Discount rate (annual)"
    assert inputs["B2"].value == 0.10
    assert inputs["C2"].value == "assumption:DR"
    assert round(inputs["B3"].value, 6) == 0.841621
    assert inputs["B5"].value == 7
    assert (inputs["B7"].value, inputs["B8"].value) == (-0.30, 0.50)
    assert inputs["C7"].value == "verified"


def test_line_rows_hold_inputs_and_pert_formulas(tmp_path):
    lines = workbook(tmp_path)["Lines"]
    assert [lines.cell(2, c).value for c in range(1, 9)] == [
        "L1", "readiness", "one_time", "anchor:gsa-calc", 60, 100, 200, 2,
    ]
    assert lines["I2"].value == "=(E2+4*F2+G2)/6"
    assert lines["J2"].value == "=(G2-E2)/6"
    assert lines["K2"].value == "=I2*H2"
    assert lines["H3"].value == 9.5                      # L2 units, as in the engine tests
    # totals: three lines occupy rows 2..4, totals start two rows below
    assert lines["A6"].value == "Cost P50" and lines["K6"].value == "=SUM(K2:K4)"
    assert lines["K7"].value == "=SQRT(SUM(M2:M4))"
    assert lines["K8"].value == "=K6+Inputs!$B$3*K7"


def test_monthly_rows_are_formulas(tmp_path):
    monthly = workbook(tmp_path)["Monthly"]
    assert monthly["C2"].value == "=Lines!$I$2*2.0"      # L1, month 1, quantity 2
    assert monthly["D2"].value == 0                      # L1, month 2
    assert monthly["E3"].value == "=Lines!$I$3*0.5"      # L2, month 3, half ramp
    assert monthly["F3"].value == "=Lines!$I$3*1.0"
    # revenue row 5: nothing before authorization month 7, then acv/12 * p * ramp
    assert monthly["H5"].value == 0                      # month 6
    assert monthly["I5"].value == "=Revenue!$C$2/12*Revenue!$D$2*0.5"   # month 7
    assert (monthly["A6"].value, monthly["C6"].value) == ("Cost P50", "=SUM(C2:C4)")
    assert (monthly["A7"].value, monthly["C7"].value) == ("Revenue", "=SUM(C5:C5)")
    assert monthly["C8"].value == "=C7-C6"
    assert monthly["C9"].value == "=(1+Inputs!$B$2)^(-1/12)"
    assert monthly["N9"].value == "=(1+Inputs!$B$2)^(-12/12)"


def test_summary_is_all_formulas(tmp_path):
    summary = workbook(tmp_path)["Summary"]
    values = {summary.cell(r, 1).value: summary.cell(r, 2).value for r in range(2, 11)}
    assert values["Cost P50"] == "=Lines!$K$6"
    assert values["Cost P80"] == "=Lines!$K$8"
    assert values["NPV at P50 cost"] == (
        "=SUMPRODUCT(Monthly!$C$7:$N$7,Monthly!$C$9:$N$9)"
        "-SUMPRODUCT(Monthly!$C$6:$N$6,Monthly!$C$9:$N$9)"
    )
    assert values["NPV at P80 cost"].endswith("*Lines!$K$8/Lines!$K$6")
    assert all(isinstance(v, str) and v.startswith("=") for v in values.values())


def test_scenario_without_revenue(tmp_path):
    book = workbook(tmp_path, "no_revenue")
    assert book["Revenue"].max_row == 1
    monthly = book["Monthly"]
    assert monthly["A6"].value == "Revenue" and monthly["C6"].value == 0


def test_cli(tmp_path, capsys):
    import pathlib

    cost = pathlib.Path(__file__).resolve().parent.parent / "examples" / "quickstart" / "costs" / "A.yaml"
    target = tmp_path / "a.xlsx"
    assert xlsx_export.main([str(cost), str(target), "--scenario", "npv_if_U1"]) == 0
    assert target.is_file()
    assert xlsx_export.main([str(cost), str(target), "--scenario", "nope"]) == 1
