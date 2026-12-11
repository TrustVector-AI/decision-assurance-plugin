"""Overspend red flags for a cost model. Pure functions. No network access.

Each check returns a list of findings; an empty list means the check passed. A
finding is a dict with three keys: flag, evidence, fix.

    uv run python -m scripts.red_flags examples/quickstart/costs/A.yaml
    uv run python -m scripts.red_flags examples/quickstart/costs/A.yaml --decision examples/quickstart/decision.yaml --json

Assumption tags the checks read (on the cost model's or the decision record's
assumptions): fips199_categorization, boundary_scope (+ whole_product),
soc2_iso_netting, deadline_rework_risk.

A model with build-versus-buy choice groups is checked once per combination of
choices its scenarios use. A finding that holds for every combination is reported
once; one that holds for some is prefixed with the combinations it applies to.

Two groups of checks, same finding shape:

* run_all(): the overspend patterns (checks 1 to 14).
* integrity_checks(): inputs the engine would otherwise drop, hold or replace without
  a word (a line that is never charged, an authorization month outside the horizon),
  values that disagree with the assumption they cite, conventions that move a result
  (contingency charged in full at a stop gate), and checks that could not be run.
  Checked once per scenario; a finding that holds for some scenarios is prefixed with
  them.

* deadlines_cleared_by_assumption(): published deadlines inside the timeline that
  an owned assumption clears. The overspend flag is silent for them; the dates are
  still listed, with the assumption, for whoever approves the money.

The command line runs all three (run_with_integrity). A missing registry is itself a
finding: the deadline and anchor checks are never skipped silently.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from schemas.common import Assumption
from schemas.cost_model import CostModel
from schemas.decision_record import DecisionRecord
from schemas.loader import load_cost_model, load_decision_record
from schemas.registry import DEFAULT_REGISTRY, SourceRegistry, load_registry
from schemas.common import is_number
from schemas.cost_model import BASE_SCENARIO
from scripts.cost_engine import (
    active_lines,
    active_risks,
    class_bounds,
    effective_authorization_month,
    fee_stream,
    line_factors,
    line_ramps,
    line_start_month,
    month_date,
    pert_mean,
    resolved,
    revenue_stream,
    scenario_revenue_lines,
    unclamped_authorization_month,
)

MIN_WRITTEN_QUOTES = 2
ANNUAL_PERIOD_MONTHS = 12

TAG_FIPS199 = "fips199_categorization"
TAG_BOUNDARY = "boundary_scope"
TAG_WHOLE_PRODUCT = "whole_product"
TAG_NETTING = "soc2_iso_netting"
TAG_REWORK = "deadline_rework_risk"

# An owner, basis or who-can-confirm that says nothing. An assumption that carries one
# of these is not owned, so it cannot clear a flag.
PLACEHOLDER_WORDS = {"", "tbd", "tbc", "todo", "unknown", "n/a", "na", "none", "?", "-"}


def is_placeholder(value: str | None) -> bool:
    return value is None or value.strip().lower() in PLACEHOLDER_WORDS


def is_owned(assumption: Assumption) -> bool:
    return not any(
        is_placeholder(getattr(assumption, field))
        for field in ("owner", "basis", "who_can_confirm")
    )


def finding(flag: str, evidence: str, fix: str) -> dict:
    return {"flag": flag, "evidence": evidence, "fix": fix}


def all_assumptions(model: CostModel, record: DecisionRecord | None) -> list[Assumption]:
    return list(model.assumptions) + (list(record.assumptions) if record else [])


def tagged(assumptions: list[Assumption], tag: str) -> list[Assumption]:
    return [a for a in assumptions if tag in a.tags]


# 1 ---------------------------------------------------------------------------


def no_fips199_categorization(model: CostModel, record: DecisionRecord | None = None) -> list[dict]:
    if tagged(all_assumptions(model, record), TAG_FIPS199):
        return []
    return [
        finding(
            "no_fips199_categorization",
            f"No assumption is tagged '{TAG_FIPS199}', so the impact level behind the "
            "estimate is not stated.",
            "Add an owned assumption stating the FIPS 199 categorization (Low, Moderate "
            f"or High) and tag it '{TAG_FIPS199}'. Do not default to High.",
        )
    ]


# 2 ---------------------------------------------------------------------------


def boundary_is_whole_product(model: CostModel, record: DecisionRecord | None = None) -> list[dict]:
    scoped = tagged(all_assumptions(model, record), TAG_BOUNDARY)
    if not scoped:
        return [
            finding(
                "boundary_not_stated",
                f"No assumption is tagged '{TAG_BOUNDARY}', so the estimate does not say "
                "what is inside the authorization boundary.",
                "Add an owned assumption describing the boundary (the federal subset of "
                f"the product) and tag it '{TAG_BOUNDARY}'.",
            )
        ]
    whole = [a for a in scoped if TAG_WHOLE_PRODUCT in a.tags]
    if whole:
        return [
            finding(
                "boundary_is_whole_product",
                f"Assumption {whole[0].id} puts the whole product inside the boundary: "
                f"\"{whole[0].text}\"",
                "Scope the boundary to the federal subset, or state why the whole "
                "product must be in scope and re-size every line that scales with it.",
            )
        ]
    return []


# 3 ---------------------------------------------------------------------------


def is_charged(line, model: CostModel) -> bool:
    """True if the line costs something and is charged at least once in the horizon."""
    return line.high > 0 and any(
        line_factors(line, model.horizon_months, None, model.authorization_month)
    )


def missing_recurring_lines(model: CostModel) -> list[dict]:
    """A recurring line counts only if it costs something and is charged inside the
    horizon; an annual assessment is one charged every 12 months, not every 24 or 36."""
    recurring = [line for line in model.lines if line.timing == "recurring"]

    def need(label: str, candidates: list, wrong_period: list | None = None) -> str | None:
        if any(is_charged(line, model) for line in candidates):
            return None
        reasons = [
            f"line {line.id} is zero-cost or never charged inside the horizon"
            for line in candidates
        ] + [
            f"line {line.id} recurs every {line.period_months} months, not every "
            f"{ANNUAL_PERIOD_MONTHS}"
            for line in wrong_period or []
        ]
        return label + (" [" + "; ".join(reasons) + "]" if reasons else "")

    assessments = [line for line in recurring if line.wbs == "assessment"]
    missing = [
        need("continuous monitoring (wbs: conmon)",
             [line for line in recurring if line.wbs == "conmon"]),
        need("annual assessment (wbs: assessment, recurring, period_months: 12)",
             [line for line in assessments if line.period_months == ANNUAL_PERIOD_MONTHS],
             [line for line in assessments if line.period_months != ANNUAL_PERIOD_MONTHS]),
        need("federal hosting delta (wbs: hosting_delta)",
             [line for line in recurring if line.wbs == "hosting_delta"]),
    ]
    missing = [item for item in missing if item]
    if not missing:
        return []
    return [
        finding(
            "missing_recurring_costs",
            "No recurring line for: " + "; ".join(missing) + ".",
            "Add each missing recurring line with an anchor or an owned assumption. "
            "An ROI without them overstates the return.",
        )
    ]


# 4 ---------------------------------------------------------------------------


def revenue_before_authorization(
    model: CostModel, record: DecisionRecord | None = None
) -> list[dict]:
    findings = []
    auth = model.authorization_month
    if auth is not None:
        early = [r for r in model.revenue if r.earliest_month < auth]
        if early:
            # Revenue that depends on authorization is held back by the engine, so the
            # month it is counted from is the authorization month, not earliest_month.
            detail = ", ".join(f"{r.id} starts month {r.earliest_month}" for r in early)
            held = [r.id for r in early if r.depends_on_authorization]
            not_held = [
                f"{r.id} from month {r.earliest_month}"
                for r in early
                if not r.depends_on_authorization
            ]
            if held:
                detail += (
                    f". Counted from month {auth}, not earlier: {', '.join(held)} "
                    "(depends on authorization)"
                )
            if not_held:
                detail += (
                    f". Counted before authorization: {', '.join(not_held)} "
                    "(marked as not depending on authorization)"
                )
            findings.append(
                finding(
                    "revenue_before_authorization",
                    f"Authorization is modelled for month {auth}, but {detail}.",
                    "Set earliest_month to the authorization month or later for revenue "
                    "that needs the authorization, or state why it does not. Where the "
                    "customer's start date is earlier than authorization on this path, "
                    "confirm in writing that the customer will wait.",
                )
            )
    known = {u.id for u in record.uncertainties} if record else None
    unsponsored = [
        r
        for r in model.revenue
        if r.sponsor_uncertainty is None
        or (known is not None and r.sponsor_uncertainty not in known)
    ]
    if unsponsored:
        findings.append(
            finding(
                "revenue_without_sponsor_uncertainty",
                "Revenue not tied to a sponsor uncertainty in the decision record: "
                + ", ".join(r.id for r in unsponsored)
                + ".",
                "Point each revenue line's sponsor_uncertainty at the uncertainty that "
                "says whether a sponsor is confirmed, so revenue is not counted as certain.",
            )
        )
    return findings


# 5 ---------------------------------------------------------------------------


def single_agency_pipeline(model: CostModel) -> list[dict]:
    if not model.revenue:
        return []
    agencies = {(r.agency or r.customer).strip().lower() for r in model.revenue}
    if len(agencies) > 1:
        return []
    return [
        finding(
            "single_agency_pipeline",
            f"All {len(model.revenue)} revenue line(s) come from one agency: "
            f"{model.revenue[0].agency or model.revenue[0].customer}.",
            "Treat one agency as one deal, not a market. Add the other named pursuits "
            "with their own stage probabilities, or size the program to one customer.",
        )
    ]


# 6 ---------------------------------------------------------------------------


def assessment_anchored_to_t5(model: CostModel, registry: SourceRegistry | None = None) -> list[dict]:
    findings = []
    for line in model.lines:
        if line.wbs != "assessment":
            continue
        if line.anchor is not None:
            if registry is None:
                continue
            if not registry.has(line.anchor):
                findings.append(
                    finding(
                        "assessment_anchor_not_in_registry",
                        f"Line {line.id} is anchored to '{line.anchor}', which is not in "
                        "the source registry.",
                        "No official price data exists for assessments. Replace the "
                        f"anchor with an owned assumption backed by {MIN_WRITTEN_QUOTES}+ "
                        "written quotes.",
                    )
                )
            elif registry.entry(line.anchor).tier == "T5":
                findings.append(
                    finding(
                        "assessment_anchored_to_t5",
                        f"Line {line.id} takes its assessment cost from '{line.anchor}', "
                        "an industry (T5) source.",
                        f"Get {MIN_WRITTEN_QUOTES}+ written quotes and record them on an "
                        "owned assumption. A T5 source cannot support a cost line alone.",
                    )
                )
        elif (line.quotes or 0) < MIN_WRITTEN_QUOTES:
            findings.append(
                finding(
                    "assessment_without_written_quotes",
                    f"Line {line.id} has {line.quotes or 0} written quote(s) recorded; "
                    f"{MIN_WRITTEN_QUOTES} or more are required.",
                    f"Obtain {MIN_WRITTEN_QUOTES}+ written quotes and set `quotes` on the line.",
                )
            )
    return findings


# 7 ---------------------------------------------------------------------------


def no_soc2_iso_netting(model: CostModel, record: DecisionRecord | None = None) -> list[dict]:
    if tagged(all_assumptions(model, record), TAG_NETTING):
        return []
    return [
        finding(
            "no_soc2_iso_netting",
            f"No assumption is tagged '{TAG_NETTING}', so existing SOC 2 or ISO 27001 "
            "evidence is not netted against the control gap.",
            "Add an owned assumption stating how much of the control gap existing "
            f"evidence covers (0 if none) and tag it '{TAG_NETTING}'.",
        )
    ]


# 8 ---------------------------------------------------------------------------


def staff_at_full_from_month_one(model: CostModel) -> list[dict]:
    """Staff charged at 100% in calendar month 1. A ramp of one month is 100% in its
    first month, so it is no ramp; a line that starts with authorization starts in the
    authorization month, not month 1."""
    full = [
        line
        for line in model.lines
        if line.wbs == "staff"
        and line.timing == "recurring"
        and line_start_month(line, model.authorization_month) == 1
        and line.ramp_months <= 1
    ]
    if not full:
        return []
    return [
        finding(
            "staff_at_full_from_month_one",
            "Staff costed at 100% from month 1 with no ramp or hiring lag: "
            + ", ".join(line.id for line in full)
            + ".",
            "Set a later start_month for the hiring lag, or ramp_months of 2 or more for "
            "the ramp.",
        )
    ]


# 9 ---------------------------------------------------------------------------


def fee_total(
    model: CostModel,
    authorization_month: int | None,
    revenue_lines: list,
    stop_month: int | None = None,
) -> float:
    """The managed-boundary fee over the horizon at PERT means, on the risk-adjusted
    revenue of `revenue_lines`: the same arithmetic as the cost engine's P50."""
    if not model.fee_lines:
        return 0.0
    revenue = [0.0] * model.horizon_months
    for rev in revenue_lines:
        stream = revenue_stream(rev, model.horizon_months, authorization_month, stop_month)
        revenue = [a + b for a, b in zip(revenue, stream)]
    return sum(
        sum(fee_stream(
            fee, revenue, stop_month,
            pert_mean(fee.fixed_annual.low, fee.fixed_annual.likely, fee.fixed_annual.high),
            pert_mean(fee.revenue_share_pct.low, fee.revenue_share_pct.likely,
                      fee.revenue_share_pct.high),
        )[0])
        for fee in model.fee_lines
    )


def contingency_share(model: CostModel) -> tuple[float, float]:
    """(contingency total, base total) at PERT means over the full horizon. The base
    includes a managed-boundary fee: it is a cost the reserve has to cover too."""
    contingency = 0.0
    base = fee_total(model, model.authorization_month, model.revenue)
    for line in model.lines:
        total = pert_mean(line.low, line.likely, line.high) * sum(
            line_factors(line, model.horizon_months, None, model.authorization_month)
        )
        if line.wbs == "contingency":
            contingency += total
        else:
            base += total
    return contingency, base


def contingency_below_class(model: CostModel, class_table: dict | None = None) -> list[dict]:
    bounds = class_bounds(model.estimate_class, class_table)
    floor = bounds["high_narrow"]
    contingency, base = contingency_share(model)
    unverified = "" if bounds["verified"] else " (class ranges not verified against source text)"
    if contingency == 0:
        return [
            finding(
                "no_contingency",
                f"There is no contingency line. Estimate class {model.estimate_class} "
                f"runs at least {floor:.0%} above the point estimate{unverified}.",
                f"Add a contingency line of at least {floor:.0%} of base cost, or move "
                "the estimate to a tighter class with the evidence that class needs.",
            )
        ]
    share = contingency / base if base else float("inf")
    if share >= floor:
        return []
    return [
        finding(
            "contingency_below_class",
            f"Contingency is {share:.1%} of base cost; estimate class "
            f"{model.estimate_class} runs at least {floor:.0%} above the point "
            f"estimate{unverified}.",
            f"Raise contingency to at least {floor:.0%} of base cost, or move the "
            "estimate to a tighter class with the evidence that class needs.",
        )
    ]


# 10 --------------------------------------------------------------------------


def timeline_crosses_deadline(
    model: CostModel,
    registry: SourceRegistry | None,
    record: DecisionRecord | None = None,
) -> list[dict]:
    """A published deadline falls between the start and the modelled authorization."""
    if registry is None or not registry.deadlines:
        return []
    if model.as_of is None or model.authorization_month is None:
        return [
            finding(
                "timeline_not_checkable",
                "The model lacks as_of or authorization_month, so its timeline cannot be "
                "compared with published deadlines.",
                "Set as_of and authorization_month on the cost model.",
            )
        ]
    rework = tagged(all_assumptions(model, record), TAG_REWORK)
    if any(is_owned(assumption) for assumption in rework):
        return []
    authorized_on = month_date(model.as_of, model.authorization_month)
    crossed = [d for d in registry.deadlines if model.as_of < d.date <= authorized_on]
    if not crossed:
        return []
    listed = "; ".join(
        f"{d.date.isoformat()}: {d.description} (registry source {d.source})"
        for d in sorted(crossed, key=lambda item: item.date)
    )
    # A tagged assumption with a placeholder owner, basis or who-can-confirm prices nothing.
    unowned = (
        " Assumption(s) " + ", ".join(a.id for a in rework) + f" carry the tag '{TAG_REWORK}' "
        "but have a placeholder owner, basis or who-can-confirm, so they do not clear this flag."
        if rework
        else ""
    )
    return [
        finding(
            "timeline_crosses_deadline",
            f"Modelled authorization ({authorized_on.isoformat()}, month "
            f"{model.authorization_month}) falls after {len(crossed)} published "
            f"deadline(s): {listed}.{unowned}",
            "Confirm which of these milestones apply to this program, then either "
            "bring the plan inside them or price the rework risk in an owned assumption "
            f"tagged '{TAG_REWORK}'.",
        )
    ]


def deadlines_cleared_by_assumption(
    model: CostModel,
    registry: SourceRegistry | None,
    record: DecisionRecord | None = None,
) -> list[dict]:
    """Published deadlines inside the timeline that an owned assumption clears.

    timeline_crosses_deadline stays silent once an owner has priced the rework risk.
    The dates themselves still matter to whoever approves the money, so they are
    listed here with the assumption that clears them. Same dates, same rule for what
    counts as inside the timeline."""
    if registry is None or not registry.deadlines:
        return []
    if model.as_of is None or model.authorization_month is None:
        return []
    owned = [a for a in tagged(all_assumptions(model, record), TAG_REWORK) if is_owned(a)]
    if not owned:
        return []
    authorized_on = month_date(model.as_of, model.authorization_month)
    crossed = [d for d in registry.deadlines if model.as_of < d.date <= authorized_on]
    if not crossed:
        return []
    listed = "; ".join(
        f"{d.date.isoformat()}: {d.description} (registry source {d.source})"
        for d in sorted(crossed, key=lambda item: item.date)
    )
    cleared_by = ", ".join(f"{a.id} (owner: {a.owner})" for a in owned)
    return [
        finding(
            "deadline_cleared_by_assumption",
            f"Modelled authorization ({authorized_on.isoformat()}, month "
            f"{model.authorization_month}) falls after {len(crossed)} published "
            f"deadline(s): {listed}. The deadline flag is not raised because the rework "
            f"risk is priced in assumption {cleared_by}.",
            "Have that owner confirm which of these milestones apply to the "
            "certification path this program will take, and that the rework is priced. "
            "State the path in the model's assumptions.",
        )
    ]


# 11 --------------------------------------------------------------------------


def vendor_line_without_quote(model: CostModel) -> list[dict]:
    unquoted = [line for line in [*model.lines, *model.fee_lines]
                if line.vendor and not line.quotes]
    if not unquoted:
        return []
    return [
        finding(
            "vendor_line_without_quote",
            "Vendor-priced lines with no written quote recorded: "
            + ", ".join(f"{line.id} ({line.vendor})" for line in unquoted)
            + ".",
            "Get a written quote from each vendor for the scope and term in the model and "
            "set `quotes` on the line. A list price, a sales call or a blog post is not a quote.",
        )
    ]


# 12 --------------------------------------------------------------------------


def _chosen_options(model: CostModel) -> list[tuple[str, str]]:
    """(group id, option id) pairs picked by this (resolved) model's scenario choices."""
    picked: list[tuple[str, str]] = []
    for scenario in model.scenarios:
        for pair in scenario.choices.items():
            if pair not in picked:
                picked.append(pair)
    return picked


def _lines_for(model: CostModel, group_id: str, option_id: str) -> list:
    matched = []
    for line in model.lines:
        picked = (line.when or {}).get(group_id)
        if picked is None:
            continue
        if option_id in ([picked] if isinstance(picked, str) else picked):
            matched.append(line)
    return matched


def build_option_without_upkeep(model: CostModel) -> list[dict]:
    """An in-house option must carry recurring labor: building it is not the whole cost."""
    findings = []
    for group_id, option_id in _chosen_options(model):
        option = model.choice_option(group_id, option_id)
        if option.kind != "build":
            continue
        lines = _lines_for(model, group_id, option_id)
        if any(line.timing == "recurring" and line.fte for line in lines):
            continue
        findings.append(
            finding(
                "build_option_without_upkeep",
                f"In-house option '{option.name}' ({group_id}={option_id}) has no "
                "recurring line with staff (fte) attached, so its maintenance is not costed.",
                "Add the recurring engineering effort to keep it patched, rebuilt and "
                "evidenced, with `fte` set, or state in an owned assumption why it needs none.",
            )
        )
    return findings


# 13 --------------------------------------------------------------------------


def buy_option_without_vendor_price(model: CostModel) -> list[dict]:
    """A bought option must carry a vendor-priced line, and usually still needs staff."""
    findings = []
    for group_id, option_id in _chosen_options(model):
        option = model.choice_option(group_id, option_id)
        if option.kind != "buy":
            continue
        lines = _lines_for(model, group_id, option_id)
        if not any(line.vendor for line in lines):
            findings.append(
                finding(
                    "buy_option_without_vendor_price",
                    f"Bought option '{option.name}' ({group_id}={option_id}) has no line "
                    "marked with a `vendor`, so its price is not in the model.",
                    "Add the vendor's fee as a line with `vendor` and `quotes` set, on an "
                    "owned assumption backed by the written quote.",
                )
            )
        if not any(line.fte for line in lines):
            findings.append(
                finding(
                    "buy_option_without_internal_effort",
                    f"Bought option '{option.name}' ({group_id}={option_id}) has no line "
                    "with staff (fte) attached. Buying rarely removes all internal work "
                    "(integration, vendor management, the customer's share of controls).",
                    "Add the internal effort that remains under this option, or state in "
                    "an owned assumption that there is none and who confirmed it.",
                )
            )
    return findings


# 14 --------------------------------------------------------------------------


def contingency_below_expected_risk(model: CostModel) -> list[dict]:
    if not model.risks:
        return []
    expected = sum(
        risk.p * pert_mean(risk.impact_low, risk.impact_likely, risk.impact_high)
        for risk in model.risks
    )
    contingency, _ = contingency_share(model)
    if contingency >= expected:
        return []
    return [
        finding(
            "contingency_below_expected_risk",
            f"Expected cost of the {len(model.risks)} registered risk(s) is "
            f"{expected:,.0f}; contingency is {contingency:,.0f}.",
            "Raise contingency to at least the expected risk cost, or reduce the risks "
            "with named mitigations and re-estimate them.",
        )
    ]


# -----------------------------------------------------------------------------


CHECK_COUNT = 14


def _checks(
    model: CostModel,
    record: DecisionRecord | None,
    registry: SourceRegistry | None,
    class_table: dict | None,
) -> list[dict]:
    findings: list[dict] = []
    findings += no_fips199_categorization(model, record)
    findings += boundary_is_whole_product(model, record)
    findings += missing_recurring_lines(model)
    findings += revenue_before_authorization(model, record)
    findings += single_agency_pipeline(model)
    findings += assessment_anchored_to_t5(model, registry)
    findings += no_soc2_iso_netting(model, record)
    findings += staff_at_full_from_month_one(model)
    findings += contingency_below_class(model, class_table)
    findings += timeline_crosses_deadline(model, registry, record)
    findings += vendor_line_without_quote(model)
    findings += build_option_without_upkeep(model)
    findings += buy_option_without_vendor_price(model)
    findings += contingency_below_expected_risk(model)
    return findings


def spends_nothing(model: CostModel) -> bool:
    # With no revenue a fee is its fixed part or its minimum; either one is spending.
    return (
        not model.revenue
        and all(line.high == 0 for line in model.lines)
        and all(fee.fixed_annual.high == 0 and fee.annual_minimum == 0
                for fee in model.fee_lines)
    )


def choice_combinations(model: CostModel) -> list[tuple[str, dict[str, str]]]:
    """Distinct combinations of choices used by the model's scenarios: (scenario id, choices)."""
    seen: list[dict[str, str]] = []
    combos = []
    for scenario in model.scenarios:
        if scenario.choices and scenario.choices not in seen:
            seen.append(scenario.choices)
            combos.append((scenario.id, dict(scenario.choices)))
    return combos


def _label(choices: dict[str, str]) -> str:
    return ", ".join(f"{group}={option}" for group, option in choices.items())


def run_all(
    model: CostModel,
    record: DecisionRecord | None = None,
    registry: SourceRegistry | None = None,
    class_table: dict | None = None,
) -> list[dict]:
    """Run every check. Models with choice groups are checked per combination of choices.

    A model that spends nothing and earns nothing (a "do not pursue" option) has
    nothing to overspend, so it is not checked."""
    if spends_nothing(model):
        return []
    return _per_combination(model, lambda view: _checks(view, record, registry, class_table))


def _per_combination(model: CostModel, check) -> list[dict]:
    """Run `check` on the model as each combination of choices sees it (its own lines,
    risks and authorization month), and say which combinations a finding is about
    when it is not about all of them."""
    combos = choice_combinations(model)
    if not combos:
        return check(model)

    order: list[tuple[str, str, str]] = []
    where: dict[tuple[str, str, str], list[str]] = {}
    for scenario_id, choices in combos:
        view = resolved(model, scenario_id).model_copy(
            update={"scenarios": [model.scenario(scenario_id)]}
        )
        for item in check(view):
            key = (item["flag"], item["evidence"], item["fix"])
            if key not in where:
                order.append(key)
                where[key] = []
            where[key].append(_label(choices))
    findings = []
    for key in order:
        flag, evidence, fix = key
        if len(where[key]) < len(combos):
            evidence = f"[{'; '.join(where[key])}] {evidence}"
        findings.append(finding(flag, evidence, fix))
    return findings


# --- integrity checks ---------------------------------------------------------
#
# These do not look for overspend. They look for an input the engine would drop, hold
# or replace without saying so, a value that disagrees with the assumption it cites,
# a convention that moves a result, and a check that could not be run.

INTEGRITY_FLAGS: dict[str, tuple[str, str]] = {
    # flag: (lead-in to the evidence, fix)
    "line_never_charged": (
        "Never charged, so missing from every total: ",
        "Give the line a start and end inside the horizon. For a line that starts with "
        "authorization, end_month is a calendar month, not a count of months after "
        "authorization.",
    ),
    "after_authorization_end_month": (
        "Starts with authorization but ends in a fixed calendar month: ",
        "end_month is a calendar month, not a count of months after authorization, so it "
        "does not move when authorization does: a later authorization shortens the line "
        "and makes a slip look cheaper. If the line is meant to run for a set number of "
        "months after authorization, confirm the number of months charged above is that "
        "number, or leave end_month out for a line that runs to the end of the horizon.",
    ),
    "authorization_month_below_one": (
        "The inputs put authorization before month 1: ",
        "Set the option's authorization_delta_months so the result is month 1 or later, "
        "or raise the model's authorization_month. The engine holds the month at 1, "
        "which is not what the owner of that assumption stated.",
    ),
    "authorization_beyond_horizon": (
        "Authorization falls after the horizon: ",
        "Lengthen horizon_years or correct authorization_month. As it stands the NPV is "
        "the cost of a program that never earns.",
    ),
    "revenue_starts_beyond_horizon": (
        "Revenue that starts after the horizon: ",
        "Correct earliest_month, lengthen horizon_years, or remove the line. A line that "
        "earns nothing is also left out of the break-even average.",
    ),
    "one_time_line_runs_past_horizon": (
        "One-time cost spread past the end of the horizon: ",
        "Shorten duration_months, start the line earlier, or lengthen horizon_years, so "
        "the whole cost is counted.",
    ),
    "staff_line_without_fte": (
        "Staff line(s) with no fte: ",
        "Set fte on each staff line. Without it the line adds cost but counts as 0 people "
        "in peak and steady-state headcount, FTE-months and labor spend.",
    ),
    "staff_fte_differs_from_quantity": (
        "Staff line(s) whose fte and quantity disagree: ",
        "Cost is computed from quantity and headcount from fte. If the unit is per FTE "
        "they should be the same number; if it is not (hours, a team), say so in the "
        "line's notes and confirm both.",
    ),
    "authorization_month_differs_from_assumption": (
        "",
        "Make authorization_month and the assumption agree. The engine uses "
        "authorization_month; the assumption is what its owner signed.",
    ),
    "value_outside_assumption_range": (
        "Value(s) outside the range of the assumption they cite: ",
        "Either the value or the assumption's range is wrong. Ask the assumption's owner "
        "which, and correct it; if the range describes something else, cite an "
        "assumption that covers this value.",
    ),
    "contingency_charged_in_full_at_stop_gate": (
        "A stopped scenario is charged the whole reserve: ",
        "This is the model's convention: a one-time line is charged in full in its start "
        "month. If the reserve would not all be committed by the stop month, split the "
        "contingency into a line that starts before the gate and a line that starts "
        "after it, or state in an owned assumption that the full reserve is committed at "
        "the start. The stopped scenario's cost and NPV, and any decision-tree value "
        "built on them, move with this choice.",
    ),
    "assessment_anchored_without_written_quotes": (
        "Assessment line(s) anchored to a published source with fewer than "
        f"{MIN_WRITTEN_QUOTES} written quotes: ",
        "No published source prices an assessment. Record "
        f"{MIN_WRITTEN_QUOTES}+ written quotes on an owned assumption and set `quotes` "
        "on the line.",
    ),
    "price_basis_unstated": (
        "The price basis is not stated: ",
        "State price_year (the year whose dollars the amounts are in) and rate_basis (real "
        "or nominal) on the cost model, from the owner of the discount-rate assumption. "
        "The GAO Cost Estimating Guide and OMB Circular A-94 require the price year, and a "
        "real rate for constant dollars or a nominal rate for inflated dollars. Do not "
        "pick one to clear this flag.",
    ),
    "nominal_rate_constant_dollars": (
        "A nominal discount rate is applied to constant dollars: ",
        "Either set escalation_rate on the lines whose prices or wages will rise (then-year "
        "dollars, matching the nominal rate), or change the discount rate to a real rate "
        "and set rate_basis to real. As it stands later years are discounted for inflation "
        "they were never given, which understates cost.",
    ),
    "registry_not_loaded": (
        "",
        "Run again with the source registry (references/source-registry.yaml, or "
        "--registry <path>). Until then treat the timeline and every anchor as unchecked.",
    ),
}
INTEGRITY_CHECK_COUNT = len(INTEGRITY_FLAGS)


def _num(value: float) -> str:
    """A number for evidence text: thousands separators, at most two decimals."""
    return f"{round(value, 2):,.10g}"


def _scenarios(model: CostModel) -> list:
    if model.scenarios:
        return list(model.scenarios)
    try:
        return [model.scenario(BASE_SCENARIO)]
    except KeyError:            # choice groups and no scenario: nothing can be evaluated
        return []


def _range_of(model: CostModel, assumption_id: str | None) -> tuple[float, float] | None:
    if assumption_id is None:
        return None
    low, high = model.assumption(assumption_id).range
    return (float(low), float(high)) if is_number(low) and is_number(high) else None


def _probability_range(model: CostModel, assumption_id: str | None) -> tuple[float, float] | None:
    """The assumption's range when it reads as a probability range (both ends within
    0..1). A risk's or a revenue line's assumption may instead bound an amount, and a
    probability cannot be compared with that."""
    bounds = _range_of(model, assumption_id)
    return bounds if bounds and 0 <= bounds[0] <= bounds[1] <= 1 else None


def _scenario_details(model: CostModel, scenario, registry: SourceRegistry | None) -> list[tuple[str, str]]:
    """(flag, detail) pairs for one scenario."""
    found: list[tuple[str, str]] = []
    horizon = model.horizon_months
    lines = active_lines(model, scenario)
    auth = effective_authorization_month(model, scenario)
    raw_auth = unclamped_authorization_month(model, scenario)

    if raw_auth is not None and raw_auth < 1:
        found.append((
            "authorization_month_below_one",
            f"authorization_month {model.authorization_month} moved by the chosen options "
            f"({raw_auth - model.authorization_month:+d} months) gives month {raw_auth}; "
            "the engine uses month 1",
        ))
    if auth is not None and auth > horizon:
        found.append((
            "authorization_beyond_horizon",
            f"authorization is modelled for month {auth} and the horizon is {horizon} "
            "months, so no revenue that depends on authorization and no cost that starts "
            "with authorization is counted",
        ))

    for line in lines:
        mean = pert_mean(line.low, line.likely, line.high)
        start = line_start_month(line, auth)
        counted_from = (
            f" (authorization month {auth} + start_month {line.start_month} - 1)"
            if line.after_authorization
            else ""
        )
        if line.quantity and not any(line_factors(line, horizon, None, auth)):
            if line.timing == "recurring" and line.end_month is not None and line.end_month < start:
                why = f"its end_month {line.end_month} is before its start in month {start}{counted_from}"
            elif start > horizon:
                why = f"it starts in month {start}{counted_from}, after the {horizon}-month horizon"
            else:
                why = "no month inside the horizon is charged"
            found.append((
                "line_never_charged",
                f"line {line.id} ({line.wbs}): {why}; {_num(mean * line.quantity)} per "
                "period at the PERT mean is left out",
            ))
        elif line.timing == "recurring" and line.after_authorization and line.end_month is not None:
            charged = sum(1 for ramp in line_ramps(line, horizon, None, auth) if ramp)
            if charged:
                found.append((
                    "after_authorization_end_month",
                    f"line {line.id} ({line.wbs}) is charged from month {start}{counted_from} "
                    f"until its end_month {line.end_month}, a calendar month: {charged} "
                    f"month(s) charged with authorization in month {auth}",
                ))
        elif line.timing == "one_time" and line.duration_months:
            last = start + line.duration_months - 1
            if start <= horizon < last:
                total = mean * line.quantity
                left_out = total * (last - horizon) / line.duration_months
                found.append((
                    "one_time_line_runs_past_horizon",
                    f"line {line.id} is spread over months {start} to {last} but the "
                    f"horizon ends at month {horizon}: {_num(left_out)} of {_num(total)} "
                    "(PERT mean) is never charged",
                ))

        if line.wbs == "staff" and line.high > 0:
            if not line.fte:
                found.append((
                    "staff_line_without_fte",
                    f"{line.id} ({_num(mean * sum(line_factors(line, horizon, None, auth)))} "
                    "over the horizon at the PERT mean)",
                ))
            elif line.timing == "recurring" and abs(line.fte - line.quantity) > 1e-9:
                found.append((
                    "staff_fte_differs_from_quantity",
                    f"{line.id} has fte {_num(line.fte)} and quantity {_num(line.quantity)} "
                    f"(unit '{line.unit}')",
                ))

        bounds = _range_of(model, line.assumption)
        if bounds:
            outside = [
                f"{name} {_num(value)}"
                for name, value in (("low", line.low), ("likely", line.likely), ("high", line.high))
                if not bounds[0] <= value <= bounds[1]
            ]
            if outside:
                found.append((
                    "value_outside_assumption_range",
                    f"line {line.id} {', '.join(outside)} against [{_num(bounds[0])}, "
                    f"{_num(bounds[1])}] of assumption {line.assumption}",
                ))

        if line.wbs == "assessment" and line.anchor is not None and (line.quotes or 0) < MIN_WRITTEN_QUOTES:
            # A T5 or unknown anchor is already flagged by assessment_anchored_to_t5.
            already = registry is not None and (
                not registry.has(line.anchor) or registry.entry(line.anchor).tier == "T5"
            )
            if not already:
                found.append((
                    "assessment_anchored_without_written_quotes",
                    f"{line.id} (anchor '{line.anchor}', {line.quotes or 0} written quote(s))",
                ))

    for risk in active_risks(model, scenario):
        bounds = _probability_range(model, risk.assumption)
        if bounds and not bounds[0] <= risk.p <= bounds[1]:
            found.append((
                "value_outside_assumption_range",
                f"risk {risk.id} p {_num(risk.p)} against [{_num(bounds[0])}, "
                f"{_num(bounds[1])}] of assumption {risk.assumption}",
            ))
    for group_id, option_id in scenario.choices.items():
        option = model.choice_option(group_id, option_id)
        bounds = _range_of(model, option.assumption)
        delta = option.authorization_delta_months
        if delta and bounds and not bounds[0] <= delta <= bounds[1]:
            found.append((
                "value_outside_assumption_range",
                f"choice {group_id}={option_id} authorization_delta_months {delta:+d} against "
                f"[{_num(bounds[0])}, {_num(bounds[1])}] of assumption {option.assumption}",
            ))

    if scenario.stop_month is not None and scenario.stop_month < horizon:
        stopped_total = sum(
            pert_mean(l.low, l.likely, l.high)
            * sum(line_factors(l, horizon, scenario.stop_month, auth))
            for l in lines
        ) + fee_total(model, auth, scenario_revenue_lines(model, scenario), scenario.stop_month)
        for line in lines:
            if line.wbs != "contingency" or line.timing != "one_time":
                continue
            charged = sum(line_factors(line, horizon, scenario.stop_month, auth))
            in_full = sum(line_factors(line, horizon, None, auth))
            if charged and abs(charged - in_full) < 1e-9:
                amount = pert_mean(line.low, line.likely, line.high) * charged
                if not stopped_total:
                    continue        # a scenario that costs nothing is charged nothing
                found.append((
                    "contingency_charged_in_full_at_stop_gate",
                    f"stops after month {scenario.stop_month} of {horizon} but is charged "
                    f"one-time contingency line {line.id} in full: {_num(amount)} at "
                    f"the PERT mean, {amount / stopped_total:.1%} of this scenario's P50 cost "
                    f"of {_num(stopped_total)}",
                ))
    return found


def _model_details(model: CostModel, registry: SourceRegistry | None) -> list[tuple[str, str]]:
    """(flag, detail) pairs that do not depend on the scenario."""
    found: list[tuple[str, str]] = []
    horizon = model.horizon_months
    late = [r for r in model.revenue if r.earliest_month > horizon]
    if late:
        found.append((
            "revenue_starts_beyond_horizon",
            ", ".join(f"{r.id} earliest_month {r.earliest_month}" for r in late)
            + f" against a horizon of {horizon} months, so nothing is earned from "
            + ("it" if len(late) == 1 else "them"),
        ))
    for rev in model.revenue:
        bounds = _probability_range(model, rev.assumption)
        if bounds and not bounds[0] <= rev.p_stage <= bounds[1]:
            found.append((
                "value_outside_assumption_range",
                f"revenue {rev.id} p_stage {_num(rev.p_stage)} against [{_num(bounds[0])}, "
                f"{_num(bounds[1])}] of assumption {rev.assumption}",
            ))
    month = model.authorization_month
    if month is not None and model.authorization_assumption is not None:
        assumption = model.assumption(model.authorization_assumption)
        bounds = _range_of(model, assumption.id)
        if assumption.value is not None and assumption.value != month:
            found.append((
                "authorization_month_differs_from_assumption",
                f"authorization_month is {month}, but assumption {assumption.id} (owner "
                f"{assumption.owner}) gives {_num(assumption.value)}; the engine uses {month}",
            ))
        elif bounds and not bounds[0] <= month <= bounds[1]:
            found.append((
                "authorization_month_differs_from_assumption",
                f"authorization_month is {month}, outside the range [{_num(bounds[0])}, "
                f"{_num(bounds[1])}] of assumption {assumption.id} (owner {assumption.owner})",
            ))
    if not spends_nothing(model):
        missing = [name for name, value in (("price_year", model.price_year),
                                            ("rate_basis", model.rate_basis)) if value is None]
        if missing:
            found.append((
                "price_basis_unstated",
                f"{' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} missing, so "
                f"it is not known what year's dollars the amounts are in or whether discount "
                f"rate {_num(model.discount_rate_value)} (assumption {model.discount_rate}) "
                "is real or nominal",
            ))
        escalated = [line for line in model.lines if line.escalation_rate]
        if model.rate_basis == "nominal" and model.horizon_years > 1 and not escalated:
            found.append((
                "nominal_rate_constant_dollars",
                f"rate_basis is nominal (discount rate {_num(model.discount_rate_value)}, "
                f"assumption {model.discount_rate}) over {model.horizon_years} years, and no "
                "cost line has an escalation_rate, so every year is costed in "
                + (f"{model.price_year} " if model.price_year is not None else "price-year ")
                + "dollars",
            ))
    if registry is None and not spends_nothing(model):
        found.append((
            "registry_not_loaded",
            "The source registry could not be loaded, so the deadline check "
            "(timeline_crosses_deadline) and the anchor checks (assessment_anchored_to_t5, "
            "assessment_anchor_not_in_registry) were NOT run. Their absence from this "
            "list means nothing",
        ))
    return found


def integrity_checks(
    model: CostModel,
    record: DecisionRecord | None = None,
    registry: SourceRegistry | None = None,
) -> list[dict]:
    """Findings about inputs the engine would otherwise drop, hold or replace silently.

    Checked once per scenario. Details of one flag that apply to the same scenarios
    are reported as one finding; a finding that does not hold for every scenario is
    prefixed with the scenarios it applies to. `record` is accepted so the call
    matches run_all(); no check reads it yet."""
    scenarios = _scenarios(model)
    every = [s.id for s in scenarios]
    where: dict[tuple[str, str], list[str]] = {}
    for flag, detail in _model_details(model, registry):
        where[(flag, detail)] = list(every)
    for scenario in scenarios:
        for key in _scenario_details(model, scenario, registry):
            where.setdefault(key, [])
            if scenario.id not in where[key]:
                where[key].append(scenario.id)

    grouped: dict[tuple[str, tuple[str, ...]], list[str]] = {}
    for (flag, detail), ids in where.items():
        grouped.setdefault((flag, tuple(ids)), []).append(detail)
    findings = []
    for flag in INTEGRITY_FLAGS:                      # stable order: by flag, then first seen
        for (name, ids), details in grouped.items():
            if name != flag:
                continue
            lead, fix = INTEGRITY_FLAGS[flag]
            evidence = lead + "; ".join(details) + "."
            if len(ids) < len(every):
                evidence = f"[scenario {'; '.join(ids)}] {evidence}"
            findings.append(finding(flag, evidence, fix))
    return findings


def run_with_integrity(
    model: CostModel,
    record: DecisionRecord | None = None,
    registry: SourceRegistry | None = None,
    class_table: dict | None = None,
) -> list[dict]:
    """Everything: the overspend checks, then the integrity checks. The command line
    prints this list."""
    return (
        run_all(model, record, registry, class_table)
        + integrity_checks(model, record, registry)
        # Per combination of choices, as the deadline flag itself is: an option that
        # moves the authorization month can cross a deadline the base month does not.
        + ([] if spends_nothing(model) else _per_combination(
            model, lambda view: deadlines_cleared_by_assumption(view, registry, record)))
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the overspend red-flag checks and the input integrity checks."
    )
    parser.add_argument("cost_model")
    parser.add_argument("--decision", default=None, help="decision record YAML")
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        model = load_cost_model(args.cost_model, args.decision)
        record = load_decision_record(args.decision) if args.decision else None
        registry = load_registry(args.registry) if Path(args.registry).is_file() else None
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    findings = run_with_integrity(model, record, registry)
    if args.json:
        print(json.dumps(findings, indent=2))
    elif not findings:
        print("No red flags.")
    else:
        for item in findings:
            print(f"[{item['flag']}]\n  evidence: {item['evidence']}\n  fix: {item['fix']}\n")
    if registry is None and not args.json:
        print(
            "note: no source registry found; the deadline and anchor checks were NOT run "
            "(see registry_not_loaded above)."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
