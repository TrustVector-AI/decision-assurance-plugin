"""Cost and ROI engine. Pure functions over a CostModel. No network access.

    uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml
    uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml --scenario npv_if_U1 --json
    uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml --monte-carlo
    uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml --json \
        --option-value npv_if_U1 npv_if_not_U1 stop_at_gate --p-favorable 0.30
    uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml --scenario npv_if_U1 --by-year

Method, stated once so every report can repeat it:

* A line's low / likely / high are per unit, per period. Its PERT mean is
  (low + 4 * likely + high) / 6 and its standard deviation is (high - low) / 6.
* A one-time line is charged once, in start_month, times quantity. A recurring line
  is charged every period_months from start_month to end_month (or the horizon),
  times quantity, times a linear ramp of min(1, k / ramp_months) in its k-th month.
* P50 total cost is the sum of PERT means. P80 is P50 + z(0.80) * sigma, where sigma
  combines the line standard deviations as if lines were independent. The monthly
  P80 stream is the P50 stream scaled by P80 / P50.
* Risk-adjusted revenue per month is acv / 12 * p_stage * ramp[year]. Revenue that
  depends on authorization never starts before authorization_month.
* Month m is discounted by (1 + annual rate) ** (m / 12).
* Payback is the month after which cumulative undiscounted net cash stays at or above
  zero (to within one cent) to the end of the horizon. A program that ends the horizon
  cash-negative has no payback month; one that is never cash-negative has none either
  and says so in `payback_note`.
* Break-even customers is discounted cost divided by the average discounted revenue
  of one won customer (p_stage = 1), rounded up.
* Build-versus-buy: a line with `when` is counted only in scenarios whose `choices`
  match it. A choice option can move the authorization month; lines marked
  `after_authorization` and authorization-dependent revenue move with it.
* Staffing: a line's `fte` is counted in every month the line is charged, scaled by
  its ramp. Peak FTE is the largest monthly total.
* Risk: expected cost is the sum of p * PERT(impact) over the risks that apply. It is
  reported next to contingency and is not subtracted from NPV, because contingency
  is already a cost line.
* Cost of delay: NPV is recomputed with authorization slipped by N months; the
  difference divided by N is the cost per month of slip.
* Every result carries a `method` object that states these conventions in plain
  sentences, so a report can repeat them next to the figures.
* Managed-boundary fee: for each 12-month period from the fee line's start_month the
  fee is max(annual_minimum, fixed_annual + revenue_share_pct * revenue of that
  period), spread evenly over the period's months. A last period shorter than 12
  months takes the fixed part and the minimum pro rata. P50 uses the PERT means of
  the fixed part and the share; the fee's standard deviation is a sixth of the
  difference between the fee with both at high and both at low.
* Unit economics: variable cost per tenant per month is the model-call cost summed
  over the providers, plus hosting, plus a per-tenant fee if one is stated. Revenue
  less that share of it is the contribution, and NPV is the present value of
  contribution less the present value of cost. The figures enter at their PERT means
  and are not part of P80; the tornado shows what their ranges do to NPV.
* Exit cost: a contingent line is never in base NPV. It is reported as the cost to
  leave and in a stress case that pays it in its start_month, or in the last month of
  the horizon when it has none.
* Price basis: `price_year` says what year's dollars the amounts are in and
  `rate_basis` whether the discount rate is real or nominal (GAO Cost Estimating Guide,
  OMB Circular A-94). A line's `escalation_rate` multiplies its amount in model year k
  (k = 0 for months 1-12) by (1 + escalation_rate) ** k, in line_factors, so every
  cost path escalates alike. The result reports all three under `price_basis`.
* Break-even ARR between two options: both NPVs are recomputed with revenue replaced
  by a flat annual recurring revenue X, a twelfth of it each month from that option's
  authorization month, and X is found by bisection where the two NPVs are equal.

    uv run python -m scripts.cost_engine costs/A.yaml --break-even costs/B.yaml --decision decision.yaml --json
"""

from __future__ import annotations

import argparse
import copy
import datetime
import json
import math
import os
import random
import sys
from pathlib import Path
from statistics import NormalDist

from schemas import yamlsafe
from schemas.common import is_number
from schemas.cost_model import (
    BASE_SCENARIO,
    EXIT_WBS,
    FEE_WBS,
    WBS_ELEMENTS,
    CostLine,
    CostModel,
    FeeLine,
    RevenueLine,
    Risk,
    Scenario,
)
from schemas.loader import load_cost_model

Z80 = NormalDist().inv_cdf(0.80)
CLASS_TABLE_PATH = Path(__file__).resolve().parent / "estimate_classes.yaml"
DEFAULT_SEED = 20261205
DEFAULT_RUNS = 10_000
TORNADO_TOP = 5
DELAY_MONTHS = (3, 6, 12)

PAYBACK_TOLERANCE = 0.01  # one cent, in the model's currency
PAYBACK_NEVER_NEGATIVE = "never cash-negative"
PAYBACK_NOT_IN_HORIZON = "does not pay back within the horizon"
PAYBACK_STAYS_POSITIVE = "pays back and stays positive"

CONTINGENCY_CONVENTION = (
    "A one-time contingency line is charged in full in its start month, including in a "
    "scenario that stops before the horizon."
)
METHOD = {
    "p50": "P50 cost is the sum of the PERT means of the cost lines, (low + 4 x likely + "
    "high) / 6 per unit.",
    "p80": "P80 cost adds 0.8416 standard deviations to P50, where a line's standard "
    "deviation is (high - low) / 6 and every line is assumed to vary independently of "
    "the others.",
    "bounds": "Low and high are treated as the bounds of each line's range, not as its "
    "10th and 90th percentiles.",
    "shared_basis": "Lines that share an anchor or an assumption are still treated as "
    "independent, which makes the P80 narrower than it would be if they moved together.",
    "p80_split": "One-time, recurring, vendor, labor and contingency cost at P80, and each "
    "month and year at P80, are allocations of the total P80 scenario: the total is shared "
    "out in proportion to their P50 amounts. They are not P80 percentiles of those "
    "categories. Payback month at P80 and NPV at P80 are calculated from that P80 "
    "scenario's cash flow.",
    "discounting": "Cash in month m is divided by (1 + annual rate) ^ (m / 12), so the "
    "first month's cash is discounted by one month.",
    "payback": "Payback is the month after which cumulative undiscounted net cash stays "
    "at or above zero, to within one cent, to the end of the horizon.",
    "break_even": "Break-even customers is discounted cost divided by the average "
    "discounted revenue of one won customer, rounded up; a customer with no revenue "
    "inside the horizon is left out of that average.",
    "contingency": CONTINGENCY_CONVENTION,
    "risk": "Expected risk cost is reported next to contingency and is not subtracted "
    "from NPV; expected delay is reported and is not applied to the authorization month.",
    "escalation": "A cost line's amount in model year k (k = 0 for months 1-12) is "
    "multiplied by (1 + its escalation_rate) ** k; a line with no escalation_rate is held "
    "at the price year's dollars for the whole horizon. FTEs are not escalated. Units and "
    "totals reported per line include the escalation.",
}
WHAT_IF_NOTE = (
    "What-if, for information only; it is not the reported P80. It shows the P80 if the "
    "lines inside each group that shares an anchor or an assumption moved together "
    "(their standard deviations add) while the groups stay independent of each other."
)
MONTE_CARLO_NOTE = (
    "These P50 and P80 figures come from triangular sampling of each line between low "
    "and high. A triangular distribution has a different mean and a wider spread than "
    "the PERT figures above, so they are not comparable with the analytic P50 and P80."
)


# --- three-point estimates ----------------------------------------------------


def pert_mean(low: float, likely: float, high: float) -> float:
    return (low + 4.0 * likely + high) / 6.0


def pert_sd(low: float, high: float) -> float:
    return (high - low) / 6.0


# --- schedules ----------------------------------------------------------------


def line_start_month(line: CostLine, authorization_month: int | None = None) -> int:
    """The calendar month a line starts in. Lines marked after_authorization count
    their start_month from the authorization month (1 = that month itself)."""
    if line.after_authorization:
        if authorization_month is None:
            raise ValueError(f"line {line.id}: after_authorization needs an authorization month")
        return authorization_month + line.start_month - 1
    return line.start_month


def line_ramps(
    line: CostLine,
    horizon_months: int,
    stop_month: int | None = None,
    authorization_month: int | None = None,
) -> list[float]:
    """Share of the line that is active in each month (index 0 = month 1), before quantity.

    One-time: 1 in its month, or 1 / duration in each month of its duration.
    Recurring: the ramp (up to 1) in each month it is charged.
    """
    last = horizon_months if stop_month is None else min(horizon_months, stop_month)
    start = line_start_month(line, authorization_month)
    ramps = [0.0] * horizon_months
    if line.timing == "one_time":
        duration = line.duration_months or 1
        for month in range(start, min(start + duration - 1, last) + 1):
            if month >= 1:
                ramps[month - 1] = 1.0 / duration
        return ramps
    if line.end_month is not None:
        last = min(last, line.end_month)
    for month in range(max(start, 1), last + 1):
        elapsed = month - start
        if elapsed % line.period_months:
            continue
        ramps[month - 1] = min(1.0, (elapsed + 1) / line.ramp_months) if line.ramp_months else 1.0
    return ramps


def line_factors(
    line: CostLine,
    horizon_months: int,
    stop_month: int | None = None,
    authorization_month: int | None = None,
) -> list[float]:
    """Units charged in each month (index 0 = month 1), escalated to that month's model
    year. Cost = unit estimate * factor.

    Escalation: a month in model year k (k = 0 for months 1-12, 1 for months 13-24, ...)
    is multiplied by (1 + escalation_rate) ** k. Every cost path (evaluate, the
    sensitivity NPVs, the tornado, Monte Carlo, the red-flag totals) takes its amounts
    from here, so they all escalate the same way. With escalation_rate 0 the factor is
    exactly quantity * ramp."""
    growth = 1.0 + line.escalation_rate
    return [
        line.quantity * ramp * (growth ** (index // 12) if line.escalation_rate else 1.0)
        for index, ramp in enumerate(
            line_ramps(line, horizon_months, stop_month, authorization_month)
        )
    ]


def line_fte(
    line: CostLine,
    horizon_months: int,
    stop_month: int | None = None,
    authorization_month: int | None = None,
) -> list[float]:
    """FTEs the line occupies in each month. A one-time line with a duration occupies
    its full fte in every month of that duration."""
    if not line.fte:
        return [0.0] * horizon_months
    ramps = line_ramps(line, horizon_months, stop_month, authorization_month)
    if line.timing == "one_time":
        return [line.fte if ramp else 0.0 for ramp in ramps]
    return [line.fte * ramp for ramp in ramps]


# --- build-versus-buy choices ---------------------------------------------------


def applies(when: dict | None, choices: dict[str, str]) -> bool:
    """True if every group named in `when` has one of the listed options chosen."""
    for group_id, picked in (when or {}).items():
        allowed = [picked] if isinstance(picked, str) else picked
        if choices.get(group_id) not in allowed:
            return False
    return True


def active_lines(model: CostModel, scenario: Scenario) -> list[CostLine]:
    return [line for line in model.lines if applies(line.when, scenario.choices)]


def active_risks(model: CostModel, scenario: Scenario) -> list[Risk]:
    return [risk for risk in model.risks if applies(risk.when, scenario.choices)]


def unclamped_authorization_month(
    model: CostModel, scenario: Scenario, shift: int = 0
) -> int | None:
    """The authorization month the inputs imply, before it is held at month 1."""
    if model.authorization_month is None:
        return None
    delta = sum(
        model.choice_option(group_id, option_id).authorization_delta_months
        for group_id, option_id in scenario.choices.items()
    )
    return model.authorization_month + delta + shift


def effective_authorization_month(
    model: CostModel, scenario: Scenario, shift: int = 0
) -> int | None:
    """The model's authorization month, moved by the scenario's choices and any slip.
    Never earlier than month 1; the red-flag checks report a model that asks for less."""
    raw = unclamped_authorization_month(model, scenario, shift)
    return None if raw is None else max(1, raw)


def resolved(model: CostModel, scenario_id: str = BASE_SCENARIO) -> CostModel:
    """The model as one scenario sees it: only the lines and risks that apply, and the
    authorization month its choices imply. Used by the red-flag checks."""
    scenario = model.scenario(scenario_id)
    return model.model_copy(
        update={
            "lines": active_lines(model, scenario),
            "risks": active_risks(model, scenario),
            "authorization_month": effective_authorization_month(model, scenario),
        }
    )


def revenue_start_month(line: RevenueLine, authorization_month: int | None) -> int:
    if line.depends_on_authorization and authorization_month is not None:
        return max(line.earliest_month, authorization_month)
    return line.earliest_month


def revenue_stream(
    line: RevenueLine,
    horizon_months: int,
    authorization_month: int | None,
    stop_month: int | None = None,
    risk_adjusted: bool = True,
) -> list[float]:
    """Revenue per month. With risk_adjusted=False, p_stage is treated as 1 (a won deal)."""
    last = horizon_months if stop_month is None else min(horizon_months, stop_month)
    start = revenue_start_month(line, authorization_month)
    probability = line.p_stage if risk_adjusted else 1.0
    stream = [0.0] * horizon_months
    for month in range(start, last + 1):
        year = (month - start) // 12
        ramp = line.ramp[min(year, len(line.ramp) - 1)]
        stream[month - 1] = line.acv / 12.0 * probability * ramp
    return stream


def scenario_revenue_lines(model: CostModel, scenario: Scenario) -> list[RevenueLine]:
    """The revenue a scenario counts. Where the scenario takes an uncertainty as given,
    revenue whose p_stage is that uncertainty is counted at probability 1 (true) or
    left out (false), so the tree's own probability is not applied a second time."""
    if scenario.revenue == "all":
        counted = list(model.revenue)
    elif scenario.revenue == "none":
        counted = []
    else:
        counted = [r for r in model.revenue if r.id in scenario.revenue]
    if not scenario.given:
        return counted
    lines = []
    for rev in counted:
        outcome = scenario.given.get(rev.p_stage_uncertainty) if rev.p_stage_uncertainty else None
        if outcome is None:
            lines.append(rev)
        elif outcome:
            lines.append(rev.model_copy(update={"p_stage": 1.0}))
    return lines


# --- managed-boundary fee, unit economics, exit cost -----------------------------


def fee_periods(line: FeeLine, horizon_months: int, stop_month: int | None = None) -> list[tuple[int, int]]:
    """The 12-month periods a fee line is charged over, as (first month, last month)."""
    last = min(m for m in (horizon_months, stop_month, line.end_month) if m is not None)
    periods = []
    first = line.start_month
    while first <= last:
        periods.append((first, min(first + 11, last)))
        first += 12
    return periods


def fee_stream(
    line: FeeLine, revenue: list[float], stop_month: int | None, fixed_annual: float, share: float
) -> tuple[list[float], list[dict]]:
    """The fee per month and one row per period. `revenue` is the monthly revenue the
    share applies to; `fixed_annual` and `share` are the values to price it at."""
    horizon = len(revenue)
    stream = [0.0] * horizon
    rows = []
    for first, last in fee_periods(line, horizon, stop_month):
        months = last - first + 1
        part = months / 12.0
        period_revenue = sum(revenue[first - 1:last])
        by_formula = fixed_annual * part + share * period_revenue
        floor = line.annual_minimum * part
        fee = max(floor, by_formula)
        for month in range(first, last + 1):
            stream[month - 1] += fee / months
        rows.append({
            "first_month": first, "last_month": last, "months": months,
            "revenue": period_revenue, "fixed_part": fixed_annual * part,
            "share_part": share * period_revenue, "minimum": floor, "fee": fee,
            "minimum_applies": floor > by_formula,
        })
    return stream, rows


def _triple_mean(triple) -> float:
    return pert_mean(triple.low, triple.likely, triple.high)


def unit_margin(model: CostModel) -> dict | None:
    """Gross margin per tenant per month from the model's unit economics, at PERT
    means. The managed-boundary fee per tenant is the stated figure, or, when it points
    at the fee line, the revenue share alone: the fixed part and the minimum are not
    per-tenant amounts."""
    economics = model.unit_economics
    if economics is None:
        return None
    revenue = economics.revenue_per_tenant_month.mean
    calls = {name: figure.mean for name, figure in economics.model_call_cost_per_tenant_month.items()}
    hosting = economics.hosting_cost_per_tenant_month.mean
    if economics.fee_is_reference:
        fee = _triple_mean(model.fee_lines[0].revenue_share_pct) * revenue
        fee_note = ("revenue share of the managed_boundary_fee line at its PERT mean, times "
                    "revenue per tenant; the fixed part and the annual minimum are not "
                    "per-tenant amounts and are in the cost lines")
    else:
        fee = economics.fee_per_tenant_month
        fee_note = "as stated per tenant per month" if fee else "none"
    variable = sum(calls.values()) + hosting + economics.fee_per_tenant_month
    margin = revenue - sum(calls.values()) - hosting - fee
    return {
        "revenue_per_tenant_month": revenue,
        "model_call_cost_per_tenant_month": calls,
        "model_call_cost_total": sum(calls.values()),
        "hosting_cost_per_tenant_month": hosting,
        "managed_boundary_fee_per_tenant_month": fee,
        "managed_boundary_fee_note": fee_note,
        "gross_margin_per_tenant_month": margin,
        "gross_margin_pct": margin / revenue,
        # What the engine takes out of revenue before NPV. A fee on a line is a cost
        # line, so it is not taken out here as well.
        "variable_cost_per_tenant_month": variable,
        "variable_cost_share_of_revenue": variable / revenue,
        "basis": {
            "revenue_per_tenant_month": economics.basis_of(economics.revenue_per_tenant_month),
            "hosting_cost_per_tenant_month": economics.basis_of(economics.hosting_cost_per_tenant_month),
            **{f"model_call_cost_per_tenant_month.{name}": economics.basis_of(figure)
               for name, figure in economics.model_call_cost_per_tenant_month.items()},
        },
    }


def _variable_share(model: CostModel) -> float:
    margin = unit_margin(model)
    return margin["variable_cost_share_of_revenue"] if margin else 0.0


def _fee_total(line: FeeLine, revenue: list[float], stop_month: int | None, which: str) -> float:
    if which == "mean":
        fixed, share = _triple_mean(line.fixed_annual), _triple_mean(line.revenue_share_pct)
    else:
        fixed, share = getattr(line.fixed_annual, which), getattr(line.revenue_share_pct, which)
    return sum(fee_stream(line, revenue, stop_month, fixed, share)[0])


def flat_arr_revenue(model: CostModel, arr: float, scenario_id: str = BASE_SCENARIO) -> list[float]:
    """Revenue of `arr` a year, a twelfth each month, from the month the option can
    first sell to the end of the horizon. That month is the scenario's authorization
    month, or, in a model without one, the earliest month of its revenue lines. An
    option with no revenue lines sells nothing, so it is given none."""
    scenario = model.scenario(scenario_id)
    start = arr_start_month(model, scenario_id)
    if start is None:
        return [0.0] * model.horizon_months
    last = model.horizon_months if scenario.stop_month is None else min(model.horizon_months, scenario.stop_month)
    return [arr / 12.0 if start <= month <= last else 0.0 for month in range(1, model.horizon_months + 1)]


def arr_start_month(model: CostModel, scenario_id: str = BASE_SCENARIO) -> int | None:
    if not model.revenue:
        return None
    authorized = effective_authorization_month(model, model.scenario(scenario_id))
    return authorized if authorized is not None else min(rev.earliest_month for rev in model.revenue)


# --- discounting ----------------------------------------------------------------


def discount_factor(month: int, annual_rate: float) -> float:
    return (1.0 + annual_rate) ** (-month / 12.0)


def present_value(stream: list[float], annual_rate: float) -> float:
    return sum(value * discount_factor(i + 1, annual_rate) for i, value in enumerate(stream))


def payback_status(net_stream: list[float]) -> tuple[int | None, str]:
    """(payback month, note) for a stream of undiscounted net cash, index 0 = month 1.

    The payback month is the month after the last one in which cumulative net cash is
    below zero by more than one cent, so the cumulative stays at or above zero from
    that month to the end of the horizon. There is no payback month when the horizon
    ends cash-negative, and none when the cumulative is never negative; the note says
    which. Running totals use math.fsum so that round figures such as 100,000 / 12 a
    month add back to exactly 100,000.
    """
    last_negative = None
    for index in range(len(net_stream)):
        if math.fsum(net_stream[: index + 1]) < -PAYBACK_TOLERANCE:
            last_negative = index
    if last_negative is None:
        return None, PAYBACK_NEVER_NEGATIVE
    if last_negative == len(net_stream) - 1:
        return None, PAYBACK_NOT_IN_HORIZON
    return last_negative + 2, PAYBACK_STAYS_POSITIVE


def payback_month(net_stream: list[float]) -> int | None:
    """The month after which cumulative undiscounted net cash stays >= 0 to the end of
    the horizon, or None. See payback_status for the reason behind a None."""
    return payback_status(net_stream)[0]


def break_even_customers(pv_cost: float, pv_revenue_per_won_customer: list[float]) -> int | None:
    """Won customers needed to recover discounted cost, at the average customer's value."""
    values = [v for v in pv_revenue_per_won_customer if v > 0]
    if not values:
        return None
    return math.ceil(pv_cost / (sum(values) / len(values)))


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolation percentile, q in [0, 1]."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile of an empty list")
    position = q * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


# --- estimate classes -----------------------------------------------------------


_CLASS_TABLES: dict[tuple, dict] = {}


def load_class_table(path: str | Path = CLASS_TABLE_PATH) -> dict:
    """The estimate-class table, parsed once per file version. Every class_bounds call
    used to parse the YAML again; the cache is keyed by the file's path, size and
    modification time, so an edited table is read again. Callers get their own copy."""
    stat = os.stat(path)
    key = (str(Path(path).resolve()), stat.st_size, stat.st_mtime_ns)
    if key not in _CLASS_TABLES:
        with open(path, encoding="utf-8") as handle:
            _CLASS_TABLES[key] = yamlsafe.load(handle)
    return copy.deepcopy(_CLASS_TABLES[key])


def class_bounds(estimate_class: int, table: dict | None = None) -> dict:
    """Accuracy range for an estimate class, with the row's own source and status."""
    table = table or load_class_table()
    row = table["classes"][estimate_class]
    return {
        "estimate_class": estimate_class,
        "stage": row["stage"],
        "low_narrow": row["low"][0],
        "low_wide": row["low"][1],
        "high_narrow": row["high"][0],
        "high_wide": row["high"][1],
        "source": row["source"],
        "verified": bool(row.get("verified", False)),
        "registry_id": table.get("registry_id"),
    }


# --- stage-gate option value ----------------------------------------------------


def stage_gate_option_value(
    npv_favorable: float,
    npv_unfavorable: float,
    npv_stop_at_gate: float,
    p_favorable: float,
) -> dict:
    """NPV(fund to the gate, then decide) minus NPV(commit everything now).

    Committing now earns the favourable NPV with probability p and the unfavourable
    NPV otherwise. Funding to the gate lets the decision-maker choose after the gate,
    whichever way it goes: with probability p it earns the better of stopping and the
    favourable NPV, otherwise the better of stopping and the unfavourable NPV. (Stopping
    can beat even the favourable outcome, e.g. when a good result still does not pay
    for the rest of the program; the gate holder would then stop either way.) The
    difference is the value of waiting for the uncertainty to resolve. It is never
    negative here because the model charges nothing for the delay itself; a delay cost
    belongs in the scenarios.
    """
    if not 0.0 <= p_favorable <= 1.0:
        raise ValueError("p_favorable must be between 0 and 1")
    commit_now = p_favorable * npv_favorable + (1.0 - p_favorable) * npv_unfavorable
    best_if_favorable = max(npv_stop_at_gate, npv_favorable)
    best_if_unfavorable = max(npv_stop_at_gate, npv_unfavorable)
    fund_to_gate = p_favorable * best_if_favorable + (1.0 - p_favorable) * best_if_unfavorable
    return {
        "commit_now": commit_now,
        "fund_to_gate": fund_to_gate,
        "option_value": fund_to_gate - commit_now,
        "stop_is_better_if_favorable": npv_stop_at_gate > npv_favorable,
        "stop_is_better_if_unfavorable": npv_stop_at_gate > npv_unfavorable,
    }


# --- the model ------------------------------------------------------------------


def price_basis(model: CostModel, lines: list[CostLine] | None = None) -> dict:
    """What year's dollars the model is in, whether its discount rate is real or
    nominal, and which lines escalate, so a report can state them (GAO Cost Estimating
    Guide; OMB Circular A-94)."""
    lines = model.lines if lines is None else lines
    escalated = {line.id: line.escalation_rate for line in lines if line.escalation_rate}
    if model.rate_basis is None:
        dollars = "not stated"
    elif model.rate_basis == "real":
        dollars = "constant (price-year) dollars, discounted at a real rate"
    else:
        dollars = "then-year (inflated) dollars, discounted at a nominal rate"
    return {
        "price_year": model.price_year,
        "rate_basis": model.rate_basis,
        "dollars": dollars,
        "escalation_by_line": {line.id: line.escalation_rate for line in lines},
        "escalated_lines": escalated,
        "stated": model.price_year is not None and model.rate_basis is not None,
    }


def _line_basis(line: CostLine) -> str:
    return f"anchor:{line.anchor}" if line.anchor else f"assumption:{line.assumption}"


def _add(a: list[float], b: list[float]) -> list[float]:
    return [x + y for x, y in zip(a, b)]


def _scale(stream: list[float], factor: float) -> list[float]:
    return [value * factor for value in stream]


def numeric_range(model: CostModel, assumption_id: str | None) -> tuple[float, float] | None:
    """The [low, high] of an assumption when both ends are numbers, else None."""
    if assumption_id is None:
        return None
    low, high = model.assumption(assumption_id).range
    if is_number(low) and is_number(high):
        return float(low), float(high)
    return None


def _npv_p50(
    model: CostModel,
    scenario: Scenario,
    authorization_month: int | None,
    rate: float,
    p_stage: dict[str, float] | None = None,
) -> float:
    """NPV at P50 cost with one input moved: the authorization month, the discount
    rate, or a revenue line's stage probability. Same arithmetic as evaluate()."""
    horizon = model.horizon_months
    pv_cost = sum(
        pert_mean(line.low, line.likely, line.high)
        * present_value(line_factors(line, horizon, scenario.stop_month, authorization_month), rate)
        for line in active_lines(model, scenario)
    )
    revenue = [0.0] * horizon
    for rev in scenario_revenue_lines(model, scenario):
        won = revenue_stream(
            rev, horizon, authorization_month, scenario.stop_month, risk_adjusted=False
        )
        revenue = _add(revenue, _scale(won, (p_stage or {}).get(rev.id, rev.p_stage)))
    for fee in model.fee_lines:
        charged, _ = fee_stream(fee, revenue, scenario.stop_month,
                                _triple_mean(fee.fixed_annual), _triple_mean(fee.revenue_share_pct))
        pv_cost += present_value(charged, rate)
    return present_value(revenue, rate) * (1.0 - _variable_share(model)) - pv_cost


def assumption_sensitivity(
    model: CostModel, scenario_id: str = BASE_SCENARIO
) -> tuple[list[dict], list[str]]:
    """NPV at P50 cost at each end of the numeric range of the assumptions behind the
    authorization month, the discount rate and each counted revenue line's p_stage.

    Returns (rows sorted by swing, reasons an input could not be swept). The tornado
    covers cost lines only; these are the inputs it leaves out. One input moves at a
    time and everything else stays at its model value.
    """
    scenario = model.scenario(scenario_id)
    rate = model.discount_rate_value
    auth = effective_authorization_month(model, scenario)
    rows: list[dict] = []
    skipped: list[str] = []

    def add(name: str, assumption_id: str, current: float, low: float, high: float,
            npv_low: float, npv_high: float, note: str | None = None) -> None:
        row = {
            "input": name,
            "assumption": assumption_id,
            "owner": model.assumption(assumption_id).owner,
            "current": current,
            "low": low,
            "high": high,
            "npv_at_low": npv_low,
            "npv_at_high": npv_high,
            "swing": abs(npv_low - npv_high),
        }
        if note:
            row["note"] = note
        rows.append(row)

    if model.authorization_month is not None and model.authorization_assumption is not None:
        bounds = numeric_range(model, model.authorization_assumption)
        if bounds is None:
            skipped.append(
                f"authorization_month: assumption {model.authorization_assumption} has "
                "no numeric range"
            )
        elif not (bounds[0].is_integer() and bounds[1].is_integer()):
            skipped.append(
                f"authorization_month: the range of assumption "
                f"{model.authorization_assumption} is not in whole months"
            )
        else:
            low, high = int(bounds[0]), int(bounds[1])
            base = model.authorization_month
            add(
                "authorization_month", model.authorization_assumption, base, low, high,
                _npv_p50(model, scenario,
                         effective_authorization_month(model, scenario, low - base), rate),
                _npv_p50(model, scenario,
                         effective_authorization_month(model, scenario, high - base), rate),
                note="The range is applied to the model's authorization_month; a choice "
                "that moves authorization still moves it by the same number of months."
                if scenario.choices else None,
            )

    for group_id, option_id in scenario.choices.items():
        option = model.choice_option(group_id, option_id)
        delta = option.authorization_delta_months
        if not delta or model.authorization_month is None:
            continue
        name = f"authorization_delta:{group_id}={option_id}"
        bounds = numeric_range(model, option.assumption)
        if bounds is None:
            skipped.append(f"{name}: assumption {option.assumption} has no numeric range")
        elif not (bounds[0].is_integer() and bounds[1].is_integer()):
            skipped.append(
                f"{name}: the range of assumption {option.assumption} is not in whole months"
            )
        else:
            low, high = int(bounds[0]), int(bounds[1])
            add(
                name, option.assumption, delta, low, high,
                _npv_p50(model, scenario,
                         effective_authorization_month(model, scenario, low - delta), rate),
                _npv_p50(model, scenario,
                         effective_authorization_month(model, scenario, high - delta), rate),
            )

    bounds = numeric_range(model, model.discount_rate)
    if bounds is None:
        skipped.append(f"discount_rate: assumption {model.discount_rate} has no numeric range")
    elif not (0 <= bounds[0] <= bounds[1] < 1):
        skipped.append(
            f"discount_rate: the range of assumption {model.discount_rate} is not a rate "
            "between 0 and 1"
        )
    else:
        add("discount_rate", model.discount_rate, rate, bounds[0], bounds[1],
            _npv_p50(model, scenario, auth, bounds[0]),
            _npv_p50(model, scenario, auth, bounds[1]))

    for rev in scenario_revenue_lines(model, scenario):
        bounds = numeric_range(model, rev.assumption)
        name = f"p_stage:{rev.id}"
        if bounds is None:
            skipped.append(f"{name}: assumption {rev.assumption} has no numeric range")
        elif not (0 <= bounds[0] <= bounds[1] <= 1):
            skipped.append(
                f"{name}: the range of assumption {rev.assumption} is not a probability"
            )
        elif rev.p_stage_uncertainty in scenario.given:
            skipped.append(
                f"{name}: this scenario takes uncertainty {rev.p_stage_uncertainty} as settled, "
                "so the revenue is counted in full and there is no stage probability to sweep"
            )
        else:
            add(name, rev.assumption, rev.p_stage, bounds[0], bounds[1],
                _npv_p50(model, scenario, auth, rate, {rev.id: bounds[0]}),
                _npv_p50(model, scenario, auth, rate, {rev.id: bounds[1]}))

    rows.sort(key=lambda row: (-row["swing"], row["input"]))
    return rows, skipped


def _by_year(streams: dict[str, list[float]], wbs_streams: dict[str, dict[str, list[float]]],
             p80_scale: float) -> list[dict]:
    """Totals for each 12-month year of the horizon. P80 figures are the P50 figures
    scaled by P80 / P50, like the monthly P80 stream."""
    horizon = len(streams["cost_p50"])
    rows = []
    for first in range(0, horizon, 12):
        span = slice(first, first + 12)
        one_time = sum(streams["one_time_p50"][span])
        recurring = sum(streams["recurring_p50"][span])
        by_wbs = {}
        for element, parts in wbs_streams.items():
            once, again = sum(parts["one_time"][span]), sum(parts["recurring"][span])
            if once or again:
                by_wbs[element] = {
                    "one_time_p50": once, "recurring_p50": again, "cost_p50": once + again,
                }
        rows.append(
            {
                "year": first // 12 + 1,
                "first_month": first + 1,
                "last_month": min(first + 12, horizon),
                "cost_p50": sum(streams["cost_p50"][span]),
                "cost_p80": sum(streams["cost_p80"][span]),
                "one_time_p50": one_time,
                "recurring_p50": recurring,
                "one_time_p80": one_time * p80_scale,
                "recurring_p80": recurring * p80_scale,
                "revenue": sum(streams["revenue"][span]),
                "net_p50": sum(streams["net_p50"][span]),
                "net_p80": sum(streams["net_p80"][span]),
                "fte_months": sum(streams["fte"][span]),
                "by_wbs": by_wbs,
            }
        )
        if "variable_cost" in streams:
            # With unit economics net is contribution less cost, so the row needs the
            # variable cost to add up: revenue - variable cost - cost = net.
            rows[-1]["variable_cost"] = sum(streams["variable_cost"][span])
            rows[-1]["contribution"] = sum(streams["contribution"][span])
    return rows


def evaluate(
    model: CostModel,
    scenario_id: str = BASE_SCENARIO,
    monte_carlo: bool = False,
    runs: int = DEFAULT_RUNS,
    seed: int = DEFAULT_SEED,
    class_table: dict | None = None,
    authorization_shift: int = 0,
    extras: bool = True,
    revenue_override: list[float] | None = None,
) -> dict:
    """Evaluate one scenario of a cost model. Returns a JSON-serialisable dict.

    With extras=False the keys that need further evaluations (delay_sensitivity and
    assumption_sensitivity) are left as empty lists; delay_sensitivity() itself uses
    that to avoid calling itself. `revenue_override` replaces the model's revenue with
    a given monthly stream (used by the break-even solver)."""
    scenario = model.scenario(scenario_id)
    horizon = model.horizon_months
    rate = model.discount_rate_value
    auth = effective_authorization_month(model, scenario, authorization_shift)
    zeros = [0.0] * horizon

    lines = []
    cost_p50, one_time, recurring, fte_monthly = zeros, zeros, zeros, zeros
    fte_by_wbs = {element: 0.0 for element in WBS_ELEMENTS}
    wbs_streams = {
        element: {"one_time": zeros, "recurring": zeros} for element in WBS_ELEMENTS
    }
    basis_groups: dict[str, list[tuple[str, float]]] = {}
    variance = vendor_total = labor_total = 0.0
    used_lines = active_lines(model, scenario)
    for line in used_lines:
        factors = line_factors(line, horizon, scenario.stop_month, auth)
        fte = line_fte(line, horizon, scenario.stop_month, auth)
        units = sum(factors)
        mean = pert_mean(line.low, line.likely, line.high)
        sd = pert_sd(line.low, line.high)
        stream = _scale(factors, mean)
        cost_p50 = _add(cost_p50, stream)
        fte_monthly = _add(fte_monthly, fte)
        fte_by_wbs[line.wbs] += sum(fte)
        if line.timing == "one_time":
            one_time = _add(one_time, stream)
        else:
            recurring = _add(recurring, stream)
        part = wbs_streams[line.wbs]
        part[line.timing] = _add(part[line.timing], stream)
        basis_groups.setdefault(_line_basis(line), []).append((line.id, sd * units))
        variance += (sd * units) ** 2
        if line.vendor:
            vendor_total += mean * units
        if line.fte:
            labor_total += mean * units
        lines.append(
            {
                "id": line.id,
                "wbs": line.wbs,
                "timing": line.timing,
                "basis": _line_basis(line),
                "vendor": line.vendor,
                "fte": line.fte,
                "pert_mean": mean,
                "pert_sd": sd,
                "units": units,
                "total_mean": mean * units,
                "total_sd": sd * units,
                "pv_units": present_value(factors, rate),
                "escalation_rate": line.escalation_rate,
            }
        )

    # Revenue comes before the totals because a managed-boundary fee depends on it.
    revenue_lines = scenario_revenue_lines(model, scenario) if revenue_override is None else []
    revenue = zeros
    won_values = []
    for rev in revenue_lines:
        revenue = _add(revenue, revenue_stream(rev, horizon, auth, scenario.stop_month))
        won = revenue_stream(rev, horizon, auth, scenario.stop_month, risk_adjusted=False)
        won_values.append(present_value(won, rate))
    if revenue_override is not None:
        if len(revenue_override) != horizon:
            raise ValueError("revenue_override needs one value per month of the horizon")
        revenue = list(revenue_override)
    margin = unit_margin(model)
    variable_share = margin["variable_cost_share_of_revenue"] if margin else 0.0
    variable_cost = _scale(revenue, variable_share)
    contribution = [r - v for r, v in zip(revenue, variable_cost)]
    won_values = [value * (1.0 - variable_share) for value in won_values]

    fee_report = None
    fee_streams: dict[str, list[float]] = {}
    for fee in model.fee_lines:
        fixed_mean, share_mean = _triple_mean(fee.fixed_annual), _triple_mean(fee.revenue_share_pct)
        stream, periods = fee_stream(fee, revenue, scenario.stop_month, fixed_mean, share_mean)
        total_low = _fee_total(fee, revenue, scenario.stop_month, "low")
        total_high = _fee_total(fee, revenue, scenario.stop_month, "high")
        fee_sd = (total_high - total_low) / 6.0
        cost_p50 = _add(cost_p50, stream)
        recurring = _add(recurring, stream)
        wbs_streams.setdefault(FEE_WBS, {"one_time": zeros, "recurring": zeros})
        wbs_streams[FEE_WBS]["recurring"] = _add(wbs_streams[FEE_WBS]["recurring"], stream)
        basis = f"anchor:{fee.anchor}" if fee.anchor else f"assumption:{fee.assumption}"
        basis_groups.setdefault(basis, []).append((fee.id, fee_sd))
        variance += fee_sd ** 2
        if fee.vendor:
            vendor_total += sum(stream)
        fee_streams[fee.id] = stream
        fee_report = {
            "line": fee.id,
            "basis": basis,
            "vendor": fee.vendor,
            "fixed_annual": {**fee.fixed_annual.model_dump(), "mean": fixed_mean},
            "revenue_share_pct": {**fee.revenue_share_pct.model_dump(), "mean": share_mean},
            "annual_minimum": fee.annual_minimum,
            "start_month": fee.start_month,
            "periods": periods,
            "total_p50": sum(stream),
            "total_at_low": total_low,
            "total_at_high": total_high,
            "sd": fee_sd,
            "pv_p50": present_value(stream, rate),
            "formula": "fee per 12-month period = max(annual_minimum, fixed_annual + "
                       "revenue_share_pct x revenue of the period)",
        }

    total_p50 = sum(cost_p50)
    sigma = math.sqrt(variance)
    total_p80 = total_p50 + Z80 * sigma
    p80_scale = total_p80 / total_p50 if total_p50 else 1.0
    cost_p80 = _scale(cost_p50, p80_scale)

    # What-if only: lines that share an anchor or an assumption move together.
    sigma_together = math.sqrt(
        sum(sum(sd for _, sd in members) ** 2 for members in basis_groups.values())
    )
    p80_together = total_p50 + Z80 * sigma_together
    shared_groups = [
        {
            "basis": basis,
            "lines": [line_id for line_id, _ in members],
            "sigma_if_independent": math.sqrt(sum(sd**2 for _, sd in members)),
            "sigma_if_together": sum(sd for _, sd in members),
        }
        for basis, members in basis_groups.items()
        if len(members) > 1
    ]

    # From here on "pv_revenue" is the present value of contribution: revenue less the
    # variable cost of serving it. Without unit economics the two are the same.
    pv_revenue = present_value(contribution, rate)
    pv_cost_p50 = present_value(cost_p50, rate)
    pv_cost_p80 = pv_cost_p50 * p80_scale
    net_p50 = [r - c for r, c in zip(contribution, cost_p50)]
    net_p80 = [r - c for r, c in zip(contribution, cost_p80)]

    by_wbs = {element: 0.0 for element in WBS_ELEMENTS}
    for item in lines:
        by_wbs[item["wbs"]] += item["total_mean"]
    if fee_report:
        by_wbs[FEE_WBS] = fee_report["total_p50"]

    bounds = class_bounds(model.estimate_class, class_table)
    class_range = dict(bounds)
    for edge in ("low_wide", "low_narrow", "high_narrow", "high_wide"):
        factor = 1.0 + bounds[edge]
        class_range[f"cost_{edge}"] = total_p50 * factor
        class_range[f"npv_{edge}"] = pv_revenue - pv_cost_p50 * factor

    tornado = []
    for item, line in zip(lines, used_lines):
        # Moving one line from its PERT mean to low or high moves NPV by the change in
        # that line's unit cost times its discounted units.
        npv_at_low = (pv_revenue - pv_cost_p50) + (item["pert_mean"] - line.low) * item["pv_units"]
        npv_at_high = (pv_revenue - pv_cost_p50) - (line.high - item["pert_mean"]) * item["pv_units"]
        tornado.append(
            {
                "id": line.id,
                "wbs": line.wbs,
                "npv_at_low": npv_at_low,
                "npv_at_high": npv_at_high,
                "swing": npv_at_low - npv_at_high,
                # A reserve is not a driver; a report can leave these rows out.
                "is_contingency": line.wbs == "contingency",
            }
        )
    # Inputs that are not low / likely / high cost lines but that P12 asks the tornado to
    # show: the fee's revenue share and fixed part, and the per-tenant variable costs.
    special = []
    base_npv = pv_revenue - pv_cost_p50
    for fee in model.fee_lines:
        fixed_mean, share_mean = _triple_mean(fee.fixed_annual), _triple_mean(fee.revenue_share_pct)
        base_fee = present_value(fee_streams[fee.id], rate)
        for name, low, high in (
            ("revenue_share_pct", (fixed_mean, fee.revenue_share_pct.low), (fixed_mean, fee.revenue_share_pct.high)),
            ("fixed_annual", (fee.fixed_annual.low, share_mean), (fee.fixed_annual.high, share_mean)),
        ):
            at_low = base_npv + base_fee - present_value(
                fee_stream(fee, revenue, scenario.stop_month, *low)[0], rate)
            at_high = base_npv + base_fee - present_value(
                fee_stream(fee, revenue, scenario.stop_month, *high)[0], rate)
            special.append({"id": f"{fee.id}:{name}", "wbs": FEE_WBS, "input": name,
                            "npv_at_low": at_low, "npv_at_high": at_high,
                            "swing": at_low - at_high, "is_contingency": False})
    if model.unit_economics is not None:
        per_tenant = margin["revenue_per_tenant_month"]
        pv_gross = present_value(revenue, rate)
        figures = [(f"model_call_cost:{name}", figure)
                   for name, figure in model.unit_economics.model_call_cost_per_tenant_month.items()]
        figures.append(("hosting_cost_per_tenant", model.unit_economics.hosting_cost_per_tenant_month))
        for name, figure in figures:
            at_low = base_npv + (figure.mean - figure.low) / per_tenant * pv_gross
            at_high = base_npv - (figure.high - figure.mean) / per_tenant * pv_gross
            special.append({"id": name, "wbs": "unit_economics", "input": name,
                            "npv_at_low": at_low, "npv_at_high": at_high,
                            "swing": at_low - at_high, "is_contingency": False,
                            "has_range": figure.has_range})
    tornado += special
    tornado.sort(key=lambda row: (-row["swing"], row["id"]))
    shown = tornado[:TORNADO_TOP]
    # The revenue share and the model-call costs are always shown, whatever their rank.
    shown += [row for row in tornado[TORNADO_TOP:]
              if row.get("input") == "revenue_share_pct" or row["id"].startswith("model_call_cost:")]

    exit_report = None
    if model.contingent_lines:
        rows, pv_mean, pv_p80_extra, sd_squared = [], 0.0, 0.0, 0.0
        for item in model.contingent_lines:
            month = item.start_month or horizon
            mean = pert_mean(item.low, item.likely, item.high) * item.quantity
            sd = pert_sd(item.low, item.high) * item.quantity
            rows.append({
                "id": item.id, "description": item.description,
                "basis": f"anchor:{item.anchor}" if item.anchor else f"assumption:{item.assumption}",
                "low": item.low * item.quantity, "likely": item.likely * item.quantity,
                "high": item.high * item.quantity, "mean": mean, "sd": sd,
                "month_paid_in_stress_case": month,
                "month_is_stated": item.start_month is not None,
            })
            pv_mean += mean * discount_factor(month, rate)
            sd_squared += (sd * discount_factor(month, rate)) ** 2
        pv_p80 = pv_mean + Z80 * math.sqrt(sd_squared)
        # The stress case is one distribution: program cost plus the cost to leave. The
        # program's present-value cost P80 is pv_cost_p50 + Z80 * sd_cost, so sd_cost is
        # recovered from it; the two are combined as independent, so their standard
        # deviations add in quadrature. Adding the two P80s would overstate the P80.
        sd_cost_pv = (pv_cost_p80 - pv_cost_p50) / Z80
        sd_exit_pv = math.sqrt(sd_squared)
        stress_cost_p80 = pv_cost_p50 + pv_mean + Z80 * math.sqrt(sd_cost_pv ** 2 + sd_exit_pv ** 2)
        exit_report = {
            "lines": rows,
            "cost_to_leave_p50": sum(row["mean"] for row in rows),
            "cost_to_leave_low": sum(row["low"] for row in rows),
            "cost_to_leave_high": sum(row["high"] for row in rows),
            "pv_p50": pv_mean,
            "pv_p80": pv_p80,
            "in_base_npv": False,
            "stress_case": {
                "npv_p50": pv_revenue - pv_cost_p50 - pv_mean,
                "npv_p80": pv_revenue - stress_cost_p80,
                "pv_cost_p80": stress_cost_p80,
                "sd_cost_pv": sd_cost_pv,
                "sd_exit_pv": sd_exit_pv,
                "note": "Base NPV less the present value of the cost to leave, paid in the "
                        "month shown for each line (the last month of the horizon where the "
                        "line states none). The P80 treats program cost and the cost to "
                        "leave as one distribution: P80 cost = PV cost P50 + PV exit mean + "
                        "0.8416 x sqrt(sd_cost^2 + sd_exit^2), with the two assumed "
                        "independent. It is not the sum of the two P80s, which would "
                        "overstate it.",
            },
        }

    peak_fte = max(fte_monthly) if fte_monthly else 0.0
    risk_items = [
        {
            "id": risk.id,
            "text": risk.text,
            "p": risk.p,
            "impact_mean": pert_mean(risk.impact_low, risk.impact_likely, risk.impact_high),
            "expected_cost": risk.p
            * pert_mean(risk.impact_low, risk.impact_likely, risk.impact_high),
            "delay_months": risk.delay_months,
            "expected_delay_months": risk.p * risk.delay_months,
            "owner": risk.owner,
            "basis": f"assumption:{risk.assumption}",
        }
        for risk in active_risks(model, scenario)
    ]
    risk_items.sort(key=lambda row: (-row["expected_cost"], row["id"]))
    expected_risk_cost = sum(row["expected_cost"] for row in risk_items)
    contingency = by_wbs["contingency"]

    payback_p50, payback_note_p50 = payback_status(net_p50)
    payback_p80, payback_note_p80 = payback_status(net_p80)
    monthly = {
        "cost_p50": cost_p50,
        "cost_p80": cost_p80,
        "one_time_p50": one_time,
        "recurring_p50": recurring,
        "revenue": revenue,
        "net_p50": net_p50,
        "net_p80": net_p80,
        "fte": fte_monthly,
    }
    if margin:
        monthly["variable_cost"] = variable_cost
        monthly["contribution"] = contribution
    sensitivity, sensitivity_skipped = (
        assumption_sensitivity(model, scenario.id) if extras else ([], [])
    )

    result = {
        "model_id": model.model_id,
        "scenario": scenario.id,
        "description": scenario.description,
        "choices": dict(scenario.choices),
        "currency": model.currency,
        "horizon_months": horizon,
        "stop_month": scenario.stop_month,
        "discount_rate": rate,
        "discount_rate_assumption": model.discount_rate,
        "price_basis": price_basis(model, used_lines),
        "authorization_month": auth,
        "authorization_month_unclamped": unclamped_authorization_month(
            model, scenario, authorization_shift
        ),
        "revenue_counted": {
            "setting": scenario.revenue if isinstance(scenario.revenue, str) else "listed",
            "stated_in_scenario": "revenue" in scenario.model_fields_set,
            "lines": [rev.id for rev in revenue_lines],
        },
        "lines": lines,
        "totals": {
            "cost_p50": total_p50,
            "cost_p80": total_p80,
            "sigma": sigma,
            "one_time_p50": sum(one_time),
            "recurring_p50": sum(recurring),
            "one_time_p80": sum(one_time) * p80_scale,
            "recurring_p80": sum(recurring) * p80_scale,
            "vendor_p50": vendor_total,
            "labor_p50": labor_total,
            # Not a percentile of the element: its share of the total P80, i.e. the
            # P50 figure scaled by total P80 / total P50 (as one-time and recurring are).
            "vendor_share_of_p80": vendor_total * p80_scale,
            "labor_share_of_p80": labor_total * p80_scale,
            "revenue_risk_adjusted": sum(revenue),
            "by_wbs": by_wbs,
            "missing_wbs": [e for e in WBS_ELEMENTS if not any(l.wbs == e for l in used_lines)],
        },
        "monthly": monthly,
        "by_year": _by_year(monthly, wbs_streams, p80_scale),
        "staffing": {
            "peak_fte": peak_fte,
            "peak_month": fte_monthly.index(peak_fte) + 1 if peak_fte else None,
            "fte_months": sum(fte_monthly),
            "steady_state_fte": fte_monthly[-1] if fte_monthly else 0.0,
            "fte_months_by_wbs": {k: v for k, v in fte_by_wbs.items() if v},
        },
        "risk": {
            "items": risk_items,
            "expected_cost": expected_risk_cost,
            "expected_delay_months": sum(row["expected_delay_months"] for row in risk_items),
            "contingency_p50": contingency,
            "contingency_share_of_p80": contingency * p80_scale,
            "contingency_minus_expected_cost": contingency - expected_risk_cost,
            "contingency_share_of_cost": contingency / total_p50 if total_p50 else 0.0,
        },
        "contingency_convention": CONTINGENCY_CONVENTION,
        "npv": {"p50": pv_revenue - pv_cost_p50, "p80": pv_revenue - pv_cost_p80},
        "payback_month": {"p50": payback_p50, "p80": payback_p80},
        "payback_note": {"p50": payback_note_p50, "p80": payback_note_p80},
        "break_even_customers": {
            "p50": break_even_customers(pv_cost_p50, won_values),
            "p80": break_even_customers(pv_cost_p80, won_values),
        },
        "class_range": class_range,
        "tornado": shown,
        "assumption_sensitivity": sensitivity,
        "assumption_sensitivity_not_computed": sensitivity_skipped,
        "delay_sensitivity": (
            delay_sensitivity(model, scenario.id, class_table=class_table)
            if extras and not authorization_shift
            else []
        ),
        "method": {**METHOD, "shared_basis_groups": shared_groups},
        "what_if_shared_basis_moves_together": {
            "what_if": True,
            "note": WHAT_IF_NOTE,
            "sigma": sigma_together,
            "cost_p80": p80_together,
            "npv_p80": pv_revenue
            - pv_cost_p50 * (p80_together / total_p50 if total_p50 else 1.0),
            "groups": shared_groups,
        },
        "monte_carlo": None,
    }
    if revenue_override is not None:
        result["revenue_counted"] = {"setting": "override", "stated_in_scenario": False, "lines": []}
    if margin:
        result["unit_economics"] = {
            **margin,
            "tenants_in_last_month": revenue[-1] / margin["revenue_per_tenant_month"] if revenue else 0.0,
        }
        result["totals"]["variable_cost"] = sum(variable_cost)
        result["totals"]["contribution_risk_adjusted"] = sum(contribution)
        result["method"]["unit_economics"] = (
            "Variable cost per tenant per month (model calls summed over the providers, plus "
            "hosting, plus a per-tenant fee if one is stated) is taken out of revenue in "
            "proportion, at PERT means. NPV, payback and break-even customers are computed "
            "on what is left (contribution). These figures are not part of P80.")
    if fee_report:
        result["managed_boundary_fee"] = fee_report
        result["method"]["managed_boundary_fee"] = (
            "For each 12-month period from the fee line's start month the fee is the larger "
            "of the annual minimum and the fixed part plus the revenue share of that "
            "period's risk-adjusted revenue, spread evenly over the period's months; a "
            "shorter last period takes the fixed part and the minimum pro rata. P50 prices "
            "it at the PERT means of the fixed part and the share. Its standard deviation "
            "is a sixth of the difference between the fee with both at high and both at "
            "low. Taking the larger of two amounts on expected revenue understates the "
            "expected fee when revenue is uncertain.")
    if exit_report:
        result["exit_cost"] = exit_report
        result["method"]["exit_cost"] = (
            "A contingent cost is not in base NPV, in cost at P50 or P80, or in the "
            "contingency comparison. It is reported as the cost to leave and in a stress case.")
    if monte_carlo:
        result["monte_carlo"] = simulate(model, scenario.id, runs=runs, seed=seed)
    return result


def delay_sensitivity(
    model: CostModel,
    scenario_id: str = BASE_SCENARIO,
    months: tuple[int, ...] = DELAY_MONTHS,
    class_table: dict | None = None,
) -> list[dict]:
    """NPV if authorization slips by N months, and the cost per month of slip."""
    if model.authorization_month is None:
        return []
    base = evaluate(model, scenario_id, class_table=class_table, extras=False)
    rows = []
    for slip in months:
        late = evaluate(
            model, scenario_id, class_table=class_table, authorization_shift=slip, extras=False
        )
        loss = base["npv"]["p50"] - late["npv"]["p50"]
        loss_p80 = base["npv"]["p80"] - late["npv"]["p80"]
        rows.append(
            {
                "slip_months": slip,
                "authorization_month": late["authorization_month"],
                "npv_p50": late["npv"]["p50"],
                "npv_p80": late["npv"]["p80"],
                "npv_loss_p50": loss,
                "npv_loss_p80": loss_p80,
                "cost_of_delay_per_month": loss / slip,
                "cost_of_delay_per_month_p80": loss_p80 / slip,
            }
        )
    return rows


def compare(model: CostModel, class_table: dict | None = None) -> list[dict]:
    """One row per scenario: the figures a CFO compares across build-versus-buy choices."""
    ids = [s.id for s in model.scenarios] or [BASE_SCENARIO]
    rows = []
    for scenario_id in ids:
        r = evaluate(model, scenario_id, class_table=class_table)
        delay = [row for row in r["delay_sensitivity"] if row["slip_months"] == 6]
        rows.append(
            {
                "scenario": r["scenario"],
                "description": r["description"],
                "choices": r["choices"],
                "authorization_month": r["authorization_month"],
                "cost_p50": r["totals"]["cost_p50"],
                "cost_p80": r["totals"]["cost_p80"],
                "one_time_p50": r["totals"]["one_time_p50"],
                "recurring_p50": r["totals"]["recurring_p50"],
                "vendor_p50": r["totals"]["vendor_p50"],
                "labor_p50": r["totals"]["labor_p50"],
                "revenue_risk_adjusted": r["totals"]["revenue_risk_adjusted"],
                "npv_p50": r["npv"]["p50"],
                "npv_p80": r["npv"]["p80"],
                "payback_month_p50": r["payback_month"]["p50"],
                "peak_fte": r["staffing"]["peak_fte"],
                "steady_state_fte": r["staffing"]["steady_state_fte"],
                "fte_months": r["staffing"]["fte_months"],
                "expected_risk_cost": r["risk"]["expected_cost"],
                "expected_delay_months": r["risk"]["expected_delay_months"],
                "contingency_p50": r["risk"]["contingency_p50"],
                "cost_of_delay_per_month": delay[0]["cost_of_delay_per_month"] if delay else None,
                "cost_of_delay_per_month_p80": delay[0]["cost_of_delay_per_month_p80"] if delay else None,
                "vendor_share_of_p80": r["totals"]["vendor_share_of_p80"],
                "labor_share_of_p80": r["totals"]["labor_share_of_p80"],
                "contingency_share_of_p80": r["risk"]["contingency_share_of_p80"],
                "one_time_p80": r["totals"]["one_time_p80"],
                "recurring_p80": r["totals"]["recurring_p80"],
                "payback_month_p80": r["payback_month"]["p80"],
                "payback_note_p50": r["payback_note"]["p50"],
                "payback_note_p80": r["payback_note"]["p80"],
                "stop_month": r["stop_month"],
                "revenue_lines_counted": r["revenue_counted"]["lines"],
                "contingency_share_of_cost": r["risk"]["contingency_share_of_cost"],
                "cost_of_delay_per_month_by_slip": {
                    str(row["slip_months"]): row["cost_of_delay_per_month"]
                    for row in r["delay_sensitivity"]
                },
            }
        )
    return rows


def simulate(
    model: CostModel,
    scenario_id: str = BASE_SCENARIO,
    runs: int = DEFAULT_RUNS,
    seed: int = DEFAULT_SEED,
) -> dict:
    """Monte Carlo over line unit costs (triangular), with a fixed seed. Off by default."""
    scenario = model.scenario(scenario_id)
    horizon = model.horizon_months
    rate = model.discount_rate_value
    auth = effective_authorization_month(model, scenario)
    shapes = []
    for line in active_lines(model, scenario):
        factors = line_factors(line, horizon, scenario.stop_month, auth)
        shapes.append((line.low, line.high, line.likely, sum(factors), present_value(factors, rate)))
    revenue = [0.0] * horizon
    for rev in scenario_revenue_lines(model, scenario):
        revenue = _add(revenue, revenue_stream(rev, horizon, auth, scenario.stop_month))
    pv_revenue = present_value(revenue, rate) * (1.0 - _variable_share(model))
    for fee in model.fee_lines:
        # The fee is held at its P50 value in every draw.
        charged, _ = fee_stream(fee, revenue, scenario.stop_month,
                                _triple_mean(fee.fixed_annual), _triple_mean(fee.revenue_share_pct))
        shapes.append((1.0, 1.0, 1.0, sum(charged), present_value(charged, rate)))
    rng = random.Random(seed)
    costs, npvs = [], []
    for _ in range(runs):
        cost = 0.0
        pv_cost = 0.0
        for low, high, likely, units, pv_units in shapes:
            draw = rng.triangular(low, high, likely)
            cost += draw * units
            pv_cost += draw * pv_units
        costs.append(cost)
        npvs.append(pv_revenue - pv_cost)
    return {
        "runs": runs,
        "seed": seed,
        "distribution": "triangular",
        "label": "Monte Carlo, triangular sampling",
        "comparable_with_analytic_p50_p80": False,
        "note": MONTE_CARLO_NOTE,
        "cost_p50": percentile(costs, 0.50),
        "cost_p80": percentile(costs, 0.80),
        # The P80 cost case is the 20th percentile of NPV.
        "npv_p50": percentile(npvs, 0.50),
        "npv_p80": percentile(npvs, 0.20),
    }


# --- break-even between two options -------------------------------------------------

ARR_GRID = 200
ARR_TOLERANCE = 0.01   # currency units of annual revenue


def npv_at_arr(model: CostModel, arr: float, level: str = "p50",
               class_table: dict | None = None) -> float:
    """NPV of the base scenario with revenue replaced by a flat ARR."""
    return evaluate(model, BASE_SCENARIO, class_table=class_table, extras=False,
                    revenue_override=flat_arr_revenue(model, arr))["npv"][level]


def cost_crossover(first: dict, second: dict, level: str) -> dict:
    """The month, and the year, in which the cumulative cost curves of two evaluated
    models cross. Costs only, undiscounted, each at its own forecast revenue."""
    a, b = first["monthly"][f"cost_{level}"], second["monthly"][f"cost_{level}"]
    running_a = running_b = 0.0
    ahead = None                      # which option has spent less so far
    for month, (x, y) in enumerate(zip(a, b), start=1):
        running_a += x
        running_b += y
        gap = running_a - running_b
        if abs(gap) <= PAYBACK_TOLERANCE:
            continue
        cheaper = first["model_id"] if gap < 0 else second["model_id"]
        if ahead is None:
            ahead = cheaper
        elif cheaper != ahead:
            return {"month": month, "year": (month - 1) // 12 + 1,
                    "cheaper_before": ahead, "cheaper_after": cheaper,
                    "note": f"cumulative cost of {cheaper} falls below that of {ahead} "
                            f"in month {month} (year {(month - 1) // 12 + 1})"}
    return {"month": None, "year": None, "cheaper_throughout": ahead,
            "note": "no crossover in horizon"}


def break_even_arr(first: CostModel, second: CostModel, arr_max: float | None = None,
                   class_table: dict | None = None) -> dict:
    """The annual recurring revenue at which the two options have the same NPV, at P50
    and at P80 cost, and where their cumulative cost curves cross.

    Revenue is replaced in both models by a flat ARR of X: X / 12 each month from each
    option's own authorization month to the end of the horizon, with no stage
    probability and no ramp. An option with no revenue lines is given none. Each
    option keeps its own cost lines, fee and unit economics. The search runs from 0 to `arr_max`; left out, that is 100 times the
    larger of the two options' P80 cost with no revenue."""
    if first.horizon_years != second.horizon_years:
        raise ValueError("break-even needs both models to have the same horizon_years")
    if abs(first.discount_rate_value - second.discount_rate_value) > 1e-12:
        raise ValueError("break-even needs both models to use the same discount rate")
    if first.currency != second.currency:
        raise ValueError("break-even needs both models in the same currency")
    for model in (first, second):
        if model.choice_groups:
            raise ValueError(
                f"break-even reads the base scenario; model {model.model_id} has "
                "build-versus-buy choices, so it has none")
    idle = [evaluate(model, class_table=class_table, extras=False,
                     revenue_override=[0.0] * model.horizon_months) for model in (first, second)]
    stated = arr_max is not None
    if arr_max is None:
        arr_max = 100.0 * max(result["totals"]["cost_p80"] for result in idle) or 1_000_000.0
    if arr_max <= 0:
        raise ValueError("arr_max must be above zero")

    def gap(arr: float, level: str) -> float:
        return npv_at_arr(first, arr, level, class_table) - npv_at_arr(second, arr, level, class_table)

    levels = {}
    for level in ("p50", "p80"):
        at_zero, at_max = gap(0.0, level), gap(arr_max, level)
        better_at_zero = first.model_id if at_zero > 0 else second.model_id
        row = {
            "npv_gap_at_zero_arr": at_zero, "npv_gap_at_upper_bound": at_max,
            "higher_npv_at_zero_arr": better_at_zero if at_zero else None,
        }
        # A coarse scan first: the gap is a straight line in pieces, and a scan shows
        # whether it changes sign once, more than once or never.
        step = arr_max / ARR_GRID
        brackets, previous_x, previous = [], 0.0, at_zero
        for index in range(1, ARR_GRID + 1):
            x = step * index
            value = gap(x, level)
            if (previous < 0 <= value) or (previous > 0 >= value) or (previous == 0 and index == 1 and value != 0):
                if previous != 0:
                    brackets.append((previous_x, x, previous, value))
            previous_x, previous = x, value
        if not brackets:
            row.update({
                "arr": None,
                "note": f"no break-even between 0 and {arr_max:,.0f} a year: "
                        + (f"{better_at_zero} has the higher NPV throughout" if at_zero
                           else "the two NPVs are equal at zero revenue"),
            })
        else:
            low, high, f_low, _ = brackets[0]
            while high - low > ARR_TOLERANCE:
                middle = (low + high) / 2.0
                f_middle = gap(middle, level)
                if (f_low < 0) == (f_middle < 0) and f_middle != 0:
                    low, f_low = middle, f_middle
                else:
                    high = middle
            arr = (low + high) / 2.0
            above = first.model_id if gap(min(arr_max, high + step), level) > 0 else second.model_id
            below = second.model_id if above == first.model_id else first.model_id
            row.update({
                "arr": arr,
                "higher_npv_above": above,
                "higher_npv_below": below,
                "npv_at_break_even": npv_at_arr(first, arr, level, class_table),
                "sign_changes_found": len(brackets),
                "note": f"above {arr:,.0f} a year {above} has the higher NPV; below it, {below}"
                        + ("" if len(brackets) == 1 else
                           f". The NPV gap changes sign {len(brackets)} times in the range; "
                           "this is the lowest crossing"),
            })
        levels[level] = row

    forecast = [evaluate(model, class_table=class_table, extras=False) for model in (first, second)]
    return {
        "options": [first.model_id, second.model_id],
        "currency": first.currency,
        "horizon_months": first.horizon_months,
        "discount_rate": first.discount_rate_value,
        "authorization_month": {model.model_id: result["authorization_month"]
                                for model, result in zip((first, second), idle)},
        "revenue_starts_in_month": {model.model_id: arr_start_month(model) for model in (first, second)},
        "bounds": {
            "low": 0.0, "high": arr_max,
            "basis": "given on the command line" if stated else
                     "100 times the larger of the two options' P80 cost with no revenue",
            "tolerance": ARR_TOLERANCE,
        },
        "method": "Revenue in both models is replaced by a flat annual recurring revenue X: "
                  "X / 12 each month from each option's own authorization month to the end "
                  "of the horizon, with no stage probability and no ramp. An option whose "
                  "model has no revenue lines sells nothing and is given none. Each option "
                  "keeps its own costs, fee and unit economics. X is found by bisection where "
                  "the two NPVs are equal, after a scan of the range for a change of sign.",
        "p50": levels["p50"],
        "p80": levels["p80"],
        "cumulative_cost_crossover": {
            "basis": "undiscounted cumulative cost of each option at its own forecast "
                     "revenue, base scenario; costs only",
            "p50": cost_crossover(forecast[0], forecast[1], "p50"),
            "p80": cost_crossover(forecast[0], forecast[1], "p80"),
        },
        "margin_per_tenant": {model.model_id: unit_margin(model) for model in (first, second)},
    }


def render_break_even(found: dict) -> str:
    a, b = found["options"]
    lines = [f"Break-even ARR between {a} and {b} ({found['currency']}, "
             f"{found['horizon_months']} months, discount rate {found['discount_rate']:.2%})",
             f"  Search range: 0 to {found['bounds']['high']:,.0f} a year ({found['bounds']['basis']})"]
    for level in ("p50", "p80"):
        row = found[level]
        value = "none in range" if row["arr"] is None else f"{row['arr']:,.0f} a year"
        lines.append(f"  {level.upper()} cost: {value}; {row['note']}")
    for level in ("p50", "p80"):
        lines.append(f"  Cumulative cost, {level.upper()}: "
                     f"{found['cumulative_cost_crossover'][level]['note']}")
    lines.append("  " + found["method"])
    return "\n".join(lines)


def scenario_npv(model: CostModel, scenario_id: str, level: str = "p50") -> float:
    """NPV of one scenario at 'p50' or 'p80' cost. Used for decision-tree payoffs."""
    if level not in ("p50", "p80"):
        raise ValueError("level must be 'p50' or 'p80'")
    return evaluate(model, scenario_id)["npv"][level]


def option_value_for(
    model: CostModel,
    favorable: str,
    unfavorable: str,
    stop_at_gate: str,
    p_favorable: float,
    level: str = "p50",
) -> dict:
    """Stage-gate option value from three named scenarios of one model."""
    return stage_gate_option_value(
        scenario_npv(model, favorable, level),
        scenario_npv(model, unfavorable, level),
        scenario_npv(model, stop_at_gate, level),
        p_favorable,
    )


def render_by_year(result: dict) -> str:
    """Markdown table of cost, revenue and net cash for each year of the horizon."""
    # With unit economics net is contribution less cost: the variable cost is shown so
    # that each row adds up (revenue - variable cost - cost = net).
    variable = "variable_cost" in result["totals"]
    out = [
        f"Cost by year, model {result['model_id']}, scenario {result['scenario']} "
        f"({result['currency']}, undiscounted). The Cost P80 column is each year's share of "
        "the total P80 scenario (an allocation in proportion to P50), not a P80 of that year."
        + (" Net P50 is revenue less the variable cost of serving it less Cost P50."
           if variable else ""),
        "",
        "| Year | Months | One-time P50 | Recurring P50 | Cost P50 | Cost P80 | Revenue | "
        + ("Variable cost | " if variable else "") + "Net P50 |",
        "| --- | --- | --- | --- | --- | --- | --- | " + ("--- | " if variable else "") + "--- |",
    ]
    for year in result["by_year"]:
        out.append(
            f"| {year['year']} | {year['first_month']}-{year['last_month']} | "
            f"{_money(year['one_time_p50'])} | {_money(year['recurring_p50'])} | "
            f"{_money(year['cost_p50'])} | {_money(year['cost_p80'])} | "
            f"{_money(year['revenue'])} | "
            + (f"{_money(year['variable_cost'])} | " if variable else "")
            + f"{_money(year['net_p50'])} |"
        )
    t = result["totals"]
    out.append(
        f"| Total | 1-{result['horizon_months']} | {_money(t['one_time_p50'])} | "
        f"{_money(t['recurring_p50'])} | {_money(t['cost_p50'])} | {_money(t['cost_p80'])} | "
        f"{_money(t['revenue_risk_adjusted'])} | "
        + (f"{_money(t['variable_cost'])} | " if variable else "")
        + f"{_money(sum(year['net_p50'] for year in result['by_year']))} |"
    )
    return "\n".join(out)


def option_value_report(
    model: CostModel, favorable: str, unfavorable: str, stop_at_gate: str, p_favorable: float
) -> dict:
    """Stage-gate option value at P50 and at P80 cost, with the inputs it was given."""
    for scenario_id in (favorable, unfavorable, stop_at_gate):
        try:
            model.scenario(scenario_id)
        except KeyError:
            raise ValueError(f"scenario '{scenario_id}' is not defined in {model.model_id}") from None
    return {
        "model_id": model.model_id,
        "currency": model.currency,
        "favorable": favorable,
        "unfavorable": unfavorable,
        "stop_at_gate": stop_at_gate,
        "p_favorable": p_favorable,
        "p50": option_value_for(model, favorable, unfavorable, stop_at_gate, p_favorable, "p50"),
        "p80": option_value_for(model, favorable, unfavorable, stop_at_gate, p_favorable, "p80"),
        "method": "Option value = NPV(fund to the gate, then stop or carry on) minus "
        "NPV(commit the full program now). Funding to the gate takes, for each outcome, the "
        "better of stopping at the gate and carrying on: p x max(stop, favourable) + "
        "(1 - p) x max(stop, unfavourable). It assumes the gate settles the uncertainty and "
        "charges nothing for the wait itself.",
    }


def render_option_value(value: dict) -> str:
    out = [
        f"Stage-gate option value, model {value['model_id']} ({value['currency']}), "
        f"p(favourable) = {value['p_favorable']:g}",
        f"  favourable {value['favorable']}, unfavourable {value['unfavorable']}, "
        f"stop at gate {value['stop_at_gate']}",
    ]
    for level in ("p50", "p80"):
        v = value[level]
        out.append(
            f"  At {level.upper()} cost: commit now {_money(v['commit_now'])}, fund to gate "
            f"{_money(v['fund_to_gate'])}, option value {_money(v['option_value'])}"
        )
    out.append(f"  {value['method']}")
    return "\n".join(out)


def month_date(as_of: datetime.date, month: int) -> datetime.date:
    """The calendar date `month` months after as_of (month 1 ends one month after as_of)."""
    index = as_of.month - 1 + month
    year = as_of.year + index // 12
    new_month = index % 12 + 1
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][new_month - 1]
    return datetime.date(year, new_month, min(as_of.day, days))


# --- command line ---------------------------------------------------------------


def _money(value: float) -> str:
    return f"{value:,.0f}"


def _payback_text(month: int | None, note: str) -> str:
    return f"{month} ({note})" if month is not None else f"none ({note})"


def _price_basis_text(basis: dict | None) -> str:
    if not basis:
        return "  Price basis: not stated"
    year = basis["price_year"] if basis["price_year"] is not None else "not stated"
    rate = basis["rate_basis"] or "not stated"
    escalated = basis["escalated_lines"]
    growth = (", ".join(f"{line_id} {value:+.1%}/yr" for line_id, value in escalated.items())
              if escalated else "none")
    return f"  Price basis: price year {year}; rate basis {rate}; escalated lines: {growth}"


def render(result: dict) -> str:
    t = result["totals"]
    c = result["class_range"]
    counted = result["revenue_counted"]
    lines = [
        f"Cost model {result['model_id']}, scenario {result['scenario']} "
        f"({result['currency']}, {result['horizon_months']} months, "
        f"discount rate {result['discount_rate']:.2%} from assumption "
        f"{result['discount_rate_assumption']})",
        _price_basis_text(result.get("price_basis")),
        "",
        f"  Cost P50 {_money(t['cost_p50'])}   P80 {_money(t['cost_p80'])}   "
        f"(one-time {_money(t['one_time_p50'])}, recurring {_money(t['recurring_p50'])})",
        f"  Share of the total P80 (an allocation, not a percentile of each): one-time "
        f"{_money(t['one_time_p80'])}, recurring {_money(t['recurring_p80'])}",
        f"  Risk-adjusted revenue {_money(t['revenue_risk_adjusted'])}   (lines counted: "
        f"{', '.join(counted['lines']) or 'none'}; scenario setting '{counted['setting']}'"
        + ("" if counted["stated_in_scenario"] else ", not stated in the scenario so the default applies")
        + ")",
        f"  NPV P50 {_money(result['npv']['p50'])}   P80 {_money(result['npv']['p80'])}",
        f"  Payback month P50 {_payback_text(result['payback_month']['p50'], result['payback_note']['p50'])}"
        f"   P80 {_payback_text(result['payback_month']['p80'], result['payback_note']['p80'])}",
        f"  Break-even customers P50 {result['break_even_customers']['p50']}   "
        f"P80 {result['break_even_customers']['p80']}",
        f"  Estimate class {c['estimate_class']}: cost {_money(c['cost_low_wide'])} to "
        f"{_money(c['cost_high_wide'])}; NPV {_money(c['npv_high_wide'])} to "
        f"{_money(c['npv_low_wide'])}"
        + ("" if c["verified"] else "  [class ranges not verified against source text]"),
    ]
    if result["choices"]:
        lines.insert(1, "  Choices: " + ", ".join(f"{k}={v}" for k, v in result["choices"].items()))
    st = result["staffing"]
    if st["fte_months"]:
        lines.append(
            f"  Staffing: peak {st['peak_fte']:.1f} FTE (month {st['peak_month']}), "
            f"steady state {st['steady_state_fte']:.1f} FTE, {st['fte_months']:.0f} FTE-months"
        )
    if t["vendor_p50"] or t["labor_p50"]:
        lines.append(f"  Vendor spend P50 {_money(t['vendor_p50'])} (share of total P80 "
                     f"{_money(t['vendor_share_of_p80'])})   Labor P50 {_money(t['labor_p50'])} "
                     f"(share of total P80 {_money(t['labor_share_of_p80'])})")
    rk = result["risk"]
    if rk["items"]:
        lines.append(
            f"  Risk: expected cost {_money(rk['expected_cost'])} against contingency "
            f"P50 {_money(rk['contingency_p50'])} (share of total P80 {_money(rk['contingency_share_of_p80'])}); expected delay {rk['expected_delay_months']:.1f} months"
        )
    if t["missing_wbs"]:
        lines.append(f"  Missing WBS elements: {', '.join(t['missing_wbs'])}")
    if result["stop_month"] is not None:
        lines.append(
            f"  Stops after month {result['stop_month']}; contingency charged "
            f"{_money(rk['contingency_p50'])} ({rk['contingency_share_of_cost']:.1%} of this "
            "scenario's cost)"
        )
    if result["delay_sensitivity"]:
        lines.append(
            "  Cost of each month of authorization slip: "
            + "; ".join(
                f"{row['slip_months']}-month slip {_money(row['cost_of_delay_per_month'])} at P50, "
                f"{_money(row['cost_of_delay_per_month_p80'])} at P80"
                for row in result["delay_sensitivity"]
            )
        )
    fee = result.get("managed_boundary_fee")
    if fee:
        share = fee["revenue_share_pct"]
        lines.append(
            f"  Managed-boundary fee (line {fee['line']}, {fee['basis']}): {_money(fee['total_p50'])} over "
            f"the horizon, in the cost above; fixed {_money(fee['fixed_annual']['mean'])} a year plus "
            f"{share['mean']:.2%} of revenue, annual minimum {_money(fee['annual_minimum'])}")
        for row in fee["periods"]:
            lines.append(
                f"    months {row['first_month']}-{row['last_month']}: revenue {_money(row['revenue'])}, "
                f"fixed {_money(row['fixed_part'])} + share {_money(row['share_part'])} = "
                f"{_money(row['fee'])}" + ("  [the annual minimum applies]" if row["minimum_applies"] else ""))
    economics = result.get("unit_economics")
    if economics:
        calls = ", ".join(f"{name} {_money(value)}"
                          for name, value in economics["model_call_cost_per_tenant_month"].items())
        lines.append(
            f"  Per tenant per month: revenue {_money(economics['revenue_per_tenant_month'])}; model calls "
            f"{_money(economics['model_call_cost_total'])} ({calls}); hosting "
            f"{_money(economics['hosting_cost_per_tenant_month'])}; managed-boundary fee "
            f"{_money(economics['managed_boundary_fee_per_tenant_month'])}; gross margin "
            f"{_money(economics['gross_margin_per_tenant_month'])} ({economics['gross_margin_pct']:.1%})")
        lines.append(
            f"  Contribution (revenue less model-call and hosting cost): "
            f"{_money(t['contribution_risk_adjusted'])} of {_money(t['revenue_risk_adjusted'])}; "
            "NPV counts the contribution")
    leaving = result.get("exit_cost")
    if leaving:
        lines.append(
            f"  Cost to leave (contingent, not in the NPV above): {_money(leaving['cost_to_leave_p50'])} "
            f"({_money(leaving['cost_to_leave_low'])} to {_money(leaving['cost_to_leave_high'])}); "
            f"stress case NPV P50 {_money(leaving['stress_case']['npv_p50'])}   "
            f"P80 {_money(leaving['stress_case']['npv_p80'])}")
    lines.append("")
    extra = fee or economics
    lines.append("  Tornado (" + ("cost lines, fee terms and per-tenant costs" if extra else "cost lines only")
                 + "; NPV swing, low to high):")
    width = max([8] + [len(row["id"]) for row in result["tornado"]])
    for row in result["tornado"]:
        reserve = "  [contingency reserve, not a driver]" if row["is_contingency"] else ""
        lines.append(f"    {row['id']:<{width}} {row['wbs']:<17} {_money(row['swing'])}{reserve}")
    if result["assumption_sensitivity"]:
        lines.append("")
        lines.append("  NPV swing across the range of the assumptions the tornado leaves out:")
        for row in result["assumption_sensitivity"]:
            lines.append(
                f"    {row['input']:<20} {_money(row['swing'])}   "
                f"({row['low']:g} to {row['high']:g}, assumption {row['assumption']}, "
                f"owner {row['owner']})"
            )
    for reason in result["assumption_sensitivity_not_computed"]:
        lines.append(f"    not swept: {reason}")
    method = result["method"]
    lines.append("")
    lines.append("  Method:")
    for key in ("p50", "p80", "bounds", "shared_basis", "contingency"):
        lines.append(f"    {method[key]}")
    what_if = result["what_if_shared_basis_moves_together"]
    for group in method["shared_basis_groups"]:
        lines.append(f"    Lines sharing {group['basis']}: {', '.join(group['lines'])}")
    if method["shared_basis_groups"]:
        lines.append(
            f"    What-if only, not the reported P80: if the lines in each group moved "
            f"together, cost P80 would be {_money(what_if['cost_p80'])}."
        )
    if result["monte_carlo"]:
        m = result["monte_carlo"]
        lines.append("")
        lines.append(
            f"  Monte Carlo, triangular sampling ({m['runs']} runs, seed {m['seed']}): cost P50 "
            f"{_money(m['cost_p50'])}, P80 {_money(m['cost_p80'])}; NPV P50 "
            f"{_money(m['npv_p50'])}, P80 {_money(m['npv_p80'])}"
        )
        lines.append(f"    {m['note']}")
    return "\n".join(lines)


def render_compare(rows: list[dict], currency: str = "USD") -> str:
    """Markdown table comparing scenarios side by side."""

    def fte(value: float) -> str:
        return f"{value:.1f}"

    header = (
        "| Scenario | Choices | Auth. month | Cost P50 | Cost P80 | Vendor P50 / share of total P80 | "
        "Labor P50 / share of total P80 | Peak FTE | Steady FTE | NPV P50 | NPV P80 | "
        "Payback month P50 / P80 | Expected risk cost | Cost of 1 month slip P50 / P80 |"
    )
    out = [f"Amounts in {currency}. Cost, NPV, payback month and slip cost are calculated at "
           "P50 and at P80. Vendor and labor at P80 are their shares of the total P80 scenario "
           "(an allocation), not P80 percentiles of those categories.", "", header,
           "|" + " --- |" * 14]
    for r in rows:
        choices = ", ".join(f"{k}={v}" for k, v in r["choices"].items()) or "n/a"
        if r["cost_of_delay_per_month"] is None:
            slip = "n/a"
        else:
            slip = f"{_money(r['cost_of_delay_per_month'])} / {_money(r['cost_of_delay_per_month_p80'])}"

        def payback(level: str) -> str:
            return str(r[f"payback_month_{level}"] or (
                "never negative" if r.get(f"payback_note_{level}") == PAYBACK_NEVER_NEGATIVE else "none"))

        out.append(
            f"| {r['scenario']} | {choices} | {r['authorization_month'] or 'n/a'} | "
            f"{_money(r['cost_p50'])} | {_money(r['cost_p80'])} | "
            f"{_money(r['vendor_p50'])} / {_money(r['vendor_share_of_p80'])} | "
            f"{_money(r['labor_p50'])} / {_money(r['labor_share_of_p80'])} | "
            f"{fte(r['peak_fte'])} | {fte(r['steady_state_fte'])} | "
            f"{_money(r['npv_p50'])} | {_money(r['npv_p80'])} | "
            f"{payback('p50')} / {payback('p80')} | {_money(r['expected_risk_cost'])} | {slip} |"
        )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate a cost model.")
    parser.add_argument("--compare", action="store_true", help="one row per scenario")
    parser.add_argument("cost_model", help="path to a cost model YAML file")
    parser.add_argument("--scenario", default=None, help="scenario id (default: every scenario)")
    parser.add_argument("--monte-carlo", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--by-year", action="store_true", help="print the cost-by-year table instead"
    )
    parser.add_argument(
        "--option-value",
        nargs=3,
        metavar=("FAVORABLE", "UNFAVORABLE", "STOP_AT_GATE"),
        help="stage-gate option value from three scenario ids; needs --p-favorable",
    )
    parser.add_argument(
        "--decision", default=None,
        help="the decision record this model belongs to; lets the model refer to the "
        "record's assumptions and uncertainties by id",
    )
    parser.add_argument(
        "--break-even", default=None, metavar="OTHER_MODEL",
        help="the ARR at which this model and another have the same NPV",
    )
    parser.add_argument("--arr-max", type=float, default=None,
                        help="upper bound of the break-even search")
    parser.add_argument(
        "--p-favorable",
        type=float,
        default=None,
        help="probability of the favourable outcome, from the decision record's uncertainty",
    )
    args = parser.parse_args(argv)
    if args.option_value and args.p_favorable is None:
        parser.error("--option-value needs --p-favorable (the tool never supplies a probability)")
    try:
        model = load_cost_model(args.cost_model, args.decision)
        if args.break_even:
            found = break_even_arr(model, load_cost_model(args.break_even, args.decision),
                                   arr_max=args.arr_max)
            print(json.dumps(found, indent=2) if args.json else render_break_even(found))
            return 0
        if args.option_value:
            value = option_value_report(model, *args.option_value, args.p_favorable)
            print(json.dumps(value, indent=2) if args.json else render_option_value(value))
            return 0
        if args.compare:
            rows = compare(model)
            print(json.dumps(rows, indent=2) if args.json else render_compare(rows, model.currency))
            return 0
        ids = [args.scenario] if args.scenario else [s.id for s in model.scenarios] or [BASE_SCENARIO]
        results = [evaluate(model, sid, monte_carlo=args.monte_carlo) for sid in ids]
    except (OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if args.by_year and args.json:
        tables = [
            {"model_id": r["model_id"], "scenario": r["scenario"], "by_year": r["by_year"]}
            for r in results
        ]
        print(json.dumps(tables if len(tables) > 1 else tables[0], indent=2))
    elif args.by_year:
        print("\n\n".join(render_by_year(r) for r in results))
    elif args.json:
        print(json.dumps(results if len(results) > 1 else results[0], indent=2))
    else:
        print("\n\n".join(render(r) for r in results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
