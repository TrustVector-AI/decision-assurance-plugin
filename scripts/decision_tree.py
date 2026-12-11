"""Decision tree engine: rollback EV, value of information, switch points. No network.

    uv run python -m scripts.decision_tree examples/quickstart/decision.yaml
    uv run python -m scripts.decision_tree examples/quickstart/decision.yaml --json

Terminal payoffs are NPVs from the cost engine, at P50 and at P80 cost. Validation
stops the run (exit 1) and lists every problem it found: a probability set that does
not sum to 1, an uncertainty given different probabilities at two chance nodes or
met twice on one path, a payoff that does not resolve to a cost model scenario, a
terminal whose cost model is not its option's cost_ref, a terminal whose scenario and
place in the tree disagree about an uncertainty (its probability applied twice, the
other outcome taken as given, or a payoff held fixed while the tree sweeps it), a
cost_ref or payoff_ref outside the record's folder, a basis that names a
source when the registry is missing or does not hold it, or terminal payoffs from
cost models in different currencies, over different horizon_years or at different
discount rates (NPVs on different bases are not comparable). Cost models with
different as_of dates do not stop the run; the result carries a warning.

Method:

* Rollback: a chance node is worth the probability-weighted value of its children;
  a decision node is worth its best child. Children within a relative tolerance of
  the best are a tie: every tied option is reported and none is preferred.
* Value of perfect information for an uncertainty: the expected value of deciding
  after its outcome is known, minus the expected value of deciding now. It is never
  negative; a negative result is an internal error and stops the run.
* Switch point: as one uncertainty's probability goes from 0 to 1 (its other
  outcomes rescaled in proportion), every probability at which the best option
  changes. Each option's value is piecewise linear in that probability, so the
  crossings are solved exactly, not sampled.
* Zero crossing: for each option, the probability at which its expected value
  changes sign. `all_options_negative` says when the best option is only the least
  negative.
* Options matrix: for each option, every outcome it can end in, with that outcome's
  probability, cost, NPV, headcount and authorization month from the cost engine.
  "Full program" is the outcome with the highest cost; "downside" is the outcome with
  the lowest NPV. P80 columns follow the choices the rollback makes at P80 cost.

    uv run python -m scripts.decision_tree <decision.yaml> --markdown
    uv run python -m scripts.decision_tree <decision.yaml> --out reports/<decision_id>

--out writes decision.json and decision.md into that folder. decision.json carries a
hash of the record and of every cost model it read, so the summary can refuse a
result that no longer matches its inputs. If the folder holds factcheck.json (or
--factcheck names one), a probability whose basis names a source is shown as
sourced only when a verdict there supports it.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import posixpath
import re
import sys
from pathlib import Path

from pydantic import ValidationError

from schemas.decision_record import (
    PROB_TOLERANCE,
    ChanceNode,
    DecisionNode,
    DecisionRecord,
    TerminalNode,
)
from schemas.loader import (
    inside_record_folder,
    load_decision_record,
    resolve_payoff_ref,
    split_payoff_ref,
)
from schemas.registry import DEFAULT_REGISTRY, SourceRegistry, load_registry
from schemas.verdict import FactCheckReport
from schemas.intake import MissingInputs
from schemas.loader import load_cost_model
from scripts.cost_engine import (
    PAYBACK_NEVER_NEGATIVE,
    break_even_arr,
    delay_sensitivity,
    evaluate,
    scenario_npv,
)

LEVELS = ("p50", "p80")
TIE_TOLERANCE = 1e-9
TIE_RELATIVE_TOLERANCE = 1e-13
SEGMENT_MIN_WIDTH = 1e-12
EVPI_EPSILON = 1e-6

# A criterion names a document only when it also says what state the document is in.
DOCUMENT_WORDS = (
    "letter", "memo", "contract", "quote", "report", "certificate", "agreement",
    "authorization", "authorisation", "approval", "plan", "package", "assessment",
    "sign-off", "requirement", "order", "award", "invoice", "statement",
)
DOCUMENT_STATES = (
    "signed", "countersigned", "received", "issued", "approved", "executed", "delivered",
    "submitted", "filed", "on file", "in hand", "written", "published", "granted",
    "awarded", "dated", "obtained", "completed", "accepted", "in place",
)
COMPARATORS = (
    "at least", "at most", "no more than", "no fewer than", "no less than", "not more than",
    "not less than", "more than", "fewer than", "less than", "greater than", "above",
    "below", "over", "under", "exceeds", "exceed", "exceeding", "equal to", "equals",
    "within", "up to", "minimum of", "maximum of",
)
_DOCUMENT_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(w) for w in DOCUMENT_WORDS) + r")s?\b"
)
_STATE_PATTERN = re.compile(r"\b(?:" + "|".join(re.escape(w) for w in DOCUMENT_STATES) + r")\b")
_COMPARED_NUMBER_PATTERN = re.compile(
    r"(?:[<>]=?|[≤≥=]|\b(?:" + "|".join(re.escape(w) for w in COMPARATORS) + r")\b)"
    r"\s*(?:[^\d\s]+\s+){0,2}?[$€£]?\s*\d"
)

MERMAID_RESERVED = frozenset({
    "end", "subgraph", "graph", "flowchart", "direction", "click", "style", "linkstyle",
    "classdef", "class", "default", "call", "href", "interpolate",
})
_MERMAID_ESCAPES = {
    '"': "'", "<": "#60;", ">": "#62;", "&": "#38;", "#": "#35;", "`": "#96;", "|": "#124;",
}


class TreeValidationError(ValueError):
    """Raised when the record cannot be evaluated. Carries every problem found."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


class TreeInternalError(RuntimeError):
    """A result that cannot be right (for example a negative value of information).
    The run stops; the figures must not be used."""


def tie_tolerance(*values: float) -> float:
    """How close two values must be to count as equal: relative to their size, so a
    tie between large payoffs is not broken by floating-point noise."""
    scale = max((abs(v) for v in values), default=0.0)
    return max(TIE_TOLERANCE, TIE_RELATIVE_TOLERANCE * scale)


# --- inputs: which files were read, and their hashes ------------------------------


def _model_path(reference: str) -> str:
    return posixpath.normpath(reference.replace("\\", "/"))


def cost_model_refs(record: DecisionRecord) -> list[dict]:
    """Every distinct cost model the record points at, by option cost_ref or by a
    terminal's payoff_ref, in first-use order, with what uses it."""
    found: dict[str, list[str]] = {}
    for option in record.options:
        if option.cost_ref:
            found.setdefault(_model_path(option.cost_ref), []).append(f"option {option.id}")
    for node in record.tree:
        if isinstance(node, TerminalNode):
            path = _model_path(split_payoff_ref(node.payoff_ref)[0])
            found.setdefault(path, []).append(f"terminal {node.id}")
    return [{"path": path, "used_by": used_by} for path, used_by in found.items()]


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def input_hashes(record: DecisionRecord, record_path: str | Path) -> tuple[dict, list[str]]:
    """({'record': {...}, 'cost_models': [...]}, problems). A cost model that does not
    exist is a problem, whether an option or a terminal points at it."""
    record_path = Path(record_path)
    problems: list[str] = []
    models = []
    for item in cost_model_refs(record):
        try:
            path = inside_record_folder(record_path, item["path"])
        except ValueError as error:
            # Not hashed: a file outside the record's folder is never opened.
            problems.append(f"cost model {item['path']} ({', '.join(item['used_by'])}): {error}")
            continue
        if not path.is_file():
            problems.append(
                f"cost model {item['path']} ({', '.join(item['used_by'])}) does not exist "
                f"next to the record"
            )
            continue
        models.append({**item, "sha256": file_sha256(path)})
    inputs = {
        "record": {"file": record_path.name, "sha256": file_sha256(record_path)},
        "cost_models": models,
    }
    return inputs, problems


def stale_inputs(inputs: dict | None, record: DecisionRecord, record_path: str | Path) -> list[str]:
    """Why a stored result no longer matches the files it was computed from."""
    if not inputs or "record" not in inputs:
        return ["it carries no input hashes (written by an older engine)"]
    current, problems = input_hashes(record, record_path)
    reasons = list(problems)
    if current["record"]["sha256"] != inputs["record"]["sha256"]:
        reasons.append(f"the decision record {Path(record_path).name} has changed since the engine ran")
    stored = {m["path"]: m["sha256"] for m in inputs.get("cost_models", [])}
    for model in current["cost_models"]:
        if model["path"] not in stored:
            reasons.append(f"cost model {model['path']} was not read by the engine run")
        elif stored[model["path"]] != model["sha256"]:
            reasons.append(f"cost model {model['path']} has changed since the engine ran")
    return reasons


# --- validation and payoffs -----------------------------------------------------


def _option_of_each_terminal(record: DecisionRecord) -> dict[str, str]:
    owner: dict[str, str] = {}

    def walk(node_id: str, option_id: str) -> None:
        node = record.node(node_id)
        if isinstance(node, TerminalNode):
            owner[node.id] = option_id
        for child in getattr(node, "children", []):
            walk(child, option_id)

    for option_id in record.root().children:
        walk(option_id, option_id)
    return owner


def probability_conflicts(record: DecisionRecord) -> list[str]:
    """An uncertainty linked to an assumption that states the same probability: the run
    stops when the two disagree, naming both values. Neither is chosen."""
    problems = []
    assumptions = {a.id: a for a in record.assumptions}
    for u in record.uncertainties:
        if u.assumption is None:
            continue
        a = assumptions.get(u.assumption)
        if a is None:
            problems.append(f"uncertainty {u.id} names assumption {u.assumption}, which this record "
                            "does not have")
            continue
        if u.p is None:
            # A null p is reported as Missing by the validator; there is nothing to
            # compare yet, and comparing would crash on None.
            continue
        low, high = a.range
        numeric = isinstance(low, (int, float)) and isinstance(high, (int, float))
        differs = a.value is not None and abs(a.value - u.p) > 1e-9
        outside = numeric and not (low <= u.p <= high)
        if differs or outside:
            stated = ", ".join(part for part in (
                f"value {a.value:g}" if a.value is not None else "",
                f"range {low:g} to {high:g}" if numeric else "") if part)
            problems.append(
                f"uncertainty {u.id} has p = {u.p:g}, but assumption {a.id} ({stated}) states the "
                f"same probability. The two conflict, so nothing was computed and neither value "
                f"was chosen. Reconcile them: {u.id} is owned by {u.owner}, {a.id} by {a.owner}; "
                f"{a.who_can_confirm} can confirm.")
    return problems


def record_problems(record: DecisionRecord, registry: SourceRegistry | None = None) -> list[str]:
    """Checks beyond the schema that need no payoffs."""
    problems: list[str] = list(probability_conflicts(record))
    if not record.tree:
        return problems + ["record has no tree"]
    for node in record.tree:
        if isinstance(node, ChanceNode):
            try:
                total = sum(record.branch_probabilities(node))
            except ValueError:
                # p is null: listed as Missing by the validator, not summed here.
                total = None
            if total is not None and abs(total - 1.0) > 1e-6:
                problems.append(f"chance node {node.id}: probabilities sum to {total:.6g}")
            sizes = {
                len(other.children)
                for other in record.tree
                if isinstance(other, ChanceNode) and other.uncertainty == node.uncertainty
            }
            if len(sizes) > 1:
                problems.append(
                    f"uncertainty {node.uncertainty}: chance nodes disagree on the number "
                    "of outcomes"
                )
    used = {n.uncertainty for n in record.tree if isinstance(n, ChanceNode)}
    for uncertainty in record.uncertainties:
        if uncertainty.id not in used:
            continue
        if not uncertainty.basis:
            problems.append(f"uncertainty {uncertainty.id}: no basis")
        elif uncertainty.basis.startswith("source:"):
            source_id = uncertainty.basis.split(":", 1)[1]
            if registry is None:
                problems.append(
                    f"uncertainty {uncertainty.id}: basis names source '{source_id}' but no "
                    "source registry was loaded, so it cannot be checked"
                )
            elif not registry.has(source_id):
                problems.append(
                    f"uncertainty {uncertainty.id}: basis source '{source_id}' is not in "
                    "the registry"
                )
    cost_refs = {o.id: _model_path(o.cost_ref) for o in record.options if o.cost_ref}
    try:
        owners = _option_of_each_terminal(record)
    except (KeyError, ValueError):
        owners = {}
    for node in record.tree:
        if not isinstance(node, TerminalNode) or owners.get(node.id) not in cost_refs:
            continue
        option_id = owners[node.id]
        model = _model_path(split_payoff_ref(node.payoff_ref)[0])
        if model != cost_refs[option_id]:
            problems.append(
                f"terminal {node.id}: its payoff comes from cost model {model}, which is "
                f"not option {option_id}'s cost_ref {cost_refs[option_id]}"
            )
    return problems


def validate(
    record: DecisionRecord,
    payoffs: dict[str, float],
    registry: SourceRegistry | None = None,
) -> None:
    """Checks beyond the schema. Raises TreeValidationError listing every problem."""
    problems: list[str] = []
    for node in record.tree:
        if isinstance(node, TerminalNode) and node.id not in payoffs:
            problems.append(f"terminal {node.id}: payoff {node.payoff_ref} did not resolve")
    problems += record_problems(record, registry)
    if problems:
        raise TreeValidationError(sorted(set(problems)))


def record_warnings(record: DecisionRecord, supported: set[str] | None = None) -> list[str]:
    """Things that do not stop the run but that the reader must be told."""
    warnings: list[str] = []
    used = {n.uncertainty for n in record.tree if isinstance(n, ChanceNode)}
    for uncertainty in record.uncertainties:
        if uncertainty.id not in used:
            warnings.append(
                f"uncertainty {uncertainty.id} is declared but no chance node uses it, so "
                "it has no effect on any figure"
            )
        elif uncertainty.basis.startswith("source:") and uncertainty.id not in (supported or set()):
            warnings.append(
                f"uncertainty {uncertainty.id}: its basis names {uncertainty.basis}, but no "
                "fact-check verdict supports the probability; treat it as an assumption"
            )
    return warnings


def supported_probabilities(
    record: DecisionRecord, factcheck_path: str | Path | None
) -> tuple[set[str], list[str]]:
    """Ids of uncertainties whose sourced probability a fact-check verdict supports.

    A verdict supports it when its claim_id is the uncertainty's id, its verdict is
    Supported, its source_id is the source the basis names, it states the record's
    probability in its quote, the source's own words (as a decimal or a percentage;
    a probability restated only in the rationale is the checker's words, not the
    source's, and does not count), it was
    not flagged as a changed source, and it does not wait on the user's confirmation.
    A verdict written for another value of the probability is not evidence for this
    one: change the probability and the fact check must be run again.
    Returns (ids, warnings).
    """
    if factcheck_path is None or not Path(factcheck_path).is_file():
        return set(), []
    try:
        report = FactCheckReport.model_validate(
            json.loads(Path(factcheck_path).read_text(encoding="utf-8"))
        )
    except (OSError, ValueError):
        return set(), [
            f"{Path(factcheck_path).name} could not be read as a fact-check report; it "
            "was not used"
        ]
    if report.decision_id != record.decision_id:
        return set(), [
            f"{Path(factcheck_path).name} is for decision '{report.decision_id}', not "
            f"'{record.decision_id}'; it was not used"
        ]
    supported: set[str] = set()
    warnings: list[str] = []
    for uncertainty in record.uncertainties:
        if not uncertainty.basis.startswith("source:"):
            continue
        source_id = uncertainty.basis.split(":", 1)[1]
        for verdict in report.verdicts:
            if verdict.claim_id != uncertainty.id:
                continue
            why = []
            if verdict.verdict.value != "Supported":
                why.append(f"its verdict is {verdict.verdict.value}")
            if verdict.source_id != source_id:
                why.append(f"it cites {verdict.source_id}, not {source_id}")
            if uncertainty.p is None:
                why.append("the record's p is null, so there is no value for the verdict to support")
            elif not states_probability(verdict.quote or "", uncertainty.p):
                why.append(f"its quote does not state p = {uncertainty.p:g}, the value in the "
                           "record (the rationale does not count: it holds the checker's words, "
                           "not the source's; a verdict for another value is not evidence for "
                           "this one; run the fact check again)")
            if verdict.source_changed:
                why.append("the source changed since it was last verified")
            status = getattr(verdict.check_status, "value", verdict.check_status)
            if status == "needs user confirmation":
                why.append("it waits on the user's confirmation")
            if why:
                if verdict.verdict.value == "Supported":
                    warnings.append(f"the fact check's verdict for {uncertainty.id} was not taken as "
                                    "checking its probability: " + "; ".join(why))
                continue
            supported.add(uncertainty.id)
    return supported, warnings


_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b|per\s+cent\b)", re.I)
_DECIMAL = re.compile(r"(?<![\d.])(0?\.\d+|1\.0+|0|1)(?![\d.])")


_STATED_CERTAINTY = re.compile(
    r"(?:\b(?:probability|likelihood|chance)\s+(?:of|is|was|=)|\bp\s*=)\s*([01])(?![\d.])", re.I)


def states_probability(text: str, p: float) -> bool:
    """True when the text gives p, as 0.8, .80, 80% or 80 percent.

    For p = 0 or p = 1 a bare 0 or 1 does not count: in a quote it is nearly always a
    section, phase or list number. Those two are stated by a percentage (0%, 100
    percent), by a figure written with a decimal point (1.0), or by a bare 0 or 1 that
    follows "probability of", "likelihood of", "chance of" or "p =".
    """
    values = [float(m) / 100 for m in _PERCENT.findall(text)]
    rest = _PERCENT.sub(" ", text)
    if abs(p) < 1e-9 or abs(p - 1.0) < 1e-9:
        values += [float(m) for m in _DECIMAL.findall(rest) if "." in m]
        values += [float(m) for m in _STATED_CERTAINTY.findall(rest)]
    else:
        values += [float(m) for m in _DECIMAL.findall(rest)]
    return any(abs(value - p) < 1e-9 for value in values)


def load_payoffs(record: DecisionRecord, record_path: str | Path) -> dict[str, dict[str, float]]:
    """Resolve every terminal's payoff_ref to an NPV at each level.

    Returns {'p50': {terminal_id: npv}, 'p80': {...}}. Raises TreeValidationError if
    any payoff does not resolve to a cost model scenario.
    """
    payoffs: dict[str, dict[str, float]] = {level: {} for level in LEVELS}
    problems = []
    currencies: dict[str, list[str]] = {}
    models: dict[str, dict] = {}
    for node in record.tree:
        if not isinstance(node, TerminalNode):
            continue
        try:
            model, scenario = resolve_payoff_ref(record_path, node.payoff_ref)
        except (OSError, ValueError) as error:
            problems.append(f"terminal {node.id}: {error}")
            continue
        currencies.setdefault(model.currency, []).append(node.id)
        path = _model_path(split_payoff_ref(node.payoff_ref)[0])
        models.setdefault(path, {"model": model, "terminals": []})["terminals"].append(node.id)
        for level in LEVELS:
            payoffs[level][node.id] = scenario_npv(model, scenario, level)
    if len(currencies) > 1:
        listed = "; ".join(f"{code}: {', '.join(ids)}" for code, ids in sorted(currencies.items()))
        problems.append(
            f"terminal payoffs are in different currencies ({listed}). Payoffs in different "
            "currencies cannot be compared. Restate the cost models in one currency, with the "
            "exchange rate as an owned assumption in the models that were converted.")
    problems += payoff_basis_problems(models)
    if problems:
        raise TreeValidationError(problems)
    return payoffs


def _fmt_rate(value: float) -> str:
    return f"{value * 100:.6g}%"


def _models_by(models: dict[str, dict], key) -> dict:
    """{value: ['costs/A.yaml (terminals A1, A2)', ...]} for each distinct model."""
    grouped: dict = {}
    for path, item in models.items():
        grouped.setdefault(key(item["model"]), []).append(
            f"{path} (terminal{'s' if len(item['terminals']) > 1 else ''} "
            f"{', '.join(item['terminals'])})")
    return grouped


def payoff_basis_problems(models: dict[str, dict]) -> list[str]:
    """Each terminal's payoff is an NPV from its own cost model. NPVs over different
    horizons or at different discount rates are not comparable: the option with the
    longer horizon or lower rate can win on that alone. `models` maps each distinct
    model path to {'model': CostModel, 'terminals': [ids]}; a model shared by several
    terminals counts once."""
    problems = []
    horizons = _models_by(models, lambda m: m.horizon_years)
    if len(horizons) > 1:
        listed = "; ".join(f"{years} years: {', '.join(paths)}"
                           for years, paths in sorted(horizons.items()))
        problems.append(
            f"terminal payoffs come from cost models with different horizon_years ({listed}). "
            "NPVs over different horizons cannot be compared: the longer horizon can win on "
            "its length alone. Restate every cost model on one common horizon.")
    rates = _models_by(models, lambda m: round(m.discount_rate_value, 12))
    if len(rates) > 1:
        listed = "; ".join(f"{_fmt_rate(rate)}: {', '.join(paths)}"
                           for rate, paths in sorted(rates.items()))
        problems.append(
            f"terminal payoffs come from cost models with different discount rates ({listed}). "
            "NPVs at different discount rates cannot be compared: the lower rate can win on "
            "that alone. Use one discount rate in every cost model, stated as an owned "
            "assumption.")
    return problems


def payoff_basis_warnings(record: DecisionRecord, record_path: str | Path) -> list[str]:
    """Cost models whose as_of dates differ: the run goes on, but the payoffs were priced
    at different times, so the comparison says so."""
    models: dict[str, dict] = {}
    for node in record.tree:
        if not isinstance(node, TerminalNode):
            continue
        try:
            model, _ = resolve_payoff_ref(record_path, node.payoff_ref)
        except (OSError, ValueError):
            continue                                    # load_payoffs reports it
        path = _model_path(split_payoff_ref(node.payoff_ref)[0])
        models.setdefault(path, {"model": model, "terminals": []})["terminals"].append(node.id)
    dates = _models_by(models, lambda m: m.as_of.isoformat() if m.as_of else "no as_of")
    if len(dates) < 2:
        return []
    listed = "; ".join(f"{date}: {', '.join(paths)}" for date, paths in sorted(dates.items()))
    return [
        f"the terminal payoffs come from cost models priced at different dates ({listed}). "
        "Prices and rates may have moved between those dates; bring the older models up to "
        "date, or confirm their figures still hold, before relying on the comparison"]


def payoff_scenario_problems(record: DecisionRecord, record_path: str | Path) -> list[str]:
    """A terminal whose scenario and place in the tree disagree about an uncertainty.

    Revenue whose p_stage is written as an uncertainty U is multiplied by U's probability
    in a scenario that does not take U as `given`. The tree applies that probability too,
    at a chance node on U. So for every terminal and every such U:

    * under a chance node on U, the scenario must take U as given, or the probability is
      applied twice;
    * what it takes as given must be the branch the terminal sits on (the first child of
      a chance node is the outcome that has the uncertainty's p, i.e. U true);
    * not under a chance node on U, while another chance node resolves U, the payoff
      would be held fixed as U's probability is swept: the value of information and the
      switch points would move the other options and leave this one where it is.

    A terminal that does not resolve to a model and scenario is skipped here;
    load_payoffs reports it.
    """
    if not record.tree:
        return []
    problems: list[str] = []
    swept: dict[str, list[str]] = {}
    for node in record.tree:
        if isinstance(node, ChanceNode):
            swept.setdefault(node.uncertainty, []).append(node.id)

    def walk(node_id: str, above: dict[str, tuple[str, bool]]) -> None:
        node = record.node(node_id)
        if isinstance(node, TerminalNode):
            check(node, above)
        elif isinstance(node, ChanceNode):
            for index, child in enumerate(node.children):
                walk(child, {**above, node.uncertainty: (node.id, index == 0)})
        else:
            for child in node.children:
                walk(child, above)

    def check(node: TerminalNode, above: dict[str, tuple[str, bool]]) -> None:
        try:
            model, scenario_id = resolve_payoff_ref(record_path, node.payoff_ref)
        except (OSError, ValueError):
            return
        path = split_payoff_ref(node.payoff_ref)[0]
        scenario = model.scenario(scenario_id)
        if scenario.revenue == "all":
            counted = list(model.revenue)
        elif scenario.revenue == "none":
            counted = []
        else:
            counted = [rev for rev in model.revenue if rev.id in scenario.revenue]
        hanging: dict[str, list[str]] = {}
        for rev in counted:
            if rev.p_stage_uncertainty:
                hanging.setdefault(rev.p_stage_uncertainty, []).append(rev.id)

        def settled(uncertainty: str, outcome: bool) -> str:
            return (f"{path}#npv_if_{'' if outcome else 'not_'}{uncertainty}, or at a scenario "
                    f"of that model with `given: {{{uncertainty}: {'true' if outcome else 'false'}}}`")

        for uncertainty, (chance_id, is_true) in above.items():
            outcome = scenario.given.get(uncertainty)
            branch = "true (its first child)" if is_true else "false"
            if outcome is None and uncertainty in hanging:
                problems.append(
                    f"terminal {node.id}: it sits under chance node {chance_id}, on the branch "
                    f"where uncertainty {uncertainty} is {branch}, but its payoff "
                    f"{node.payoff_ref} still multiplies revenue {', '.join(hanging[uncertainty])} "
                    f"by the probability of {uncertainty}, so that probability would be applied "
                    f"twice. Point it at {settled(uncertainty, is_true)}.")
            elif outcome is not None and outcome != is_true:
                problems.append(
                    f"terminal {node.id}: it sits under chance node {chance_id}, on the branch "
                    f"where uncertainty {uncertainty} is {branch}, but its payoff "
                    f"{node.payoff_ref} takes {uncertainty} as {'true' if outcome else 'false'}. "
                    f"Point it at {settled(uncertainty, is_true)}; or, if the branches are "
                    f"listed the other way round, put the child where {uncertainty} is true "
                    f"first in the children of {chance_id}.")
        for uncertainty, revenue_ids in hanging.items():
            if uncertainty in above or uncertainty not in swept or uncertainty in scenario.given:
                continue
            problems.append(
                f"terminal {node.id}: its payoff {node.payoff_ref} multiplies revenue "
                f"{', '.join(revenue_ids)} by the probability of uncertainty {uncertainty}, but "
                f"the terminal is not under a chance node on {uncertainty}, while chance node "
                f"{_and(swept[uncertainty])} resolves it elsewhere in the tree. The value of "
                f"information and the switch points for {uncertainty} would move the other "
                f"options and hold this payoff fixed. Put a chance node on {uncertainty} above "
                f"it, with one terminal pointing at {path}#npv_if_{uncertainty} and one at "
                f"{path}#npv_if_not_{uncertainty} (or at scenarios of that model with "
                f"`given: {{{uncertainty}: true}}` and `given: {{{uncertainty}: false}}`).")

    walk(record.root().id, {})
    return problems


# --- probabilities --------------------------------------------------------------


def outcome_probabilities(record: DecisionRecord, uncertainty_id: str) -> list[float]:
    """Probabilities of an uncertainty's outcomes, read from its first chance node."""
    for node in record.tree:
        if isinstance(node, ChanceNode) and node.uncertainty == uncertainty_id:
            return record.branch_probabilities(node)
    p = record.uncertainty(uncertainty_id).p
    return [p, 1.0 - p]


def with_first_probability(base: list[float], p: float) -> list[float]:
    """Set the first outcome to p and rescale the others so the set still sums to 1."""
    rest = base[1:]
    rest_total = sum(rest)
    if rest_total <= 0:
        return [p] + [(1.0 - p) / len(rest)] * len(rest)
    return [p] + [(1.0 - p) * value / rest_total for value in rest]


def _branch_probabilities(
    record: DecisionRecord, node: ChanceNode, overrides: dict[str, list[float]]
) -> list[float]:
    if node.uncertainty in overrides:
        vector = overrides[node.uncertainty]
        if len(vector) != len(node.children):
            raise TreeValidationError(
                [f"chance node {node.id}: {len(vector)} probabilities for "
                 f"{len(node.children)} children"]
            )
        return vector
    return record.branch_probabilities(node)


# --- rollback -------------------------------------------------------------------


def rollback(
    record: DecisionRecord,
    payoffs: dict[str, float],
    overrides: dict[str, list[float]] | None = None,
) -> dict:
    """Fold the tree back from its terminals.

    Returns {'values': {node_id: value}, 'options': {option_id: ev}, 'best': option_id,
    'ev': value of the root, 'choices': {decision_node_id: chosen child},
    'ties': {decision_node_id: [tied children]}, 'best_set': [tied best options]}.

    Children within tie_tolerance of the best are tied. 'choices' and 'best' then
    name the tied child whose id sorts first, so the answer never depends on the
    order the record lists them in; 'ties' and 'best_set' name all of them.
    """
    overrides = overrides or {}
    values: dict[str, float] = {}
    choices: dict[str, str] = {}
    ties: dict[str, list[str]] = {}

    def value_of(node_id: str) -> float:
        node = record.node(node_id)
        if isinstance(node, TerminalNode):
            result = payoffs[node.id]
        elif isinstance(node, ChanceNode):
            probabilities = _branch_probabilities(record, node, overrides)
            result = sum(p * value_of(child) for p, child in zip(probabilities, node.children))
        else:
            child_values = [(value_of(child), child) for child in node.children]
            best_value = max(v for v, _ in child_values)
            tolerance = tie_tolerance(best_value)
            tied = sorted(c for v, c in child_values if v >= best_value - tolerance)
            choices[node.id] = tied[0]
            if len(tied) > 1:
                ties[node.id] = tied
            result = best_value
        values[node_id] = result
        return result

    root = record.root()
    ev = value_of(root.id)
    return {
        "values": values,
        "options": {child: values[child] for child in root.children},
        "best": choices[root.id],
        "ev": ev,
        "choices": choices,
        "ties": ties,
        "best_set": ties.get(root.id, [choices[root.id]]),
    }


# --- value of information ---------------------------------------------------------


def evpi(record: DecisionRecord, payoffs: dict[str, float], uncertainty_id: str) -> float:
    """Expected value of perfect information on one uncertainty. Never negative."""
    base = rollback(record, payoffs)["ev"]
    probabilities = outcome_probabilities(record, uncertainty_id)
    informed = 0.0
    for index, probability in enumerate(probabilities):
        known = [1.0 if i == index else 0.0 for i in range(len(probabilities))]
        informed += probability * rollback(record, payoffs, {uncertainty_id: known})["ev"]
    value = informed - base
    scale = max([abs(informed), abs(base), *(abs(v) for v in payoffs.values())], default=0.0)
    # Probabilities may be off by PROB_TOLERANCE, which moves a value by that share of it.
    epsilon = max(EVPI_EPSILON, 4 * PROB_TOLERANCE * scale)
    if value < -epsilon:
        raise TreeInternalError(
            f"the value of information for {uncertainty_id} came out negative "
            f"({value:,.6g}); knowing an answer cannot be worth less than nothing, so the "
            "tree or its probabilities are inconsistent and no figure from this run "
            "should be used"
        )
    if value <= tie_tolerance(scale):
        return 0.0
    return value


def used_uncertainties(record: DecisionRecord) -> list[str]:
    seen: list[str] = []
    for node in record.tree:
        if isinstance(node, ChanceNode) and node.uncertainty not in seen:
            seen.append(node.uncertainty)
    return seen


def evpi_table(record: DecisionRecord, payoffs: dict[str, float]) -> list[dict]:
    """EVPI for every uncertainty in the tree, highest first, with who can confirm it."""
    rows = []
    for uncertainty_id in used_uncertainties(record):
        u = record.uncertainty(uncertainty_id)
        rows.append(
            {
                "uncertainty": u.id,
                "name": u.name,
                "p": u.p,
                "basis": u.basis,
                "evpi": evpi(record, payoffs, u.id),
                "who_can_confirm": u.who_can_confirm,
                "evidence_needed": u.evidence_needed,
            }
        )
    rows.sort(key=lambda row: (-row["evpi"], row["uncertainty"]))
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    return rows


# --- one uncertainty swept from 0 to 1 ----------------------------------------------


def linear_pieces(
    record: DecisionRecord, payoffs: dict[str, float], uncertainty_id: str
) -> list[tuple[float, dict[str, float], float, dict[str, float]]]:
    """Split [0, 1] into pieces on which every option's value is a straight line.

    Returns [(low, values at low, high, values at high)], in order. With the
    uncertainty met at most once on a path, an option's value is convex and piecewise
    linear in the probability (it bends only where a nested decision changes its
    choice), so a midpoint that lies on the chord proves the whole piece is straight.
    """
    base = outcome_probabilities(record, uncertainty_id)

    def values_at(p: float) -> dict[str, float]:
        overrides = {uncertainty_id: with_first_probability(base, p)}
        return rollback(record, payoffs, overrides)["options"]

    pieces: list[tuple[float, dict[str, float], float, dict[str, float]]] = []

    def split(low: float, at_low: dict, high: float, at_high: dict) -> None:
        middle = (low + high) / 2.0
        at_middle = values_at(middle)
        straight = all(
            abs(at_middle[o] - (at_low[o] + at_high[o]) / 2.0)
            <= 4 * tie_tolerance(at_low[o], at_high[o], at_middle[o])
            for o in at_low
        )
        if straight or high - low <= SEGMENT_MIN_WIDTH:
            pieces.append((low, at_low, high, at_high))
        else:
            split(low, at_low, middle, at_middle)
            split(middle, at_middle, high, at_high)

    split(0.0, values_at(0.0), 1.0, values_at(1.0))
    return pieces


def switch_points(
    record: DecisionRecord, payoffs: dict[str, float], uncertainty_id: str
) -> list[dict]:
    """Probabilities (of the first outcome) at which the best option changes.

    Each row reads as the probability rises: 'below' is best under p_switch, 'above'
    is best over it. Every crossing is found, however close two of them are.
    """
    options = list(record.root().children)
    points: list[dict] = []
    lead: str | None = None

    def switch(p: float, below: str, above: str) -> None:
        points.append({"uncertainty": uncertainty_id, "p_switch": p, "below": below, "above": above})

    for low, at_low, high, at_high in linear_pieces(record, payoffs, uncertainty_id):
        slope = {o: at_high[o] - at_low[o] for o in options}
        tolerance = tie_tolerance(*at_low.values(), *at_high.values())
        top = max(at_low.values())
        front = [o for o in options if at_low[o] >= top - tolerance]
        steepest = max(slope[o] for o in front)
        leaders = sorted(o for o in front if slope[o] >= steepest - 2 * tolerance)
        if lead is None:
            lead = leaders[0]
        elif lead not in leaders:
            switch(low, lead, leaders[0])
            lead = leaders[0]
        position = 0.0
        while True:
            crossings = []
            for o in options:
                gain = slope[o] - slope[lead]
                if o == lead or gain <= 2 * tolerance:
                    continue
                gap = (at_low[lead] + slope[lead] * position) - (at_low[o] + slope[o] * position)
                crossings.append((position + max(gap, 0.0) / gain, o))
            if not crossings:
                break
            first = min(at for at, _ in crossings)
            if first >= 1.0 - 1e-12:
                break  # at the end of the piece: the next piece decides
            overtaker = sorted((-slope[o], o) for at, o in crossings if at <= first + 1e-12)[0][1]
            switch(low + first * (high - low), lead, overtaker)
            lead, position = overtaker, first
    return points


def switch_table(record: DecisionRecord, payoffs: dict[str, float]) -> list[dict]:
    rows = []
    for uncertainty_id in used_uncertainties(record):
        u = record.uncertainty(uncertainty_id)
        found = switch_points(record, payoffs, uncertainty_id)
        for point in found:
            point.update(
                name=u.name,
                current_p=u.p,
                who_can_confirm=u.who_can_confirm,
                evidence_needed=u.evidence_needed,
            )
        rows.extend(found)
    return rows


def zero_crossings(
    record: DecisionRecord, payoffs: dict[str, float], uncertainty_id: str
) -> dict[str, list[dict]]:
    """For each option, the probabilities at which its expected value changes sign.

    {'option': [{'p': 0.55, 'direction': 'up'}]}: 'up' means the value is negative
    below p and positive above it; 'down' is the reverse. An empty list means the
    value keeps one sign (or is zero) at every probability.
    """
    pieces = linear_pieces(record, payoffs, uncertainty_id)
    found: dict[str, list[dict]] = {}
    for option in record.root().children:
        points = [(pieces[0][0], pieces[0][1][option])] + [(p[2], p[3][option]) for p in pieces]
        tolerance = tie_tolerance(*(v for _, v in points))
        crossings: list[dict] = []
        last_sign = 0
        previous_p, previous_v = points[0]
        for p, v in points:
            sign = 0 if abs(v) <= tolerance else (1 if v > 0 else -1)
            if sign != 0:
                if last_sign not in (0, sign):
                    if abs(previous_v) <= tolerance:
                        at = previous_p
                    else:
                        at = previous_p + (p - previous_p) * (0.0 - previous_v) / (v - previous_v)
                    crossings.append({"p": at, "direction": "up" if sign > 0 else "down"})
                last_sign = sign
            previous_p, previous_v = p, v
        found[option] = crossings
    return found


def zero_crossing_table(record: DecisionRecord, payoffs: dict[str, float]) -> list[dict]:
    """One row per option and uncertainty: its value now, and where it crosses zero."""
    names = {o.id: o.name for o in record.options}
    now = rollback(record, payoffs)["options"]
    rows = []
    for uncertainty_id in used_uncertainties(record):
        u = record.uncertainty(uncertainty_id)
        crossings = zero_crossings(record, payoffs, uncertainty_id)
        for option_id in record.root().children:
            rows.append(
                {
                    "option": option_id,
                    "name": names.get(option_id, option_id),
                    "uncertainty": uncertainty_id,
                    "current_p": u.p,
                    "ev_now": now[option_id],
                    "crossings": crossings[option_id],
                }
            )
    return rows


# --- gates ----------------------------------------------------------------------


def is_measurable(criterion: str) -> tuple[bool, str]:
    """A criterion is measurable if it names an ISO date, a number with a comparator
    ("above 3", "at least 2", ">= 10%"), or a document together with its state
    ("signed letter received", "2 written quotes on file").

    This is a wording check, not a judgment: it catches criteria with nothing to
    measure. A bare digit ("phase 2") or a document word used loosely ("in order
    to", "planning") no longer passes. The skill still reads each criterion.
    """
    text = criterion.lower()
    for written in re.findall(r"\d{4}-\d{2}-\d{2}", text):
        try:
            datetime.date.fromisoformat(written)
        except ValueError:
            continue                # 2027-13-45 looks like a date and is not one
        return True, "date"
    if _COMPARED_NUMBER_PATTERN.search(text):
        return True, "number"
    if _DOCUMENT_PATTERN.search(text) and _STATE_PATTERN.search(text):
        return True, "document"
    return False, "none"


def check_gates(record: DecisionRecord) -> list[dict]:
    rows = []
    for gate in record.gates:
        owned = bool(gate.owner and gate.owner.strip())
        for kind, criteria in (("proceed_if", gate.proceed_if), ("pause_if", gate.pause_if)):
            for criterion in criteria:
                measurable, measure = is_measurable(criterion)
                issues = []
                if not measurable:
                    issues.append("not measurable: name a number, a date or a document")
                if not owned:
                    issues.append("gate has no owner")
                rows.append(
                    {
                        "gate": gate.id,
                        "when": gate.when,
                        "owner": gate.owner,
                        "kind": kind,
                        "criterion": criterion,
                        "measure": measure,
                        "measurable": measurable,
                        "owned": owned,
                        "issues": issues,
                    }
                )
        if not gate.proceed_if and not gate.pause_if:
            rows.append(
                {
                    "gate": gate.id, "when": gate.when, "owner": gate.owner, "kind": "none",
                    "criterion": "", "measure": "none", "measurable": False, "owned": owned,
                    "issues": ["gate has no criteria"],
                }
            )
    return rows


# --- qualitative criteria ----------------------------------------------------------

QUALITATIVE_NOTE = (
    "Scores run from 1 (worst) to 5 (best) and are judgments owned by the people named. "
    "They are not converted to money and are not added to expected value."
)


def qualitative_matrix(record: DecisionRecord, ev_best: dict[str, list[str]]) -> dict | None:
    """The record's qualitative criteria as a matrix, option by criterion, and a Tension
    note when the option that is best on the scores is not the one that is best on
    expected value. `ev_best` holds the best option ids at each cost level."""
    if not record.qualitative_criteria:
        return None
    options = [option.id for option in record.options]
    rows, unscored = [], []
    for criterion in record.qualitative_criteria:
        cells = {}
        for option in options:
            given = criterion.scores.get(option)
            cells[option] = given.model_dump() if given else None
            if given is None:
                unscored.append(f"{criterion.criterion} ({option})")
        rows.append({"criterion": criterion.criterion, "scores": cells})
    result = {"options": options, "criteria": rows, "complete": not unscored,
              "not_scored": unscored, "note": QUALITATIVE_NOTE, "totals": None,
              "best": None, "tension": None}
    if unscored or not options:
        return result
    totals = {option: sum(row["scores"][option]["score"] for row in rows) for option in options}
    top = max(totals.values())
    best = [option for option in options if totals[option] == top]
    result["totals"] = totals
    result["mean"] = {option: totals[option] / len(rows) for option in options}
    result["best"] = best
    tension = {}
    for level, ev_options in ev_best.items():
        if set(ev_options) & set(best):
            continue
        ev_option, top_option = ev_options[0], best[0]
        drivers = sorted(
            ({"criterion": row["criterion"],
              "score_of_best_on_expected_value": row["scores"][ev_option]["score"],
              "score_of_best_on_scores": row["scores"][top_option]["score"],
              "gap": row["scores"][top_option]["score"] - row["scores"][ev_option]["score"]}
             for row in rows
             if row["scores"][top_option]["score"] > row["scores"][ev_option]["score"]),
            key=lambda item: (-item["gap"], item["criterion"]))
        tension[level] = {
            "best_on_expected_value": ev_option, "best_on_scores": top_option,
            "score_totals": {ev_option: totals[ev_option], top_option: totals[top_option]},
            "drivers": drivers,
            "text": f"Tension at {level.upper()} cost: {ev_option} is best on expected value, "
                    f"{top_option} is best on the qualitative scores "
                    f"({totals[top_option]} against {totals[ev_option]} over {len(rows)} criteria). "
                    "The criteria that drive the difference: "
                    + "; ".join(f"{item['criterion']} ({top_option} {item['score_of_best_on_scores']}, "
                                f"{ev_option} {item['score_of_best_on_expected_value']})"
                                for item in drivers) + ".",
        }
    result["tension"] = tension or None
    return result


def generated_gates(record: DecisionRecord, record_path: str | Path | None) -> list[dict]:
    """A gate criterion written by the tool: the break-even ARR between the two options,
    when the record has exactly two options and each has a cost model."""
    with_models = [option for option in record.options if option.cost_ref]
    if record_path is None or len(record.options) != 2 or len(with_models) != 2:
        return []
    first, second = with_models
    row = {"gate": "generated", "kind": "proceed_if", "generated": True,
           "options": [first.id, second.id], "measurable": True, "issues": []}
    try:
        found = break_even_arr(
            load_cost_model(inside_record_folder(record_path, first.cost_ref), record_path),
            load_cost_model(inside_record_folder(record_path, second.cost_ref), record_path))
    except (OSError, ValueError, KeyError) as error:
        row.update({"criterion": "Break-even ARR between the two options could not be computed: "
                                 + str(error).splitlines()[0],
                    "measurable": False, "break_even": None,
                    "issues": ["break-even not computed"]})
        return [row]
    p50, p80 = found["p50"], found["p80"]
    if p50["arr"] is None:
        text = "No break-even ARR at P50 cost: " + p50["note"]
        row["measurable"] = False
    else:
        text = (f"ARR forecast above {p50['arr']:,.0f} a year at P50 cost"
                + (f" ({p80['arr']:,.0f} at P80 cost)" if p80["arr"] is not None
                   else " (no break-even at P80 cost)")
                + f": above it {p50['higher_npv_above']} has the higher NPV, "
                  f"below it {p50['higher_npv_below']}")
    row.update({"criterion": text, "break_even": {
        "p50": p50, "p80": p80, "bounds": found["bounds"], "method": found["method"],
        "authorization_month": found["authorization_month"],
        "revenue_starts_in_month": found["revenue_starts_in_month"],
        "cumulative_cost_crossover": found["cumulative_cost_crossover"]}})
    return [row]


# --- numbers as text ---------------------------------------------------------------


def probability_digits(value: float, minimum: int = 2) -> int:
    """Decimals needed to print a probability honestly: exact up to 4 places, and
    never as 0 or 1 when it lies strictly between them."""
    for digits in range(minimum, 13):
        shown = float(f"{value:.{digits}f}")
        if 0.0 < value < 1.0 and shown in (0.0, 1.0):
            continue
        if digits >= 4 or abs(shown - value) <= 5e-10:
            return digits
    return 12


def fmt_p(value: float, minimum: int = 2) -> str:
    return f"{value:.{probability_digits(value, minimum)}f}"


def fmt_p_pair(value: float, reference: float, minimum: int = 2) -> tuple[str, str]:
    """Print two probabilities with the same number of decimals, enough to tell them
    apart when they differ ("0.354" and "0.350", never "0.35" and "0.35")."""
    digits = max(minimum, probability_digits(reference, minimum))
    while digits < 12:
        shown = f"{value:.{digits}f}"
        at_edge = 0.0 < value < 1.0 and float(shown) in (0.0, 1.0)
        same = abs(value - reference) > 1e-9 and shown == f"{reference:.{digits}f}"
        if not at_edge and not same:
            break
        digits += 1
    return f"{value:.{digits}f}", f"{reference:.{digits}f}"


def fmt_p_set(values: list[float]) -> list[str]:
    digits = max(probability_digits(v) for v in values)
    return [f"{v:.{digits}f}" for v in values]


def fmt_pct(value: float) -> str:
    """A share as a percentage, never 0% or 100% when it lies strictly between."""
    for digits in range(0, 7):
        text = f"{value:.{digits}%}"
        if 0.0 < value < 1.0 and float(text.rstrip("%")) in (0.0, 100.0):
            continue
        return text
    return f"{value:.6%}"


def _n(value: float | None, digits: int = 0) -> str:
    if value is None:
        return "n/a"
    text = f"{value:,.{digits}f}"
    return text[1:] if text.startswith("-") and not text.strip("-0.,") else text


def money_digits(values: list[float]) -> int:
    """Decimals needed so that two different amounts never print the same."""
    for digits in (0, 2, 4):
        shown: dict[str, float] = {}
        clash = False
        for value in values:
            text = _n(value, digits)
            if text in shown and abs(shown[text] - value) > tie_tolerance(value, shown[text]):
                clash = True
                break
            shown.setdefault(text, value)
        if not clash:
            return digits
    return 6


def _cell(text: str) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def _and(items: list[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# --- Mermaid --------------------------------------------------------------------


def _label(text: str) -> str:
    """Text that is safe inside a quoted Mermaid label: one line, with the characters
    Mermaid or HTML would act on replaced by Mermaid's numeric entity codes."""
    flat = " ".join(str(text).split())
    return "".join(_MERMAID_ESCAPES.get(ch, ch) for ch in flat)


def mermaid_ids(record: DecisionRecord) -> dict[str, str]:
    """A Mermaid-safe id for every node. A record id is kept when it is a plain word
    and not a Mermaid keyword; otherwise the node gets a synthetic id (n1, n2, ...)
    and its real id is shown in the label only."""
    taken = {n.id for n in record.tree}
    ids: dict[str, str] = {}
    counter = 0
    for node in record.tree:
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", node.id) and node.id.lower() not in MERMAID_RESERVED:
            ids[node.id] = node.id
            continue
        while True:
            counter += 1
            candidate = f"n{counter}"
            if candidate not in taken:
                break
        taken.add(candidate)
        ids[node.id] = candidate
    return ids


def render_mermaid(record: DecisionRecord, result: dict, level: str = "p50") -> str:
    """Render the tree as a Mermaid flowchart, with EVs, probabilities and the best
    path, inside a titled box that says which cost level the values are at."""
    option_names = {o.id: o.name for o in record.options}
    ids = mermaid_ids(record)
    box = "tree_values"
    while box in ids.values():
        box += "_"
    lines = [
        "flowchart LR",
        f'    subgraph {box}["Expected values and best path at {level.upper()} cost"]',
        "    direction LR",
    ]
    for node in record.tree:
        value = result["values"][node.id]
        if isinstance(node, DecisionNode):
            lines.append(f'    {ids[node.id]}["{_label(node.id)}<br/>EV {_n(value)}"]')
        elif isinstance(node, ChanceNode):
            name = record.uncertainty(node.uncertainty).name
            if len(node.children) == 2:
                branches = f"if true: {node.children[0]}; if not: {node.children[1]}"
            else:
                branches = "outcomes in order: " + ", ".join(node.children)
            lines.append(
                f'    {ids[node.id]}(("{_label(node.id)}<br/>{_label(name)}<br/>'
                f'{_label(branches)}<br/>EV {_n(value)}"))'
            )
        else:
            lines.append(f'    {ids[node.id]}(["{_label(node.id)}<br/>{_n(value)}"])')
    for node in record.tree:
        if isinstance(node, DecisionNode):
            tied = result.get("ties", {}).get(node.id, [])
            chosen = tied or [result["choices"][node.id]]
            for child in node.children:
                arrow = "==>" if child in chosen else "-->"
                label = _label(option_names.get(child, child))
                lines.append(f'    {ids[node.id]} {arrow}|"{label}"| {ids[child]}')
        elif isinstance(node, ChanceNode):
            shown = fmt_p_set(record.branch_probabilities(node))
            for probability, child in zip(shown, node.children):
                lines.append(f'    {ids[node.id]} -->|"p = {probability}"| {ids[child]}')
    lines.append("    end")
    return "\n".join(lines)


# --- options matrix ---------------------------------------------------------------


def terminal_probabilities(
    record: DecisionRecord, node_id: str, choices: dict[str, str]
) -> list[tuple[str, float]]:
    """(terminal id, probability of ending there) for everything below a node. At a
    nested decision node the path follows the child the rollback chose."""
    node = record.node(node_id)
    if isinstance(node, TerminalNode):
        return [(node.id, 1.0)]
    if isinstance(node, DecisionNode):
        return terminal_probabilities(record, choices[node.id], choices)
    reached: list[tuple[str, float]] = []
    for probability, child in zip(record.branch_probabilities(node), node.children):
        for terminal, below in terminal_probabilities(record, child, choices):
            reached.append((terminal, probability * below))
    return reached


def options_matrix(record: DecisionRecord, record_path: str | Path, rolled: dict) -> list[dict]:
    """One row per option: what it costs, earns, needs and risks in each outcome.

    'outcomes' follow the choices made at P50 cost and 'outcomes_p80' those made at
    P80 cost. They are the same list unless a nested decision picks a different
    child at P80; every P80 figure in the row comes from 'outcomes_p80'.
    """
    names = {o.id: o.name for o in record.options}
    cache: dict[tuple[str, str], dict] = {}

    def outcome(terminal_id: str, probability: float) -> dict:
        node = record.node(terminal_id)
        model, scenario = resolve_payoff_ref(record_path, node.payoff_ref)
        key = (node.payoff_ref.split("#")[0], scenario)
        if key not in cache:
            result = evaluate(model, scenario)
            slip = delay_sensitivity(model, scenario, (6,))
            result["_slip"] = slip[0]["cost_of_delay_per_month"] if slip else None
            cache[key] = result
        r = cache[key]
        return {
            "terminal": terminal_id,
            "scenario": scenario,
            "description": r["description"],
            "probability": probability,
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
            "payback_note_p50": r["payback_note"]["p50"],
            "peak_fte": r["staffing"]["peak_fte"],
            "steady_state_fte": r["staffing"]["steady_state_fte"],
            "fte_months": r["staffing"]["fte_months"],
            "expected_risk_cost": r["risk"]["expected_cost"],
            "expected_delay_months": r["risk"]["expected_delay_months"],
            "contingency_p50": r["risk"]["contingency_p50"],
            "cost_of_delay_per_month": r["_slip"],
        }

    rows = []
    for option_id in record.root().children:
        reached = {
            level: terminal_probabilities(record, option_id, rolled[level]["choices"])
            for level in LEVELS
        }
        outcomes = [outcome(terminal, probability) for terminal, probability in reached["p50"]]
        outcomes_p80 = [outcome(terminal, probability) for terminal, probability in reached["p80"]]
        full = max(outcomes, key=lambda o: o["cost_p50"])
        full_p80 = max(outcomes_p80, key=lambda o: o["cost_p50"])
        downside = min(outcomes_p80, key=lambda o: o["npv_p80"])
        rows.append(
            {
                "option": option_id,
                "name": names.get(option_id, option_id),
                "ev_p50": rolled["p50"]["options"][option_id],
                "ev_p80": rolled["p80"]["options"][option_id],
                "expected_cost_p50": sum(o["probability"] * o["cost_p50"] for o in outcomes),
                "expected_cost_p80": sum(o["probability"] * o["cost_p80"] for o in outcomes_p80),
                "full_program": full["terminal"],
                "full_program_p80": full_p80["terminal"],
                "full_cost_p50": full["cost_p50"],
                "full_cost_p80": full_p80["cost_p80"],
                "full_npv_p50": full["npv_p50"],
                "authorization_month": full["authorization_month"],
                "payback_month_p50": full["payback_month_p50"],
                "payback_note_p50": full["payback_note_p50"],
                "peak_fte": max(o["peak_fte"] for o in outcomes),
                "steady_state_fte": full["steady_state_fte"],
                "vendor_p50": full["vendor_p50"],
                "labor_p50": full["labor_p50"],
                "expected_risk_cost": full["expected_risk_cost"],
                "cost_of_delay_per_month": full["cost_of_delay_per_month"],
                "downside": downside["terminal"],
                "downside_probability": downside["probability"],
                "downside_npv_p50": downside["npv_p50"],
                "downside_npv_p80": downside["npv_p80"],
                "outcomes": outcomes,
                "outcomes_p80": outcomes_p80,
                "p80_choices_differ": reached["p50"] != reached["p80"],
            }
        )
    return rows


# --- the whole analysis -----------------------------------------------------------


def analyse(
    record: DecisionRecord,
    payoffs: dict[str, dict[str, float]],
    registry: SourceRegistry | None = None,
    record_path: str | Path | None = None,
    supported: set[str] | None = None,
    extra_warnings: list[str] | None = None,
) -> dict:
    """Everything decision.md needs, at P50 and P80 cost. Validation runs first.

    `supported` holds the ids of uncertainties whose sourced probability a fact-check
    verdict supports (see supported_probabilities).
    """
    for level in LEVELS:
        validate(record, payoffs[level], registry)
    supported = supported or set()
    rolled = {level: rollback(record, payoffs[level]) for level in LEVELS}
    names = {o.id: o.name for o in record.options}
    best = {level: rolled[level]["best_set"] for level in LEVELS}
    # An option that is best (alone or tied) at both cost levels is a stable answer.
    # With a tie, name the option both levels share, else the first id of each set.
    shared = sorted(set(best["p50"]) & set(best["p80"]))
    pick = {level: shared[0] if shared else rolled[level]["best"] for level in LEVELS}
    ev_table = [
        {
            "option": option_id,
            "name": names.get(option_id, option_id),
            "ev_p50": rolled["p50"]["options"][option_id],
            "ev_p80": rolled["p80"]["options"][option_id],
            "best_at_p50": option_id in best["p50"],
            "best_at_p80": option_id in best["p80"],
        }
        for option_id in record.root().children
    ]

    def basis_checked(uncertainty) -> bool | None:
        return uncertainty.id in supported if uncertainty.basis.startswith("source:") else None

    checked = {u.id: basis_checked(u) for u in record.uncertainties}
    evpi_rows = {level: evpi_table(record, payoffs[level]) for level in LEVELS}
    for rows in evpi_rows.values():
        for row in rows:
            row["basis_checked"] = checked[row["uncertainty"]]
    inputs = None
    if record_path:
        inputs, problems = input_hashes(record, record_path)
        if problems:
            raise TreeValidationError(problems)
    return {
        "decision_id": record.decision_id,
        "as_of": record.as_of.isoformat(),
        "question": record.question,
        "owner": record.owner,
        "recommended": {
            "p50": pick["p50"],
            "p80": pick["p80"],
            "stable": bool(shared),
            "ev_p50": rolled["p50"]["ev"],
            "ev_p80": rolled["p80"]["ev"],
        },
        "ties": {
            "p50": best["p50"] if len(best["p50"]) > 1 else [],
            "p80": best["p80"] if len(best["p80"]) > 1 else [],
            "any": any(len(best[level]) > 1 for level in LEVELS),
        },
        "all_options_negative": {
            level: all(
                value < -tie_tolerance(value) for value in rolled[level]["options"].values()
            )
            for level in LEVELS
        },
        "zero_crossings": {
            level: zero_crossing_table(record, payoffs[level]) for level in LEVELS
        },
        "ev_table": ev_table,
        "options_matrix": options_matrix(record, record_path, rolled) if record_path else [],
        "uncertainties": [
            {"id": u.id, "name": u.name, "p": u.p, "basis": u.basis, "owner": u.owner,
             "basis_checked": checked[u.id]}
            for u in record.uncertainties
        ],
        "payoffs": payoffs,
        "evpi": evpi_rows,
        "switch_points": {level: switch_table(record, payoffs[level]) for level in LEVELS},
        "gates": check_gates(record),
        "generated_gates": generated_gates(record, record_path),
        "qualitative": qualitative_matrix(record, best),
        "leveraged_services": [item.model_dump() for item in record.leveraged_services],
        "mermaid": render_mermaid(record, rolled["p50"]),
        "warnings": record_warnings(record, supported) + list(extra_warnings or []),
        "inputs": inputs,
        "registry_loaded": registry is not None,
    }


def run(
    record_path: str | Path,
    registry: SourceRegistry | None = None,
    factcheck_path: str | Path | None = None,
) -> dict:
    """Load, validate and analyse one record. Every validation problem that can be
    found in one pass is raised together."""
    record_bytes_before = file_sha256(record_path)
    record = load_decision_record(record_path)
    before, _ = input_hashes(record, record_path)
    problems: list[str] = []
    payoffs = None
    try:
        payoffs = load_payoffs(record, record_path)
    except TreeValidationError as error:
        problems += error.problems
    problems += record_problems(record, registry)
    problems += payoff_scenario_problems(record, record_path)
    _, missing = input_hashes(record, record_path)
    known = " ".join(problems)
    problems += [m for m in missing if m.split(" (")[0].replace("cost model ", "") not in known]
    if problems or payoffs is None:
        raise TreeValidationError(list(dict.fromkeys(problems)))
    supported, warnings = supported_probabilities(record, factcheck_path)
    warnings += payoff_basis_warnings(record, record_path)
    result = analyse(record, payoffs, registry, record_path, supported, warnings)
    # Every file is hashed before it is read and again after the analysis. A file that
    # changed in between may have been read half old and half new: nothing is published.
    changed = []
    if record_bytes_before != before["record"]["sha256"] or (
            result["inputs"] and result["inputs"]["record"]["sha256"] != before["record"]["sha256"]):
        changed.append(before["record"]["file"])
    after = {m["path"]: m["sha256"] for m in (result["inputs"] or {}).get("cost_models", [])}
    changed += [m["path"] for m in before.get("cost_models", []) if after.get(m["path"]) != m["sha256"]]
    if changed:
        raise TreeValidationError([
            f"{', '.join(changed)} changed while the run was reading it, so the figures could mix "
            "old and new values. Nothing was written. Run the engine again once the files are final."])
    return result


def plain_problems(error: ValidationError) -> list[str]:
    """A schema error as plain sentences: one per problem, no library URL."""
    lines: list[str] = []
    for item in error.errors():
        cause = (item.get("ctx") or {}).get("error")
        if hasattr(cause, "problems"):
            lines += list(cause.problems)
            continue
        where = ".".join(str(part) for part in item["loc"]) or "record"
        message = item["msg"]
        if message.startswith("Value error, "):
            message = message[len("Value error, "):]
        lines.append(f"{where}: {message}")
    return lines


# --- text for people ----------------------------------------------------------------


def _best_mark(row: dict, ties: dict) -> str:
    """The 'Best' cell of the expected-value table."""
    parts = []
    for level in LEVELS:
        if not row[f"best_at_{level}"]:
            continue
        tied = row["option"] in ties.get(level, [])
        parts.append((level.upper(), tied))
    if not parts:
        return ""
    if len(parts) == 2 and not parts[0][1] and not parts[1][1]:
        return "yes"
    if len(parts) == 2 and parts[0][1] and parts[1][1]:
        return "tie"
    return ", ".join(("tie at " if tied else "at ") + level for level, tied in parts)


def _crossing_text(row: dict) -> str:
    if not row["crossings"]:
        return "none"
    return "; ".join(
        f"{fmt_p_pair(c['p'], row['current_p'], 3)[0]} "
        f"({'positive above' if c['direction'] == 'up' else 'positive below'})"
        for c in row["crossings"]
    )


def _payback_cell(row: dict) -> str:
    """The payback month, or why there is none: an option that is never cash-negative
    has nothing to pay back, which is not the same as one that never pays back."""
    if row["payback_month_p50"]:
        return str(row["payback_month_p50"])
    return "never negative" if row.get("payback_note_p50") == PAYBACK_NEVER_NEGATIVE else "none"


def _negative_levels(result: dict) -> list[str]:
    flags = result.get("all_options_negative", {})
    return [level.upper() for level in LEVELS if flags.get(level)]


def _top_information_value(result: dict) -> float:
    return max((row["evpi"] for level in LEVELS for row in result["evpi"][level]), default=0.0)


def _information_digits(result: dict) -> int:
    """Decimals for the value-of-information figures: enough that a value that is not
    zero is never printed as 0 (amounts written in thousands or millions)."""
    values = [row["evpi"] for level in LEVELS for row in result["evpi"][level]]
    return max((money_digits([0.0, value]) for value in values), default=0)


def render(result: dict) -> str:
    rec = result["recommended"]
    ties = result.get("ties", {})
    digits = money_digits(
        [row[f"ev_{level}"] for row in result["ev_table"] for level in LEVELS]
    )
    lines = [
        f"Decision {result['decision_id']} (as of {result['as_of']}): {result['question']}",
        "",
        "  Option   EV at P50 cost   EV at P80 cost",
    ]
    for row in result["ev_table"]:
        mark = ""
        if row["best_at_p50"]:
            mark = " <- tie" if row["option"] in ties.get("p50", []) else " <- best"
        lines.append(
            f"  {row['option']:<8} {_n(row['ev_p50'], digits):>14}   "
            f"{_n(row['ev_p80'], digits):>14}{mark}"
        )
    for level in LEVELS:
        if ties.get(level):
            lines.append(
                f"  Note: {_and(ties[level])} tie at {level.upper()} cost; the numbers do "
                "not choose between them."
            )
    if not rec["stable"]:
        lines.append(f"  Note: best option is {rec['p50']} at P50 cost but {rec['p80']} at P80 cost.")
    negative = _negative_levels(result)
    if negative:
        lines.append(
            f"  Note: every option has a negative expected value at {_and(negative)} cost; "
            "the best is only the least negative."
        )
        for row in result["zero_crossings"]["p50"]:
            lines.append(
                f"    {row['option']} crosses zero as {row['uncertainty']} moves "
                f"(P50 cost): {_crossing_text(row)}"
            )
    lines += ["", "  Value of perfect information (P50 cost):"]
    voi_digits = _information_digits(result)
    for row in result["evpi"]["p50"]:
        lines.append(
            f"    {row['rank']}. {row['uncertainty']} {_n(row['evpi'], voi_digits)}  "
            f"(p = {fmt_p(row['p'])}; confirm with: {row['who_can_confirm']})"
        )
    if result["evpi"]["p50"] and _top_information_value(result) == 0:
        lines.append("    no question changes the choice: every value of information is 0")
    lines += ["", "  Switch points (P50 cost):"]
    if not result["switch_points"]["p50"]:
        lines.append("    none: no probability between 0 and 1 changes the best option")
    for row in result["switch_points"]["p50"]:
        at, _ = fmt_p_pair(row["p_switch"], row["current_p"], 3)
        lines.append(
            f"    {row['uncertainty']}: best option changes from {row['below']} to "
            f"{row['above']} at p = {at} (now {fmt_p(row['current_p'])})"
        )
    problems = [g for g in result["gates"] if g["issues"]]
    lines += ["", f"  Gate criteria: {len(result['gates'])} checked, {len(problems)} with issues"]
    for row in problems:
        lines.append(f"    {row['gate']} {row['kind']}: {'; '.join(row['issues'])}")
    if result.get("inputs"):
        models = [m["path"] for m in result["inputs"]["cost_models"]]
        lines += ["", f"  Cost models read (verify each): {', '.join(models)}"]
    for warning in result.get("warnings", []):
        lines.append(f"  Warning: {warning}")
    return "\n".join(lines)


def _basis_cell(row: dict) -> str:
    checked = row.get("basis_checked")
    if checked is None:
        return row["basis"]
    if checked:
        return f"{row['basis']} (supported by the fact check)"
    return f"{row['basis']} (named, not checked: treat as an assumption)"


def render_markdown(result: dict) -> str:
    """The engine's part of decision.md: tree, EV table, options matrix, value of
    information, switch points and gate criteria. Every figure comes from `result`."""
    rec = result["recommended"]
    ties = result.get("ties", {})
    names = {row["option"]: row["name"] for row in result["ev_table"]}
    evs = {row["option"]: row for row in result["ev_table"]}
    digits = money_digits(
        [row[f"ev_{level}"] for row in result["ev_table"] for level in LEVELS]
    )
    out = [
        f"# Decision: {_cell(result['question'])}",
        "",
        f"Decision `{result['decision_id']}`, as of {result['as_of']}, owner {result['owner']}.",
        "",
        "Values are net present value from the cost models, at P50 and at P80 cost. "
        "Probabilities are owned assumptions. A probability that names a source counts "
        "as sourced only when a fact-check verdict supports it; otherwise it is marked "
        "as not checked.",
    ]
    if result.get("inputs"):
        models = ", ".join(f"`{m['path']}`" for m in result["inputs"]["cost_models"])
        out += ["", f"Cost models read: {models}. Each one needs cost verification."]
    for warning in result.get("warnings", []):
        out += ["", f"> Warning: {_cell(warning)}."]
    out += ["", "## Recommendation", ""]
    if ties.get("any"):
        out.append(
            "On expected value there is a tie, so the numbers do not pick one option."
        )
        for level in LEVELS:
            best = sorted(r["option"] for r in result["ev_table"] if r[f"best_at_{level}"])
            value = _n(rec[f"ev_{level}"], digits)
            if len(best) > 1:
                out.append(
                    f"At {level.upper()} cost {_and([f'**{o}**' for o in best])} tie "
                    f"(EV {value} each)."
                )
            else:
                out.append(
                    f"At {level.upper()} cost the best option is "
                    f"**{best[0]}: {_cell(names[best[0]])}** (EV {value})."
                )
        if not rec["stable"]:
            out.append("P50 and P80 cost disagree, so the choice depends on cost risk.")
    elif rec["stable"]:
        out.append(
            f"On expected value, the best option is **{rec['p50']}: {_cell(names[rec['p50']])}** "
            f"(EV {_n(rec['ev_p50'], digits)} at P50 cost, {_n(rec['ev_p80'], digits)} at P80 cost)."
        )
    else:
        out.append(
            f"The best option depends on cost: **{rec['p50']}** at P50 cost "
            f"(EV {_n(rec['ev_p50'], digits)}) but **{rec['p80']}** at P80 cost "
            f"(EV {_n(rec['ev_p80'], digits)}). P50 and P80 cost disagree, so the choice "
            "depends on cost risk. "
            + " ".join(
                f"{o}: EV {_n(evs[o]['ev_p50'], digits)} at P50 cost, "
                f"{_n(evs[o]['ev_p80'], digits)} at P80 cost."
                for o in (rec["p50"], rec["p80"])
            )
        )
    negative = _negative_levels(result)
    if negative:
        out += [
            "",
            f"Every option has a negative expected value at today's probabilities, at "
            f"{_and(negative)} cost. The best option is the least negative, not a gain.",
        ]
    out += [
        "",
        "## Tree",
        "",
        "Expected values and the thick best path in the diagram are at P50 cost.",
        "",
        "```mermaid",
        result["mermaid"],
        "```",
        "",
        "## Expected value",
        "",
    ]
    out += ["| Option | Name | EV at P50 cost | EV at P80 cost | Best |", "| --- | --- | --- | --- | --- |"]
    for row in result["ev_table"]:
        out.append(
            f"| {row['option']} | {_cell(row['name'])} | {_n(row['ev_p50'], digits)} | "
            f"{_n(row['ev_p80'], digits)} | {_best_mark(row, ties)} |"
        )
    crossings = result.get("zero_crossings", {})
    if crossings.get("p50"):
        at_p80 = {(r["option"], r["uncertainty"]): r for r in crossings.get("p80", [])}
        out += [
            "",
            "### Where expected value crosses zero",
            "",
            "For each option, the probability at which its expected value changes sign "
            "as one uncertainty moves and the others stay as assumed. \"none\" means it "
            "keeps the sign it has now.",
            "",
            "| Option | Uncertainty | p now | EV now at P50 cost | Crosses zero at p (P50 cost) | "
            "Crosses zero at p (P80 cost) |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for row in crossings["p50"]:
            other = at_p80.get((row["option"], row["uncertainty"]))
            out.append(
                f"| {row['option']} | {row['uncertainty']} | {fmt_p(row['current_p'])} | "
                f"{_n(row['ev_now'], digits)} | {_crossing_text(row)} | "
                f"{_crossing_text(other) if other else 'n/a'} |"
            )

    qualitative = result.get("qualitative")
    if qualitative:
        options = qualitative["options"]
        out += ["", "## Qualitative criteria", "", qualitative["note"], "",
                "| Criterion | " + " | ".join(options) + " |",
                "| --- | " + " | ".join("---" for _ in options) + " |"]
        for row in qualitative["criteria"]:
            cells = []
            for option in options:
                given = row["scores"][option]
                cells.append(f"{given['score']}: {_cell(given['evidence'])} ({_cell(given['owner'])})"
                             if given else "not scored")
            out.append(f"| {_cell(row['criterion'])} | " + " | ".join(cells) + " |")
        if qualitative["complete"]:
            out.append("| Total of the scores | "
                       + " | ".join(str(qualitative["totals"][option]) for option in options) + " |")
            for level in LEVELS:
                note = (qualitative["tension"] or {}).get(level)
                if note:
                    out += ["", f"**{note['text']}**"]
            if not qualitative["tension"]:
                out += ["", "No tension: the option that is best on expected value is also "
                            "best, or tied for best, on the scores."]
        else:
            out += ["", "Not every cell is scored, so no total is shown and no Tension note "
                        "can be drawn. Each score needs an owner and a one-line evidence note."]

    if result["options_matrix"]:
        out += [
            "",
            "## Options matrix",
            "",
            "Full program is the outcome in which the option runs to completion. Downside "
            "is the outcome with the lowest NPV, and the chance of landing there.",
            "",
            "| Option | EV P50 | Full cost P50 | Full cost P80 | Vendor | Labor | Peak FTE | "
            "Steady FTE | Auth. month | Payback | Full NPV P50 | Downside NPV P80 | "
            "Chance of downside | Expected risk cost | Cost of 1 month slip |",
            "|" + " --- |" * 15,
        ]
        for row in result["options_matrix"]:
            out.append(
                f"| {row['option']} | {_n(row['ev_p50'])} | {_n(row['full_cost_p50'])} | "
                f"{_n(row['full_cost_p80'])} | {_n(row['vendor_p50'])} | {_n(row['labor_p50'])} | "
                f"{row['peak_fte']:.1f} | {row['steady_state_fte']:.1f} | "
                f"{row['authorization_month'] or 'n/a'} | {_payback_cell(row)} | "
                f"{_n(row['full_npv_p50'])} | {_n(row['downside_npv_p80'])} | "
                f"{fmt_pct(row['downside_probability'])} | {_n(row['expected_risk_cost'])} | "
                f"{_n(row['cost_of_delay_per_month'])} |"
            )
        out += ["", "### Outcomes behind each option", ""]
        out += [
            "| Option | Outcome | Probability | Cost P50 | Cost P80 | NPV P50 | NPV P80 | Peak FTE |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]

        def outcome_row(option: str, o: dict) -> str:
            return (
                f"| {option} | {_cell(o['description'] or o['scenario'])} | "
                f"{fmt_pct(o['probability'])} | {_n(o['cost_p50'])} | {_n(o['cost_p80'])} | "
                f"{_n(o['npv_p50'])} | {_n(o['npv_p80'])} | {o['peak_fte']:.1f} |"
            )

        for row in result["options_matrix"]:
            out += [outcome_row(row["option"], o) for o in row["outcomes"]]
        differ = [row for row in result["options_matrix"] if row.get("p80_choices_differ")]
        if differ:
            out += [
                "",
                "At P80 cost a nested decision makes a different choice for "
                f"{_and([row['option'] for row in differ])}, so the outcomes reached at P80 "
                "cost differ from the table above. The P80 columns of the options matrix "
                "use these:",
                "",
                "| Option | Outcome at P80 cost | Probability | Cost P50 | Cost P80 | NPV P50 | NPV P80 | Peak FTE |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
            for row in differ:
                out += [outcome_row(row["option"], o) for o in row["outcomes_p80"]]

    out += [
        "",
        "## Value of information",
        "",
        "What it would be worth to know each answer before deciding, highest first.",
        "",
        "| Rank | Uncertainty | p now | Basis | Value at P50 | Value at P80 | Who can confirm | Evidence needed |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    at_p80 = {row["uncertainty"]: row["evpi"] for row in result["evpi"]["p80"]}
    voi_digits = _information_digits(result)
    for row in result["evpi"]["p50"]:
        out.append(
            f"| {row['rank']} | {row['uncertainty']}: {_cell(row['name'])} | {fmt_p(row['p'])} | "
            f"{_cell(_basis_cell(row))} | {_n(row['evpi'], voi_digits)} | "
            f"{_n(at_p80.get(row['uncertainty']), voi_digits)} | "
            f"{_cell(row['who_can_confirm'])} | {_cell(row['evidence_needed'])} |"
        )
    if result["evpi"]["p50"] and _top_information_value(result) == 0:
        out += [
            "",
            "No question changes the choice: the value of information is 0 for every "
            "uncertainty, at P50 and at P80 cost.",
        ]

    out += ["", "## Switch points", ""]
    if not result["switch_points"]["p50"] and not result["switch_points"]["p80"]:
        out.append("No probability between 0 and 1 changes the best option.")
    else:
        out += [
            "Read each row as the probability rises: the first option is best below the "
            "switch point, the second above it.",
            "",
            "| Cost level | Uncertainty | p now | Best option changes | At p = |",
            "| --- | --- | --- | --- | --- |",
        ]
        for level in LEVELS:
            for row in result["switch_points"][level]:
                at, _ = fmt_p_pair(row["p_switch"], row["current_p"], 3)
                out.append(
                    f"| {level.upper()} | {row['uncertainty']} | {fmt_p(row['current_p'])} | "
                    f"{row['below']} to {row['above']} | {at} |"
                )

    out += [
        "",
        "## Gate criteria",
        "",
        "| Gate | When | Owner | Kind | Criterion | Measurable | Issues |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in result["gates"]:
        out.append(
            f"| {row['gate']} | {_cell(row.get('when', ''))} | {_cell(row.get('owner', ''))} | "
            f"{row['kind']} | {_cell(row['criterion'])} | "
            f"{'yes' if row['measurable'] else 'no'} | {_cell('; '.join(row['issues']))} |"
        )
    for row in result.get("generated_gates") or []:
        out.append(
            f"| generated | | | {row['kind']} | {_cell(row['criterion'])} | "
            f"{'yes' if row['measurable'] else 'no'} | {_cell('; '.join(row['issues']))} |"
        )
        found = row.get("break_even")
        if found:
            out += ["", "The generated criterion is the break-even between the two options. "
                        + found["method"]
                        + f" The search ran from 0 to {found['bounds']['high']:,.0f} a year "
                          f"({found['bounds']['basis']}). Cumulative cost at P50: "
                        + found["cumulative_cost_crossover"]["p50"]["note"] + "; at P80: "
                        + found["cumulative_cost_crossover"]["p80"]["note"] + "."]
    return "\n".join(out) + "\n"


STOPPED_FILE = "stopped.md"
PREVIOUS_FOLDER = "previous"


def retire_previous(folder: str | Path, problems: list[str]) -> list[Path]:
    """A run that stops must not leave an earlier result where a reader expects this
    run's. Move decision.json and decision.md to previous/<UTC time>/, and write
    stopped.md saying why this run stopped. Returns the files written or moved."""
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)     # a first run that stops still says so
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    moved = []
    for name in ("decision.json", "decision.md"):
        path = target / name
        if path.is_file():
            archive = target / PREVIOUS_FOLDER / stamp
            archive.mkdir(parents=True, exist_ok=True)
            moved.append(path.replace(archive / name))
    lines = [f"# This run stopped ({stamp})", "",
             "The decision engine stopped before computing anything. No expected value, value of "
             "information or recommendation is given for this run.", "", "Why:", ""]
    lines += [f"- {problem}" for problem in problems]
    if moved:
        lines += ["", f"The result of an earlier run was moved to `{PREVIOUS_FOLDER}/{stamp}/`. It is "
                      "history: it was computed from inputs that no longer pass validation."]
    (target / STOPPED_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return [target / STOPPED_FILE, *moved]


def write_reports(result: dict, folder: str | Path) -> list[Path]:
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    (target / STOPPED_FILE).unlink(missing_ok=True)        # this run completed
    json_path = target / "decision.json"
    md_path = target / "decision.md"
    json_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(result), encoding="utf-8")
    return [json_path, md_path]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate a decision record's tree.")
    parser.add_argument("--markdown", action="store_true", help="print the decision.md body")
    parser.add_argument("--out", help="folder to write decision.json and decision.md into")
    parser.add_argument("decision", help="path to a decision record YAML file")
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    parser.add_argument(
        "--factcheck",
        help="factcheck.json whose verdicts may support a sourced probability "
        "(default: the one in the --out folder, if any)",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    registry_found = Path(args.registry).is_file()
    if args.factcheck and not Path(args.factcheck).is_file():
        print(f"Validation failed; the run has stopped:\n  - {args.factcheck} not found",
              file=sys.stderr)
        return 1
    factcheck = args.factcheck or (str(Path(args.out) / "factcheck.json") if args.out else None)
    stopped: list[str] | None = None
    try:
        registry = load_registry(args.registry) if registry_found else None
        result = run(args.decision, registry, factcheck)
    except TreeValidationError as error:
        print("Validation failed; the run has stopped:", file=sys.stderr)
        for problem in error.problems:
            print(f"  - {problem}", file=sys.stderr)
        if not registry_found:
            print(f"  (source registry not found at {args.registry})", file=sys.stderr)
        stopped = list(error.problems)
    except ValidationError as error:
        print("Validation failed; the run has stopped:", file=sys.stderr)
        for problem in plain_problems(error):
            print(f"  - {problem}", file=sys.stderr)
        stopped = plain_problems(error)
    except TreeInternalError as error:
        print(f"Internal error; the run has stopped:\n  - {error}", file=sys.stderr)
        stopped = [f"internal error: {error}"]
    except (OSError, ValueError) as error:
        print(f"Validation failed; the run has stopped:\n{error}", file=sys.stderr)
        stopped = str(error).splitlines() or [type(error).__name__]
    except (TypeError, KeyError, AttributeError) as error:
        # A bug, not a bad record. Stop the same way, so an earlier run's decision.md
        # is retired rather than left in place looking current.
        print(f"Internal error; the run has stopped:\n  - {type(error).__name__}: {error}",
              file=sys.stderr)
        stopped = [f"internal error: {type(error).__name__}: {error}"]
    if stopped is not None:
        if args.out:
            for path in retire_previous(args.out, stopped):
                print(f"{'wrote' if path.name == STOPPED_FILE else 'moved'} {path}", file=sys.stderr)
        return 1
    if not registry_found:
        print(
            f"warning: source registry not found at {args.registry}; no probability in "
            "this record names a source, so the run went on without it",
            file=sys.stderr,
        )
    if args.out:
        for path in write_reports(result, args.out):
            print(f"wrote {path}")
        return 0
    if args.markdown:
        print(render_markdown(result), end="")
    else:
        print(json.dumps(result, indent=2) if args.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
