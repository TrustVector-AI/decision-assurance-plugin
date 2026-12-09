"""Assemble reports/<decision_id>/summary.md: the one-page result of /assure. No network.

    uv run python -m scripts.summary <decision.yaml> reports/<decision_id>
    uv run python -m scripts.summary <decision.yaml> reports/<decision_id> --fast
    uv run python -m scripts.summary <decision.yaml> --unanchored

It reads what the earlier steps wrote and adds nothing of its own:

* decision.json    from scripts.decision_tree (required)
* factcheck.json   from the fact-check skill (if absent, the summary says so)
* the cost models  for unanchored lines and red flags, recomputed here

When the record or a cost model still holds nulls there is nothing to compute. The
summary then says the run stopped, counts what is missing (the full listing goes to
missing-inputs.md beside it), and reports what the fact check found, including the
leveraged services whose authorization scope is not confirmed. It gives no figure
and no recommendation.

It refuses to run when decision.json no longer matches the record or a cost model it
was computed from (their hashes are stored in decision.json), or when factcheck.json
belongs to another decision. A fact check older than the record's as-of date is
reported as such, not as this run's check.

The summary is kept to one page: at most MAX_LINES lines, with long lists cut and a
pointer to the report that holds the rest. A report that is not in the folder is
named as missing, never pointed to as if it were there.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

from schemas import intake, yamlsafe
from schemas.cost_model import CostModel
from schemas.decision_record import DecisionRecord
from schemas.loader import load_cost_model, load_decision_record, split_payoff_ref
from schemas.registry import DEFAULT_REGISTRY, SourceRegistry, load_registry
from schemas.report_checks import report_problems
from schemas.verdict import REGION_UNSPECIFIED, FactCheckReport, claim_text_hash
from scripts import decision_tree as engine
from scripts import red_flags
from scripts.decision_tree import fmt_p, fmt_p_pair, fmt_pct, money_digits

MAX_LINES = 60
TOP_QUESTIONS = 3
MAX_FAILED_CLAIMS = 6
MAX_UNANCHORED = 5
MAX_RED_FLAGS = 6
MAX_LEVERAGED = 8
MAX_FACTCHECK_PROBLEMS = 3
MISSING_REPORT = "missing-inputs.md"
MAX_SWITCHES = 2
MAX_GATE_PROBLEMS = 3
MAX_ZERO_OPTIONS = 4
MAX_IDS = 12
MAX_TEXT = 110

FAILED_VERDICTS = ("Contradicted", "Outdated", "Disputed")
PLACEHOLDER_WORDS = {"", "tbd", "tbc", "todo", "unknown", "n/a", "na", "none", "?", "-"}
STATUSES = ("machine-checked", "needs user confirmation", "assumption")
LEVELS = ("p50", "p80")

# The detailed reports, and what it means when one is not in the folder.
REPORTS = {
    "factcheck.md": "fact check not run",
    "cost-roi.md": "cost verification not run",
    "decision.md": "the engine's report was not written",
}
MAX_ZERO_WAYS = 2
MAX_TIED_ROWS = 3

FAST_BANNER = (
    "> **FAST RUN: the independent re-check was skipped, and no Monte Carlo was run.** "
    "High-stakes verdicts below were not re-verified by a second agent. "
    "Run /assure without --fast before relying on this."
)


def _short(text: str, limit: int = MAX_TEXT) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _n(value: float | None, digits: int = 0) -> str:
    return engine._n(value, digits)


def _placeholder(value: str) -> bool:
    return value.strip().lower() in PLACEHOLDER_WORDS


def _and(items: list[str]) -> str:
    return engine._and(items)


def _count(number: int, singular: str, plural: str | None = None) -> str:
    return f"{number} {singular if number == 1 else (plural or singular + 's')}"


# --- unanchored lines -------------------------------------------------------------


def cost_model_paths(record: DecisionRecord, record_path: str | Path) -> list[Path]:
    """Every distinct cost model the record points at, in first-use order."""
    base = Path(record_path).parent
    paths: list[Path] = []
    seen: set[Path] = set()

    def add(relative: str) -> None:
        # One file spelled two ways (costs/A.yaml and ./costs/A.yaml) is one model.
        key = (base / relative).resolve()
        if Path(relative).is_absolute() or not key.is_relative_to(base.resolve()):
            raise ValueError(f"{relative} is outside the record's folder; it was not read")
        if key not in seen:
            seen.add(key)
            paths.append(base / relative)

    for option in record.options:
        if option.cost_ref:
            add(option.cost_ref)
    for node in record.tree:
        ref = getattr(node, "payoff_ref", None)
        if ref:
            add(split_payoff_ref(ref)[0])
    return paths


def unanchored_lines(model: CostModel, registry: SourceRegistry | None = None) -> list[dict]:
    """Cost and revenue lines whose number rests on nothing that can be checked.

    A line is unanchored when: its anchor is not in the registry, or is a T5 source;
    its assumption's owner, basis or who-can-confirm is a placeholder such as "TBD";
    or it carries a vendor's price with no written quote. With no registry the anchor
    checks cannot run; the caller must say so (see `registry_loaded` in collect).
    """
    found: list[dict] = []

    def add(line_id: str, reason: str) -> None:
        found.append({"model": model.model_id, "line": line_id, "reason": reason})

    def check_assumption(line_id: str, assumption_id: str) -> None:
        assumption = model.assumption(assumption_id)
        for field in ("owner", "basis", "who_can_confirm"):
            if _placeholder(getattr(assumption, field)):
                add(line_id, f"assumption {assumption.id} has no {field.replace('_', ' ')}")

    # The managed-boundary fee and a contingent exit cost rest on an anchor or an owned
    # assumption like any other line.
    for line in [*model.lines, *model.fee_lines, *model.contingent_lines]:
        if line.anchor:
            if registry is not None and not registry.has(line.anchor):
                add(line.id, f"anchor '{line.anchor}' is not in the source registry")
            elif registry is not None and registry.entry(line.anchor).tier == "T5":
                add(line.id, f"anchor '{line.anchor}' is an industry (T5) source")
        else:
            check_assumption(line.id, line.assumption)
        if getattr(line, "vendor", None) and not getattr(line, "quotes", None):
            add(line.id, f"vendor price ({line.vendor}) with no written quote")
    economics = model.unit_economics
    if economics is not None and economics.assumption:
        check_assumption("unit economics", economics.assumption)
    for revenue in model.revenue:
        check_assumption(revenue.id, revenue.assumption)
    check_assumption("discount rate", model.discount_rate)
    return found


# --- the pieces ---------------------------------------------------------------------


def load_factcheck(folder: Path) -> FactCheckReport | None:
    path = folder / "factcheck.json"
    if not path.is_file():
        return None
    return FactCheckReport.model_validate(json.loads(path.read_text(encoding="utf-8")))


def factcheck_problems(factcheck: FactCheckReport | None, registry: SourceRegistry | None,
                       claim_types: dict[str, str] | None = None) -> list[dict]:
    """What the registry checks (schemas.report_checks) say about the fact-check report:
    a source that is not in the registry, the wrong tier, a page fetched in another run.
    The summary prints them and does not count the claims they touch as machine-checked.
    With no registry the checks cannot run."""
    if factcheck is None or registry is None:
        return []
    return [{"claim": item["where"][len("claim "):] if item["where"].startswith("claim ") else None,
             "code": item["code"], "message": item["message"]}
            for item in report_problems(factcheck, registry, claim_types)]


def reworded_claims(factcheck: FactCheckReport | None, texts: dict[str, str]) -> list[str]:
    """Record claims whose text is no longer the text their verdict was given for. Only
    a report that carries `claim_text_sha256` can be compared."""
    if factcheck is None or not factcheck.claim_text_sha256:
        return []
    return [claim_id for claim_id, text in texts.items()
            if claim_id in factcheck.claim_text_sha256
            and factcheck.claim_text_sha256[claim_id] != claim_text_hash(text)]


def collect(
    record_path: str | Path,
    folder: str | Path,
    registry: SourceRegistry | None = None,
    fast: bool = False,
) -> dict:
    """Everything the summary shows, as data."""
    folder = Path(folder)
    record = load_decision_record(record_path)
    decision_path = folder / "decision.json"
    if not decision_path.is_file():
        raise FileNotFoundError(
            f"{decision_path} not found: run scripts.decision_tree with --out {folder} first"
        )
    decision = json.loads(decision_path.read_text(encoding="utf-8"))
    if decision["decision_id"] != record.decision_id:
        raise ValueError(
            f"{decision_path} is for decision '{decision['decision_id']}', "
            f"not '{record.decision_id}'"
        )
    stale = engine.stale_inputs(decision.get("inputs"), record, record_path)
    if stale:
        raise ValueError(
            f"{decision_path} does not match the files it was computed from: "
            f"{'; '.join(stale)}. Its figures are out of date. Run scripts.decision_tree "
            f"with --out {folder} again, then write the summary."
        )
    factcheck = load_factcheck(folder)
    if factcheck is not None and factcheck.decision_id != record.decision_id:
        raise ValueError(
            f"{folder / 'factcheck.json'} is for decision '{factcheck.decision_id}', not "
            f"'{record.decision_id}'. It cannot stand in for this record's fact check: run "
            "the fact check on this record, or remove the file to get a summary that says "
            "the fact check was not run."
        )
    supported, _ = engine.supported_probabilities(record, folder / "factcheck.json")
    assumed = {u["id"] for u in decision.get("uncertainties", []) if u.get("basis_checked")}
    if assumed != supported:
        changed = ", ".join(sorted(assumed ^ supported))
        raise ValueError(
            f"{decision_path} was written under a different fact check: it and "
            f"{folder / 'factcheck.json'} disagree on whether the sourced probability of "
            f"{changed} was checked. Run scripts.decision_tree with --out {folder} again, "
            "after the fact check, then write the summary."
        )

    claims = {claim.id: claim.text for claim in record.claims}
    problems = factcheck_problems(factcheck, registry, {claim.id: claim.type for claim in record.claims})
    reworded = reworded_claims(factcheck, claims)
    failed, unverifiable, log = [], [], {status: [] for status in STATUSES}
    if factcheck is not None:
        for verdict in factcheck.verdicts:
            if verdict.claim_id in reworded:
                continue            # a verdict for other wording says nothing about this claim
            label = verdict.verdict.value
            item = {
                "claim": verdict.claim_id,
                "verdict": label,
                "text": claims.get(verdict.claim_id, ""),
                "source": verdict.source_id or verdict.url or "",
                "source_version": verdict.source_version or "",
            }
            if label in FAILED_VERDICTS:
                failed.append(item)
            elif label == "Unverifiable":
                unverifiable.append(item)
            if verdict.check_status is not None:
                status = getattr(verdict.check_status, "value", verdict.check_status)
                log[status].append(verdict.claim_id)
    failed_checks = _drop_failed_checks(log, problems)
    for assumption in record.assumptions:
        if assumption.id not in log["assumption"]:
            log["assumption"].append(assumption.id)
    unchecked_sources = []
    for uncertainty in record.uncertainties:
        if uncertainty.basis == "assumption" and uncertainty.id not in log["assumption"]:
            log["assumption"].append(uncertainty.id)
        elif uncertainty.basis.startswith("source:") and uncertainty.id not in supported:
            # A named source that nothing checked is not a checked fact.
            unchecked_sources.append(uncertainty.id)
            if uncertainty.id not in log["needs user confirmation"]:
                log["needs user confirmation"].append(uncertainty.id)
    checked = ({v.claim_id for v in factcheck.verdicts} if factcheck else set()) - set(reworded)
    not_checked = [claim.id for claim in record.claims if claim.id not in checked]

    unanchored, flags = [], []
    for path in cost_model_paths(record, record_path):
        model = load_cost_model(path, record_path)
        unanchored += unanchored_lines(model, registry)
        # Both groups: the overspend checks and the integrity checks. The page must
        # not count fewer flags than the cost report beside it.
        for item in red_flags.run_with_integrity(model, record, registry):
            flags.append({"model": model.model_id, **item})

    best = decision["recommended"]["p50"]
    matrix = {row["option"]: row for row in decision.get("options_matrix", [])}
    evpi_p50 = decision["evpi"]["p50"]
    return {
        "decision_id": record.decision_id,
        "question": record.question,
        "owner": record.owner,
        "as_of": record.as_of.isoformat(),
        "fast": fast,
        "sources_checked_on": factcheck.sources_checked_on.isoformat() if factcheck else None,
        "sources_checked_before_as_of": bool(
            factcheck and factcheck.sources_checked_on < record.as_of
        ),
        "recommended": decision["recommended"],
        "ties": decision.get("ties", {}),
        "all_options_negative": decision.get("all_options_negative", {}),
        "zero_crossings": decision.get("zero_crossings", {}),
        "recommended_name": next(
            (row["name"] for row in decision["ev_table"] if row["option"] == best), best
        ),
        "recommended_row": matrix.get(best),
        "tied_rows": [matrix[o] for o in decision.get("ties", {}).get("p50", []) if o in matrix],
        "runner_up_row": max(
            (row for row in matrix.values() if row["full_cost_p50"] and row["option"] != best),
            key=lambda row: row["ev_p50"],
            default=None,
        ),
        "ev_table": decision["ev_table"],
        "questions": evpi_p50[:TOP_QUESTIONS],
        "questions_p80": {row["uncertainty"]: row["evpi"] for row in decision["evpi"]["p80"]},
        "questions_not_shown": sum(1 for row in evpi_p50[TOP_QUESTIONS:] if row["evpi"] != 0),
        "switch_points": decision["switch_points"]["p50"],
        "switch_points_p80": decision["switch_points"]["p80"],
        "gate_problems": [row for row in decision.get("gates", []) if row["issues"]],
        "gates_checked": len(decision.get("gates", [])),
        "engine_warnings": decision.get("warnings", []),
        "failed_claims": failed,
        "unverifiable_claims": unverifiable,
        "claims_not_checked": not_checked,
        "claims_reworded": reworded,
        "factcheck_problems": problems,
        "failed_registry_checks": failed_checks,
        "unchecked_sources": unchecked_sources,
        "unanchored": unanchored,
        "red_flags": flags,
        "verification_log": log,
        "factcheck_present": factcheck is not None,
        "registry_loaded": registry is not None,
        "reports_present": {name: (folder / name).is_file() for name in REPORTS},
        **leveraged_scope(intake.claims(record_path)["leveraged_services"], factcheck),
    }


def _drop_failed_checks(log: dict[str, list[str]], problems: list[dict]) -> list[str]:
    """Take the claims a registry check failed out of 'machine-checked'; return them."""
    bad = list(dict.fromkeys(item["claim"] for item in problems if item["claim"]))
    log["machine-checked"] = [claim for claim in log["machine-checked"] if claim not in bad]
    return bad


def _problem_lines(data: dict, limit: int = MAX_FACTCHECK_PROBLEMS) -> list[str]:
    """The registry checks' findings, at the top of the page."""
    problems = data.get("factcheck_problems") or []
    if not problems:
        return []
    out = ["## Fact-check problems", "",
           f"- `factcheck.json` fails {_count(len(problems), 'registry check')}. The verdicts they "
           "touch are not counted as machine-checked. Run `scripts.selfcheck factcheck` and fix each."]
    for item in problems[:limit]:
        out.append(f"- **{item['claim'] or 'report'}** {item['code']}: {_short(item['message'], 150)}")
    if len(problems) > limit:
        out.append(f"- …and {len(problems) - limit} more: `scripts.selfcheck factcheck` lists them all.")
    return out + [""]


def _reworded_line(data: dict) -> list[str]:
    ids = data.get("claims_reworded") or []
    if not ids:
        return []
    return [f"- {_ids(ids)}: the claim's text has changed since the fact check, so the verdict was "
            "given for different wording and is not shown. Listed as not checked; check again."]


def leveraged_scope(services: list[dict], factcheck: FactCheckReport | None) -> dict:
    """The leveraged services whose authorization scope the fact check did not confirm:
    no verdict, no Marketplace listing read, a listing that does not cover the record's
    region and role, or a verdict that is not Supported. A service counts as confirmed
    only on a Supported verdict resting on a Marketplace listing read in the run that
    covers both."""
    verdicts = {v.claim_id: v for v in factcheck.verdicts} if factcheck else {}
    lacking = []
    for service in services:
        verdict = verdicts.get(service["id"])
        check = verdict.leveraged_service if verdict is not None else None
        if check is None:
            why = "not checked against the FedRAMP Marketplace"
        elif check.scope_confirmed and verdict.verdict.value == "Supported":
            continue
        elif check.listing_found is None:
            why = "the Marketplace could not be read"
        elif check.listing_found is False:
            why = "no Marketplace listing found under this name"
        else:
            parts = [f"listing found ({check.status})"]
            if check.region_in_scope != "yes":
                parts.append(check.region_in_scope if check.region_in_scope == REGION_UNSPECIFIED
                             else f"region in scope: {check.region_in_scope}")
            if check.role_in_scope != "yes":
                parts.append(f"role in scope: {check.role_in_scope}")
            if check.scope_confirmed:
                parts.append(f"the verdict is {verdict.verdict.value}, not Supported")
            why = "; ".join(parts)
        if check is not None and check.region_in_scope == REGION_UNSPECIFIED and REGION_UNSPECIFIED not in why:
            why += f"; {REGION_UNSPECIFIED}"
        elif check is None and service.get("region_unspecified"):
            why += f"; {REGION_UNSPECIFIED}"
        lacking.append({"id": service["id"], "service": service.get("service") or "",
                        "provider": service.get("provider") or "", "why": why})
    return {"leveraged_total": len(services), "leveraged_unconfirmed": lacking}


def _leveraged_lines(data: dict, limit: int) -> list[str]:
    if not data.get("leveraged_total"):
        return []
    out = ["", "## Leveraged services without confirmed authorization scope", ""]
    lacking = data["leveraged_unconfirmed"]
    if not lacking:
        return out + [f"- None. All {data['leveraged_total']} have a Marketplace listing read in this "
                      "run that covers the record's region and role."]
    out.append(f"- {len(lacking)} of {data['leveraged_total']}. A provider's own page does not confirm scope.")
    shown, more = _capped(lacking, limit, "factcheck.md", data)
    for item in shown:
        out.append(f"- {item['id']} {_short(item['service'], 50)} ({_short(item['provider'], 30)}): "
                   f"{_short(item['why'], 120)}")
    if more:
        out.append(more)
    return out


STOPPED_BANNER = (
    "> **RUN STOPPED: inputs are missing.** No cost, NPV, expected value or recommendation "
    "was computed, and nothing was filled in. The fact check does not depend on those "
    "inputs and is reported below."
)


def collect_stopped(record_path: str | Path, folder: str | Path, audit: dict, fast: bool = False,
                    registry: SourceRegistry | None = None) -> dict:
    """What can be said when the record or a cost model still holds nulls: what is
    missing, and what the fact check found. No figure is computed."""
    folder = Path(folder)
    found = intake.claims(record_path)
    raw = yamlsafe.load(Path(record_path).read_text(encoding="utf-8")) or {}
    factcheck = load_factcheck(folder)
    if factcheck is not None and factcheck.decision_id != found["decision_id"]:
        raise ValueError(
            f"{folder / 'factcheck.json'} is for decision '{factcheck.decision_id}', not "
            f"'{found['decision_id']}'")
    texts = {claim.get("id"): str(claim.get("text") or "") for claim in found["claims"]}
    problems = factcheck_problems(
        factcheck, registry, {claim.get("id"): claim.get("type") for claim in found["claims"]})
    reworded = reworded_claims(factcheck, texts)
    try:
        before_as_of = bool(factcheck and factcheck.sources_checked_on
                            < datetime.date.fromisoformat(str(found["as_of"])))
    except ValueError:
        before_as_of = False
    failed, unverifiable, partial = [], [], []
    log = {status: [] for status in STATUSES}
    for verdict in (factcheck.verdicts if factcheck else []):
        if verdict.claim_id in reworded:
            continue
        label = verdict.verdict.value
        item = {"claim": verdict.claim_id, "verdict": label, "text": texts.get(verdict.claim_id, ""),
                "source": verdict.source_id or verdict.url or "",
                "source_version": verdict.source_version or ""}
        if label in FAILED_VERDICTS:
            failed.append(item)
        elif label == "Unverifiable":
            unverifiable.append(item)
        elif label == "Partially supported":
            partial.append(item)
        if verdict.check_status is not None:
            log[getattr(verdict.check_status, "value", verdict.check_status)].append(verdict.claim_id)
    for assumption in raw.get("assumptions") or []:
        if isinstance(assumption, dict) and assumption.get("id") not in log["assumption"]:
            log["assumption"].append(str(assumption.get("id")))
    failed_checks = _drop_failed_checks(log, problems)
    checked = ({v.claim_id for v in factcheck.verdicts} if factcheck else set()) - set(reworded)
    by_option: dict[str, int] = {}
    for item in audit["unanchored"]:
        by_option[item["option"]] = by_option.get(item["option"], 0) + 1
    return {
        "stopped": True, "decision_id": found["decision_id"], "question": str(raw.get("question") or ""),
        "owner": str(raw.get("owner") or ""), "as_of": found["as_of"], "fast": fast,
        "sources_checked_on": factcheck.sources_checked_on.isoformat() if factcheck else None,
        "sources_checked_before_as_of": before_as_of,
        "claims_reworded": reworded, "factcheck_problems": problems, "failed_registry_checks": failed_checks,
        "counts": audit["counts"], "unanchored_by_option": by_option,
        "missing_probabilities": [item["where"].replace("uncertainty ", "") for item in audit["missing"]
                                  if item.get("kind") == "probability"],
        "missing_assumptions": sorted({item["where"].replace("assumption ", "") for item in audit["missing"]
                                       if item.get("kind") == "assumption"}),
        "failed_claims": failed, "unverifiable_claims": unverifiable, "partial_claims": partial,
        "claims_not_checked": [claim.get("id") for claim in found["claims"] if claim.get("id") not in checked],
        "verification_log": log, "factcheck_present": factcheck is not None,
        "reports_present": {name: (folder / name).is_file() for name in REPORTS},
        **leveraged_scope(found["leveraged_services"], factcheck),
    }


def render_stopped(data: dict) -> str:
    counts = data["counts"]
    out = [f"# Decision assurance summary: {_short(data['question'], 140)}", "", STOPPED_BANNER, ""]
    if data["fast"]:
        out += [FAST_BANNER, ""]
    if not data["sources_checked_on"]:
        checked = "Sources not checked: no fact-check report was found for this run."
    elif data.get("sources_checked_before_as_of"):
        checked = (f"Sources were last checked on {data['sources_checked_on']}, before this record's "
                   "as-of date: they have not been checked for this run.")
    else:
        checked = f"Sources checked on {data['sources_checked_on']}."
    out += [f"{checked} Decision `{data['decision_id']}`, as of {data['as_of']}, owner {data['owner']}.", ""]
    out += _problem_lines(data)
    out += ["## Recommendation", "",
            "- None. A recommendation needs the missing inputs; the tool does not supply them.", "",
            "## What is missing", ""]
    per_option = ", ".join(f"{count} in option {option}" for option, count in data["unanchored_by_option"].items())
    out.append(f"- Unanchored cost lines: {counts['unanchored_lines']}" + (f" ({per_option})." if per_option else "."))
    out.append(f"- Missing probabilities: {counts['missing_probabilities']}"
               + (f" ({_ids(data['missing_probabilities'])})." if data["missing_probabilities"] else "."))
    out.append(f"- Assumptions needing their owner's values: {len(data['missing_assumptions'])}"
               + (f" ({_ids(data['missing_assumptions'])})." if data["missing_assumptions"] else "."))
    if counts.get("missing_confirmers"):
        out.append(f"- Items with no one named who can confirm them: {counts['missing_confirmers']}.")
    out.append(f"- Other missing inputs: {counts['missing_other']}. File problems: {counts['file_problems']}.")
    out.append(f"- Every item, by file and field: `{MISSING_REPORT}` in this folder.")

    out += ["", "## Claims that failed or need a human check", ""]
    if not data["factcheck_present"]:
        out.append("- Fact check not run. No claim in this record has been verified.")
    else:
        shown, more = _capped(data["failed_claims"] + data["partial_claims"], MAX_FAILED_CLAIMS, "factcheck.md", data)
        if not shown:
            out.append("- None Contradicted, Outdated, Disputed or Partially supported.")
        for item in shown:
            out.append(f"- **{item['claim']} {item['verdict']}**: {_short(item['text'], 80)} "
                       f"({item['source']}; {_short(item['source_version'], 40)})")
        if more:
            out.append(more)
        ids = [item["claim"] for item in data["unverifiable_claims"] if not str(item["claim"]).startswith("LS")]
        if ids:
            out.append("- Unverifiable: " + _ids(ids, "more in `factcheck.json`") + ".")
        out += _reworded_line(data)
        if data["claims_not_checked"]:
            out.append("- Not checked: " + _ids(data["claims_not_checked"], "more, listed in the record") + ".")
    out += _leveraged_lines(data, MAX_LEVERAGED)
    out += ["", "## Verification log", ""]
    for status in STATUSES:
        ids = data["verification_log"][status]
        out.append(f"- {status}: {len(ids)}" + (f" ({_ids(ids)})" if ids else ""))
    if data.get("failed_registry_checks"):
        ids = data["failed_registry_checks"]
        out.append(f"- failed the registry checks: {len(ids)} ({_ids(ids)})")
    here = [f"`{name}`" for name in ("factcheck.md", MISSING_REPORT) if name == MISSING_REPORT or _present(data, name)]
    out += ["", f"Detail: {', '.join(here)} in this folder. `cost-roi.md` and `decision.md` were not "
                "written: there is nothing to compute until the inputs are supplied."]
    if len(out) > MAX_LINES:
        raise ValueError(f"summary is {len(out)} lines; the limit is {MAX_LINES}")
    return "\n".join(out) + "\n"


# --- rendering ----------------------------------------------------------------------


def _present(data: dict, report: str) -> bool:
    return data.get("reports_present", {}).get(report, True)


def _why_missing(data: dict, report: str) -> str:
    if report == "factcheck.md" and data.get("factcheck_present"):
        return "the fact-check write-up was not found"
    return REPORTS[report]


def _pointer(data: dict, report: str) -> str:
    """'`cost-roi.md`', or that name with the fact that it is not there."""
    if _present(data, report):
        return f"`{report}`"
    return f"`{report}` (not in this folder: {_why_missing(data, report)})"


def _capped(items: list, limit: int, more_in: str, data: dict | None = None) -> tuple[list, str | None]:
    if len(items) <= limit:
        return items, None
    line = f"- …and {len(items) - limit} more in `{more_in}`."
    if data is not None and not _present(data, more_in):
        line += f" That file is not in this folder: {_why_missing(data, more_in)}."
    return items[:limit], line


def _ids(ids: list[str], rest: str = "more") -> str:
    shown = ", ".join(ids[:MAX_IDS])
    return shown + (f", +{len(ids) - MAX_IDS} {rest}" if len(ids) > MAX_IDS else "")


def _switch_lines(data: dict) -> list[str]:
    """The nearest switch point on each side of today's probability, worded from
    where the probability stands now, with the P80 figure beside the P50 one."""
    at_p50 = data["switch_points"]
    at_p80 = data.get("switch_points_p80", [])
    if not at_p50:
        if at_p80:
            return [
                "No probability changes the best option at P50 cost; at P80 cost "
                f"{_count(len(at_p80), 'switch point')} {'exists' if len(at_p80) == 1 else 'exist'}, "
                f"in {_pointer(data, 'decision.md')}."
            ]
        return []
    picks: list[dict] = []
    for uncertainty in dict.fromkeys(row["uncertainty"] for row in at_p50):
        rows = [row for row in at_p50 if row["uncertainty"] == uncertainty]
        now = rows[0]["current_p"]
        here = [r for r in rows if abs(r["p_switch"] - now) <= 1e-9]
        under = [r for r in rows if r["p_switch"] < now - 1e-9]
        over = [r for r in rows if r["p_switch"] > now + 1e-9]
        picks += here
        if under:
            picks.append(max(under, key=lambda r: r["p_switch"]))
        if over:
            picks.append(min(over, key=lambda r: r["p_switch"]))
    picks.sort(key=lambda r: abs(r["p_switch"] - r["current_p"]))
    lines = []
    for row in picks[:MAX_SWITCHES]:
        now = row["current_p"]
        at, assumed = fmt_p_pair(row["p_switch"], now, 2)
        name = row["uncertainty"]
        if abs(row["p_switch"] - now) <= 1e-9:
            text = (
                f"{row['below']} and {row['above']} tie at the assumed p = {assumed} for "
                f"{name}: {row['below']} is best below it, {row['above']} above it."
            )
        elif row["p_switch"] > now:
            text = f"Changes to {row['above']} if {name} reaches p = {at} (assumed now: {assumed})."
        else:
            text = f"Changes to {row['below']} if {name} falls to p = {at} (assumed now: {assumed})."
        twin = next(
            (r for r in at_p80 if r["uncertainty"] == name
             and (r["below"], r["above"]) == (row["below"], row["above"])),
            None,
        )
        if twin:
            text += (
                " That is at P50 cost; at P80 cost the switch is at "
                f"p = {fmt_p_pair(twin['p_switch'], now, 2)[0]}."
            )
        else:
            text += " That is at P50 cost; at P80 cost there is no such switch."
        lines.append(text)
    hidden = len(at_p50) - len(lines)
    if hidden > 0:
        lines[-1] += f" {_count(hidden, 'more switch point')} in {_pointer(data, 'decision.md')}."
    return lines


def _zero_line(data: dict) -> str | None:
    """When every option loses money: say so, and say what probability would change
    that for each option, so nobody has to work it out by hand."""
    flags = data.get("all_options_negative") or {}
    levels = [level.upper() for level in LEVELS if flags.get(level)]
    if not levels:
        return None
    text = (
        f"Every option has a negative expected value at today's probabilities "
        f"(at {_and(levels)} cost): the best is the least negative, not a gain."
    )
    rows = (data.get("zero_crossings") or {}).get("p50", [])
    if not flags.get("p50") or not rows:
        return text
    at_p80 = {(r["option"], r["uncertainty"]): r for r in (data.get("zero_crossings") or {}).get("p80", [])}
    parts = []
    options = list(dict.fromkeys(row["option"] for row in rows))
    for option in options[:MAX_ZERO_OPTIONS]:
        ways = []
        for row in (r for r in rows if r["option"] == option):
            now = row["current_p"]
            for crossing in row["crossings"]:
                rises = crossing["direction"] == "up" and crossing["p"] > now
                falls = crossing["direction"] == "down" and crossing["p"] < now
                if not (rises or falls):
                    continue
                twin = next(
                    (c for c in at_p80.get((option, row["uncertainty"]), {}).get("crossings", [])
                     if c["direction"] == crossing["direction"]),
                    None,
                )
                other = fmt_p_pair(twin["p"], now, 2)[0] if twin else "never"
                ways.append(
                    f"turns positive if {row['uncertainty']} "
                    f"{'rises above' if rises else 'falls below'} "
                    f"p = {fmt_p_pair(crossing['p'], now, 2)[0]} at P50 cost ({other} at P80 cost)"
                )
        if len(ways) > MAX_ZERO_WAYS:
            ways = ways[:MAX_ZERO_WAYS] + [
                f"{_count(len(ways) - MAX_ZERO_WAYS, 'more way')} in {_pointer(data, 'decision.md')}"]
        parts.append(f"{option} " + (" or ".join(ways) if ways else "stays negative at every probability"))
    text += " " + "; ".join(parts) + "."
    if len(options) > MAX_ZERO_OPTIONS:
        text += f" {_count(len(options) - MAX_ZERO_OPTIONS, 'more option')} in {_pointer(data, 'decision.md')}."
    return text


def _not_safe_line(data: dict) -> str | None:
    """'Best on the numbers, not yet safe to act on', with what stands in the way."""
    counts = [
        (len(data["failed_claims"]), "failed claim", None),
        (len(data["unverifiable_claims"]), "unverifiable claim", None),
        (len(data["claims_not_checked"]), "claim not checked", "claims not checked"),
        (len(data["unanchored"]), "unanchored cost line", None),
        (len(data["red_flags"]), "red flag", None),
    ]
    extras = []
    if data.get("gate_problems"):
        extras.append(_count(len(data["gate_problems"]), "gate criterion with a problem",
                             "gate criteria with problems"))
    if data.get("unchecked_sources"):
        extras.append(_count(len(data["unchecked_sources"]), "probability naming a source nobody checked",
                             "probabilities naming a source nobody checked"))
    if data.get("factcheck_problems"):
        extras.append(_count(len(data["factcheck_problems"]), "fact-check problem"))
    if not data["factcheck_present"]:
        extras.append("fact check not run")
    elif data.get("sources_checked_before_as_of"):
        extras.append("fact check older than this record")
    if not _present(data, "cost-roi.md"):
        extras.append("cost verification not run")
    if not data.get("registry_loaded", True):
        extras.append("source registry not loaded")
    if not any(number for number, _, _ in counts) and not extras:
        return None
    parts = [_count(number, singular, plural) for number, singular, plural in counts]
    return "**Best on the numbers, not yet safe to act on:** " + ", ".join(parts + extras) + "."


def _recommendation(data: dict) -> list[str]:
    rec = data["recommended"]
    ties = data.get("ties") or {}
    table = {row["option"]: row for row in data["ev_table"]}
    digits = money_digits([row[f"ev_{level}"] for row in data["ev_table"] for level in LEVELS])

    def both(option: str) -> str:
        row = table.get(option)
        if row is None:
            return option
        return f"{option} {_n(row['ev_p50'], digits)} / {_n(row['ev_p80'], digits)}"

    out = []
    if ties.get("any"):
        contenders: list[str] = []
        parts = []
        for level in LEVELS:
            best = sorted(r["option"] for r in data["ev_table"] if r.get(f"best_at_{level}"))
            contenders += [o for o in best if o not in contenders]
            value = _n(rec[f"ev_{level}"], digits)
            if len(best) > 1:
                parts.append(f"at {level.upper()} cost {_and(best)} tie (EV {value} each)")
            else:
                parts.append(f"at {level.upper()} cost {best[0]} is best (EV {value})")
        out.append(
            "**Tie: the numbers do not pick one option.** "
            + parts[0][0].upper() + parts[0][1:] + "; " + parts[1] + "."
            + ("" if rec["stable"] else " The choice turns on cost risk.")
        )
        note = ""
    elif rec["stable"]:
        contenders = [rec["p50"]]
        out.append(
            f"**{rec['p50']}: {_short(data['recommended_name'], 90)}.** Expected value "
            f"{_n(rec['ev_p50'], digits)} at P50 cost, {_n(rec['ev_p80'], digits)} at P80 cost."
        )
        note = ""
    else:
        contenders = [rec["p50"], rec["p80"]]
        out.append(
            f"**No stable answer.** {rec['p50']} is best at P50 cost (EV {_n(rec['ev_p50'], digits)}); "
            f"{rec['p80']} is best at P80 cost (EV {_n(rec['ev_p80'], digits)}). The choice turns on cost risk. "
            f"Both (EV at P50 / P80 cost): {'; '.join(both(o) for o in contenders)}."
        )
        note = "best at P50 cost"
    zero = _zero_line(data)
    if zero:
        out.append(zero)

    rows = [(data["recommended_row"], "Full program", note)]
    if data.get("tied_rows"):
        rows = [(row, "Full program", "tied") for row in data["tied_rows"][:MAX_TIED_ROWS]]
    elif rows[0][0] and not rows[0][0]["full_cost_p50"] and data["runner_up_row"]:
        rows = [(data["runner_up_row"], "Best option that spends", "")]
    for row, label, note in rows:
        if not row or not row["full_cost_p50"]:
            continue
        named = f"{label} ({row['option']}{', ' + note if note else ''})"
        out.append(
            f"{named}: cost {_n(row['full_cost_p50'])} (P50) to {_n(row['full_cost_p80'])} "
            f"(P80), peak {row['peak_fte']:.1f} FTE, authorization in month "
            f"{row['authorization_month'] or 'n/a'}. Downside: {fmt_pct(row['downside_probability'])} "
            f"chance of NPV {_n(row['downside_npv_p80'])}."
        )
    others = [r["option"] for r in data["ev_table"] if r["option"] not in contenders]
    if others:
        out.append("Other options (EV at P50 / P80): " + "; ".join(both(o) for o in others) + ".")
    out += _switch_lines(data)
    unsafe = _not_safe_line(data)
    if unsafe:
        out.append(unsafe)
    return out


def _questions(data: dict) -> list[str]:
    questions = data["questions"]
    at_p80 = data.get("questions_p80") or {}
    if not questions:
        return ["- No uncertainty in the tree."]
    values = [q["evpi"] for q in questions] + list(at_p80.values())
    top = max(values, default=0.0)
    # Enough decimals that a value that is not zero is never printed as 0 (a model
    # written in thousands or millions), as the engine's own report does.
    digits = max((money_digits([0.0, value]) for value in values), default=0)
    if top == 0:
        return [
            "- No question changes the choice: the value of information is 0 for every "
            "uncertainty, at P50 and at P80 cost."
        ]
    lines = []
    for q in questions:
        other = at_p80.get(q["uncertainty"])
        if max(q["evpi"], other or 0.0) == 0:
            continue
        beside = f" ({_n(other, digits)} at P80 cost)" if other is not None else ""
        lines.append(
            f"{q['rank']}. **{q['uncertainty']}** {_short(q['name'], 70)}: worth up to "
            f"{_n(q['evpi'], digits)} at P50 cost{beside}. Ask {_short(q['who_can_confirm'], 50)}; "
            f"evidence: {_short(q['evidence_needed'], 60)}."
        )
    hidden = data.get("questions_not_shown", 0)
    if hidden and lines:
        lines[-1] += f" {_count(hidden, 'more question')} in {_pointer(data, 'decision.md')}."
    return lines


def _lines(data: dict, caps: dict[str, int]) -> list[str]:
    out = [f"# Decision assurance summary: {_short(data['question'], 140)}", ""]
    if data["fast"]:
        out += [FAST_BANNER, ""]
    if not data["sources_checked_on"]:
        checked = "Sources not checked: no fact-check report was found for this run."
    elif data.get("sources_checked_before_as_of"):
        checked = (
            f"Sources were last checked on {data['sources_checked_on']}, before this record's "
            f"as-of date: they have not been checked for this run."
        )
    else:
        checked = f"Sources checked on {data['sources_checked_on']}."
    out += [
        f"{checked} Decision `{data['decision_id']}`, as of {data['as_of']}, owner {data['owner']}.",
        "",
    ]
    out += _problem_lines(data, caps.get("problems", MAX_FACTCHECK_PROBLEMS))
    out += ["## Recommendation", ""]
    out += _recommendation(data)

    out += ["", "## Ask first", ""]
    out += _questions(data)

    out += ["", "## Claims that failed", ""]
    if not data["factcheck_present"]:
        out.append("- Fact check not run. No claim in this record has been verified.")
    else:
        failed, more = _capped(data["failed_claims"], caps["failed"], "factcheck.md", data)
        if not failed:
            out.append("- None Contradicted, Outdated or Disputed.")
        for item in failed:
            out.append(
                f"- **{item['claim']} {item['verdict']}**: {_short(item['text'], 80)} "
                f"({item['source']}; {_short(item['source_version'], 40)})"
            )
        if more:
            out.append(more)
        if data["unverifiable_claims"]:
            ids = [i["claim"] for i in data["unverifiable_claims"]]
            out.append("- Unverifiable: " + _ids(ids, "more in `factcheck.json`") + ".")
        out += _reworded_line(data)
        if data["claims_not_checked"]:
            out.append(
                "- Not checked: " + _ids(data["claims_not_checked"], "more, listed in the record") + "."
            )

    out += _leveraged_lines(data, caps.get("leveraged", MAX_LEVERAGED))

    out += ["", "## Unanchored cost lines", ""]
    registry_loaded = data.get("registry_loaded", True)
    if not registry_loaded:
        out.append(
            "- Source registry not loaded: no anchor was checked against it. Only owners, "
            "bases and vendor quotes were checked."
        )
    unanchored, more = _capped(data["unanchored"], caps["unanchored"], "cost-roi.md", data)
    if not unanchored and registry_loaded:
        out.append("- None. Every line has a registry anchor or an owned assumption.")
    for item in unanchored:
        out.append(f"- `{item['model']}` {item['line']}: {_short(item['reason'], 90)}")
    if more:
        out.append(more)

    out += ["", "## Red flags", ""]
    flags, more = _capped(data["red_flags"], caps["flags"], "cost-roi.md", data)
    problems = data.get("gate_problems") or []
    if not flags and not problems:
        out.append("- None.")
    for item in flags:
        out.append(f"- `{item['model']}` **{item['flag']}**: {_short(item['evidence'], 220)}")
    if more:
        out.append(more)
    if problems:
        shown = "; ".join(
            f"{row['gate']} {row['kind']}"
            + (f" “{_short(row['criterion'], 50)}”" if row["criterion"] else "")
            + f" ({'; '.join(row['issues'])})"
            for row in problems[:MAX_GATE_PROBLEMS]
        )
        rest = len(problems) - MAX_GATE_PROBLEMS
        out.append(
            f"- **Gate criteria**: {len(problems)} of {data.get('gates_checked', len(problems))} "
            f"have problems: {shown}"
            + (f"; +{rest} more in {_pointer(data, 'decision.md')}" if rest > 0 else "")
            + "."
        )

    out += ["", "## Verification log", ""]
    log = data["verification_log"]
    for status in STATUSES:
        ids = log[status]
        out.append(f"- {status}: {len(ids)}" + (f" ({_ids(ids)})" if ids else ""))
    if data.get("failed_registry_checks"):
        ids = data["failed_registry_checks"]
        out.append(f"- failed the registry checks: {len(ids)} ({_ids(ids)})")
    if data["claims_not_checked"]:
        ids = data["claims_not_checked"]
        out.append(f"- not checked: {len(ids)} ({_ids(ids)})")
    warnings = data.get("engine_warnings") or []
    if warnings:
        out.append(
            f"- engine warnings: {len(warnings)} ({_short(warnings[0], 150)}"
            + (f"; +{len(warnings) - 1} more in {_pointer(data, 'decision.md')}" if len(warnings) > 1 else "")
            + ")"
        )
    here = [f"`{name}`" for name in REPORTS if _present(data, name)]
    missing = [f"`{name}` ({_why_missing(data, name)})" for name in REPORTS if not _present(data, name)]
    footer = (f"Detail: {', '.join(here)} in this folder." if here else "No detailed report is in this folder.")
    if missing:
        footer += f" Not in this folder: {', '.join(missing)}."
    out += ["", footer]
    return out


def render(data: dict) -> str:
    """One page. If the fixed parts leave too little room, the three long lists are
    cut further, each with its pointer, until the page fits."""
    caps = {"failed": MAX_FAILED_CLAIMS, "unanchored": MAX_UNANCHORED, "flags": MAX_RED_FLAGS,
            "leveraged": MAX_LEVERAGED, "problems": MAX_FACTCHECK_PROBLEMS}
    while True:
        out = _lines(data, caps)
        if len(out) <= MAX_LINES:
            return "\n".join(out) + "\n"
        longest = max(caps, key=lambda key: caps[key])
        if caps[longest] <= 1:
            raise ValueError(f"summary is {len(out)} lines; the limit is {MAX_LINES}")
        caps[longest] -= 1


def write(record_path: str | Path, folder: str | Path, registry=None, fast: bool = False) -> Path:
    target = Path(folder) / "summary.md"
    try:
        text = render(collect(record_path, folder, registry, fast))
    except intake.MissingInputs as stopped:
        # Inputs are null: say what is missing and what the fact check found. No figure.
        Path(folder).mkdir(parents=True, exist_ok=True)
        text = render_stopped(collect_stopped(record_path, folder, stopped.audit, fast, registry))
        (Path(folder) / MISSING_REPORT).write_text(
            "# Missing inputs\n\n```\n" + intake.render(stopped.audit) + "\n```\n", encoding="utf-8")
    target.write_text(text, encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the one-page /assure summary.")
    parser.add_argument("decision", help="path to the decision record YAML")
    parser.add_argument("folder", nargs="?", help="reports/<decision_id> folder")
    parser.add_argument("--fast", action="store_true", help="add the fast-run banner")
    parser.add_argument("--unanchored", action="store_true", help="only list unanchored lines")
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        registry = load_registry(args.registry) if Path(args.registry).is_file() else None
        if args.unanchored:
            record = load_decision_record(args.decision)
            found = []
            for path in cost_model_paths(record, args.decision):
                found += unanchored_lines(load_cost_model(path, args.decision), registry)
            if args.json:
                print(json.dumps(found, indent=2))
            else:
                for item in found:
                    print(f"{item['model']} {item['line']}: {item['reason']}")
                print(f"{len(found)} unanchored line(s)")
                if registry is None:
                    print(
                        f"source registry not found at {args.registry}: anchors were NOT "
                        "checked, so this count covers owners, bases and vendor quotes only"
                    )
            return 0
        if not args.folder:
            parser.error("folder is required unless --unanchored is given")
        if args.json:
            try:
                data = collect(args.decision, args.folder, registry, args.fast)
            except intake.MissingInputs as stopped:
                data = collect_stopped(args.decision, args.folder, stopped.audit, args.fast, registry)
            print(json.dumps(data, indent=2))
        else:
            print(f"wrote {write(args.decision, args.folder, registry, args.fast)}")
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
