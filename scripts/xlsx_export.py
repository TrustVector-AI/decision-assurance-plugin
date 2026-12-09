"""Export a cost model scenario to cost_model.xlsx with live formulas. No network access.

    uv run python -m scripts.xlsx_export examples/quickstart/costs/A.yaml reports/example/cost_model.xlsx
    uv run python -m scripts.xlsx_export examples/quickstart/costs/A.yaml out.xlsx --scenario npv_if_U1

Inputs (three-point estimates, quantities, rates, revenue terms) are written as
values. Everything derived from them (PERT means, totals, P80, monthly streams,
discount factors, NPV) is written as a formula, so changing an input in the workbook
recalculates the result. The schedule itself (which months a line is charged, and its
ramp) is fixed at export time and appears as the multiplier inside each monthly formula.
Cells that no formula reads (horizon, authorization month, estimate class, revenue
start month) are labelled "for reference only": changing them in the workbook changes
nothing, so change the YAML and export again.

Without --scenario the scenario named `base` is exported; if the model has scenarios
and none is called `base`, the first scenario is exported and the command says which.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from schemas.cost_model import BASE_SCENARIO, CostModel
from schemas.loader import load_cost_model
from scripts.cost_engine import (
    Z80,
    active_lines,
    class_bounds,
    effective_authorization_month,
    line_factors,
    revenue_start_month,
    scenario_revenue_lines,
)

BOLD = Font(bold=True)
FIRST_MONTH_COL = 3  # column C on the Monthly sheet
REFERENCE_ONLY = "for reference only"
REFERENCE_ONLY_USE = (
    f"{REFERENCE_ONLY}: no formula reads this cell; the schedule was fixed at export, "
    "so change the YAML and export again"
)
LIVE_INPUT_USE = "live input: formulas read this cell"


def default_scenario_id(model: CostModel) -> tuple[str, str | None]:
    """(scenario id to export when none is asked for, note to show or None).

    `base` if the model defines it or defines no scenarios at all; otherwise the first
    scenario, with a note naming it. A model with scenarios is never exported as an
    implicit `base` that is not one of them."""
    ids = [scenario.id for scenario in model.scenarios]
    if not ids or BASE_SCENARIO in ids:
        return BASE_SCENARIO, None
    return ids[0], (
        f"no scenario is called '{BASE_SCENARIO}'; exported the first scenario, '{ids[0]}' "
        f"(others: {', '.join(ids[1:]) or 'none'}). Use --scenario to choose."
    )


def _as_text(sheet, last_col: int | None = None) -> None:
    """Keep text from the YAML as text. openpyxl stores any string that starts with "="
    as a formula, so a description, customer name or WBS label written as "=..." would
    run when the workbook is opened. The only formulas in the workbook are the ones
    this module builds, and none sits in the columns given here: every cell in them that
    openpyxl took for a formula is set back to text."""
    for row in sheet.iter_rows(max_col=last_col):
        for cell in row:
            if cell.data_type == "f":
                cell.data_type = "s"


def _header(sheet, values: list[str]) -> None:
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        cell.font = BOLD


def _fmt(number: float) -> str:
    return repr(float(number))


def build_workbook(model: CostModel, scenario_id: str | None = None) -> Workbook:
    default_note = None
    if scenario_id is None:
        scenario_id, default_note = default_scenario_id(model)
    scenario = model.scenario(scenario_id)
    if model.fee_lines or model.unit_economics is not None:
        # The workbook's formulas know cost lines and revenue lines only. A fee that
        # depends on revenue, or revenue counted as contribution, would be left out and
        # the workbook's NPV would differ from the engine's without saying so.
        raise ValueError(
            f"cost model {model.model_id} has a managed_boundary_fee line or a unit_economics "
            "block, which the workbook does not carry: its NPV would not match the engine's. "
            "Use `scripts.cost_engine --json` for this model.")
    horizon = model.horizon_months
    last_col = get_column_letter(FIRST_MONTH_COL + horizon - 1)
    first_col = get_column_letter(FIRST_MONTH_COL)
    bounds = class_bounds(model.estimate_class)
    auth = effective_authorization_month(model, scenario)
    used_lines = active_lines(model, scenario)

    book = Workbook()

    # --- Inputs ---------------------------------------------------------------
    inputs = book.active
    inputs.title = "Inputs"
    _header(inputs, ["Input", "Value", "Basis", "Use"])
    inputs.append(["Discount rate (annual)", model.discount_rate_value,
                   f"assumption:{model.discount_rate}", LIVE_INPUT_USE])        # B2
    inputs.append(["z for P80", Z80, "standard normal, 80th percentile",
                   LIVE_INPUT_USE])                                             # B3
    inputs.append(["Horizon (months)", horizon, "", REFERENCE_ONLY_USE])        # B4
    inputs.append(["Authorization month", auth,
                   f"assumption:{model.authorization_assumption}",
                   REFERENCE_ONLY_USE])                                         # B5
    inputs.append(["Estimate class", model.estimate_class, bounds["source"],
                   REFERENCE_ONLY_USE])                                         # B6
    inputs.append(["Class low edge (wide)", bounds["low_wide"],
                   "verified" if bounds["verified"] else "NOT verified against source text",
                   LIVE_INPUT_USE])
    inputs.append(["Class high edge (wide)", bounds["high_wide"],
                   "verified" if bounds["verified"] else "NOT verified against source text",
                   LIVE_INPUT_USE])
    inputs.append(["Scenario", scenario.id, scenario.description, REFERENCE_ONLY])
    inputs.append(["Model", model.model_id, f"currency {model.currency}", REFERENCE_ONLY])
    if default_note:
        inputs.append(["Scenario choice", default_note, "", REFERENCE_ONLY])

    # --- Lines ----------------------------------------------------------------
    lines = book.create_sheet("Lines")
    _header(lines, ["id", "wbs", "timing", "basis", "low", "likely", "high", "units",
                    "PERT mean", "SD", "total mean", "total SD", "variance"])
    for index, line in enumerate(used_lines):
        row = index + 2
        units = sum(line_factors(line, horizon, scenario.stop_month, auth))
        basis = f"anchor:{line.anchor}" if line.anchor else f"assumption:{line.assumption}"
        lines.append([
            line.id, line.wbs, line.timing, basis, line.low, line.likely, line.high, units,
            f"=(E{row}+4*F{row}+G{row})/6",
            f"=(G{row}-E{row})/6",
            f"=I{row}*H{row}",
            f"=J{row}*H{row}",
            f"=L{row}^2",
        ])
    last_line = len(used_lines) + 1
    total_row = last_line + 2
    lines.cell(total_row, 1, "Cost P50").font = BOLD
    # With no cost line in this scenario the range would run backwards (K2:K1) and
    # take in whatever sits in row 2 of another block: write 0.
    lines.cell(total_row, 11, f"=SUM(K2:K{last_line})" if used_lines else 0)
    lines.cell(total_row + 1, 1, "Sigma").font = BOLD
    lines.cell(total_row + 1, 11, f"=SQRT(SUM(M2:M{last_line}))" if used_lines else 0)
    lines.cell(total_row + 2, 1, "Cost P80").font = BOLD
    lines.cell(total_row + 2, 11, f"=K{total_row}+Inputs!$B$3*K{total_row + 1}")
    p50_ref = f"Lines!$K${total_row}"
    p80_ref = f"Lines!$K${total_row + 2}"

    # --- Revenue --------------------------------------------------------------
    revenue = book.create_sheet("Revenue")
    _header(revenue, ["id", "customer", "acv", "p_stage",
                      f"start month ({REFERENCE_ONLY})", "basis"])
    revenue_lines = scenario_revenue_lines(model, scenario)
    for rev in revenue_lines:
        revenue.append([rev.id, rev.customer, rev.acv, rev.p_stage,
                        revenue_start_month(rev, auth),
                        f"assumption:{rev.assumption}"])

    # --- Monthly --------------------------------------------------------------
    monthly = book.create_sheet("Monthly")
    _header(monthly, ["row", "id"] + [f"m{m}" for m in range(1, horizon + 1)])
    for index, line in enumerate(used_lines):
        factors = line_factors(line, horizon, scenario.stop_month, auth)
        monthly.append(
            ["cost", line.id]
            + [f"=Lines!$I${index + 2}*{_fmt(f)}" if f else 0 for f in factors]
        )
    cost_first, cost_last = 2, len(used_lines) + 1
    last_month = horizon if scenario.stop_month is None else min(horizon, scenario.stop_month)
    for index, rev in enumerate(revenue_lines):
        start = revenue_start_month(rev, auth)
        cells = []
        for month in range(1, horizon + 1):
            if month < start or month > last_month:
                cells.append(0)
                continue
            ramp = rev.ramp[min((month - start) // 12, len(rev.ramp) - 1)]
            cells.append(f"=Revenue!$C${index + 2}/12*Revenue!$D${index + 2}*{_fmt(ramp)}")
        monthly.append(["revenue", rev.id] + cells)
    rev_first = cost_last + 1
    rev_last = cost_last + len(revenue_lines)

    def row_of(label: str, formula_for_col) -> int:
        monthly.append(
            [label, ""]
            + [formula_for_col(get_column_letter(FIRST_MONTH_COL + i), i + 1) for i in range(horizon)]
        )
        monthly.cell(monthly.max_row, 1).font = BOLD
        return monthly.max_row

    cost_row = row_of(
        "Cost P50",
        (lambda c, m: f"=SUM({c}{cost_first}:{c}{cost_last})") if used_lines else (lambda c, m: 0),
    )
    revenue_row = row_of(
        "Revenue",
        (lambda c, m: f"=SUM({c}{rev_first}:{c}{rev_last})") if revenue_lines else (lambda c, m: 0),
    )
    net_row = row_of("Net P50", lambda c, m: f"={c}{revenue_row}-{c}{cost_row}")
    df_row = row_of("Discount factor", lambda c, m: f"=(1+Inputs!$B$2)^(-{m}/12)")

    def span(row: int) -> str:
        return f"Monthly!${first_col}${row}:${last_col}${row}"

    # --- Summary --------------------------------------------------------------
    summary = book.create_sheet("Summary", 0)
    _header(summary, ["Measure", "Value"])
    pv_cost = f"SUMPRODUCT({span(cost_row)},{span(df_row)})"
    pv_revenue = f"SUMPRODUCT({span(revenue_row)},{span(df_row)})"
    summary.append(["Cost P50", f"={p50_ref}"])
    summary.append(["Cost P80", f"={p80_ref}"])
    summary.append(["Risk-adjusted revenue", f"=SUM({span(revenue_row)})"])
    summary.append(["NPV at P50 cost", f"={pv_revenue}-{pv_cost}"])
    # P80 cost stream = P50 stream * P80 / P50. With a P50 of 0 that division is #DIV/0!,
    # so a scenario that costs nothing at export gets a guarded formula (scale of 1, as
    # in the engine). Other scenarios keep the plain formula.
    p50_is_zero = not any(
        line.high and any(line_factors(line, horizon, scenario.stop_month, auth))
        for line in used_lines
    )
    npv_p80 = f"{pv_revenue}-{pv_cost}*{p80_ref}/{p50_ref}"
    if p50_is_zero:
        npv_p80 = f"IF({p50_ref}=0,{pv_revenue}-{pv_cost},{npv_p80})"
    summary.append(["NPV at P80 cost", f"={npv_p80}"])
    summary.append(["Cost at class low edge", f"={p50_ref}*(1+Inputs!$B$7)"])
    summary.append(["Cost at class high edge", f"={p50_ref}*(1+Inputs!$B$8)"])
    summary.append(["NPV at class low edge", f"={pv_revenue}-{pv_cost}*(1+Inputs!$B$7)"])
    summary.append(["NPV at class high edge", f"={pv_revenue}-{pv_cost}*(1+Inputs!$B$8)"])
    summary.append([])
    summary.append([
        "Note",
        "P80 = P50 + z * sigma, lines treated as independent. "
        + ("" if bounds["verified"] else "Estimate-class ranges are NOT verified against "
           "the source text."),
    ])
    summary.append([
        "Note",
        f"Cells marked '{REFERENCE_ONLY}' (Inputs: horizon, authorization month, estimate "
        "class; Revenue: start month) are read by no formula. The schedule was fixed at "
        "export and sits inside the Monthly formulas as multipliers; Lines 'units' feeds "
        "Cost P50 and P80 but not the monthly stream or NPV. To move a date or a "
        "duration, change the YAML and export again.",
    ])
    summary.append([
        "Scenario",
        f"{scenario.id}" + (f" ({default_note})" if default_note else ""),
    ])
    for line in model.contingent_lines:
        summary.append([
            "Note",
            f"Contingent line {line.id} ({line.wbs}: low {line.low}, likely {line.likely}, high "
            f"{line.high}) is in no formula here: a cost to leave is not part of the base NPV. "
            "The engine reports it and its stress case.",
        ])
    # Text from the YAML stays text. Inputs and Revenue hold no formulas at all; on
    # Lines (id, wbs, timing, basis) and Monthly (row, id) only the label columns do.
    _as_text(inputs)
    _as_text(revenue)
    _as_text(lines, last_col=4)
    _as_text(monthly, last_col=2)
    for sheet in book.worksheets:
        sheet.column_dimensions["A"].width = 26
        sheet.column_dimensions["B"].width = 18
    return book


def export(model: CostModel, path: str | Path, scenario_id: str | None = None) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    build_workbook(model, scenario_id).save(target)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export a cost model to xlsx with live formulas.")
    parser.add_argument("cost_model")
    parser.add_argument("output")
    parser.add_argument(
        "--scenario",
        default=None,
        help=f"scenario id (default: '{BASE_SCENARIO}', or the first scenario if none is "
        "called that)",
    )
    parser.add_argument("--decision", default=None,
                        help="the decision record, when the model names its assumptions or "
                             "uncertainties by id")
    args = parser.parse_args(argv)
    try:
        model = load_cost_model(args.cost_model, args.decision)
        scenario_id, note = (
            (args.scenario, None) if args.scenario else default_scenario_id(model)
        )
        # args.scenario (None when not given) goes to the export so the workbook itself
        # records that the scenario was chosen by default.
        print(f"wrote {export(model, args.output, args.scenario)} (scenario {scenario_id})")
        if note:
            print(f"note: {note}")
    except KeyError as error:
        print(f"error: scenario {error} is not defined in the cost model", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
