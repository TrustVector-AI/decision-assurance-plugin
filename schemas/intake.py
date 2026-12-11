"""List what a decision record and its cost models still lack, before any math.

    uv run python -m schemas.intake path/to/decision.yaml [--json]
    uv run python -m schemas.intake path/to/decision.yaml --claims

A record may be written with `null` where a value is not known yet. Nothing here
fills one in. Every null is listed, once, under one of these headings:

* **Unanchored**: a cost line with a null amount, or with no published anchor and no
  owned assumption behind it. Listed per option.
* **Missing**: a null probability, a null assumption basis, range or value, and any
  other null input a calculation would read (a start month, a revenue field, a unit
  economics figure).
* **File problems**: where the file reads differently from what was written. The
  common one is a comma inside an unquoted value in braces, which YAML reads as the
  start of a new key.
* **Also needed**: fields that are absent (not null) and that the cost engine or the
  decision tree will ask for once the nulls are filled.
* **Left open**: nulls that stop nothing (a region still "TBD", a criterion not yet
  scored, an exit cost with no date).

Exit codes: 0 nothing missing, 3 inputs missing (the lists are printed), 1 the file
could not be read. No network access. This module reads raw YAML and imports no
schema model when it is loaded, so the loader can call it before validation. (Two
functions import one when they run: `other_nulls` asks the record schema which of the
remaining nulls it refuses, and `claims` takes the claim-text hash from schemas.verdict.)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from schemas import yamlsafe

EXIT_MISSING = 3
STOP_LINE = "Inputs are missing in"
FEE_WBS = "managed_boundary_fee"
EXIT_WBS = "exit_cost"
TRIPLE = ("low", "likely", "high")
REGION_OPEN = {"", "tbd", "unknown", "n/a", "none"}

# Keys each kind of entry may carry, in either spelling the project accepts.
LINE_KEYS = {
    "id", "wbs", "item", "description", "low", "likely", "high", "unit", "quantity", "type",
    "timing", "start_month", "end_month", "period_months", "ramp", "ramp_months", "anchor",
    "assumption", "area", "quotes", "vendor", "fte", "duration_months", "after_authorization",
    "when", "notes", "fixed_annual", "revenue_share_pct", "annual_minimum", "escalation_rate",
}
REVENUE_KEYS = {"id", "stream", "customer", "agency", "acv", "p_stage", "ramp", "earliest_month",
                "depends_on_authorization", "assumption", "sponsor_uncertainty"}
SERVICE_KEYS = {"service", "provider", "region", "models", "role"}
ASSUMPTION_KEYS = {"id", "text", "owner", "basis", "range", "who_can_confirm", "value", "tags"}
UNCERTAINTY_KEYS = {"id", "name", "p", "basis", "owner", "who_can_confirm", "evidence_needed",
                    "assumption"}
CLAIM_KEYS = {"id", "type", "text", "high_stakes"}
OPTION_KEYS = {"id", "name", "cost_ref"}
ASK_KEYS = {"id", "party", "text", "status", "region", "framework", "received_via", "deadline",
            "assumptions", "evidence"}
EVIDENCE_KEYS = {"id", "text", "source", "observed_on", "limits", "supports"}
# The record's lists. One written as a number or a word is a file problem, not a crash.
LIST_FIELDS = ("options", "uncertainties", "tree", "claims", "assumptions", "gates",
               "leveraged_services", "qualitative_criteria", "asks", "evidence")
# Nulls that audit_record reads and lists itself (as Missing or Left open).
_NULLS_READ = re.compile(
    r"uncertainties\.\d+\.(?:p|who_can_confirm)|tree\.\d+\.probabilities(?:\.\d+)?"
    r"|assumptions\.\d+\.(?:basis|range(?:\.\d+)?|value|owner|who_can_confirm)"
    r"|asks\.\d+\.(?:region|framework|received_via|deadline)|evidence\.\d+\.(?:observed_on|limits)"
    r"|leveraged_services\.\d+\.(?:region|service|provider|role)")
# A null here is an ordinary "not given" for an optional field.
NULL_IS_FINE = {"end_month", "area", "quotes", "vendor", "fte", "duration_months", "when", "agency",
                "sponsor_uncertainty", "anchor", "assumption", "notes", "value", "tags",
                "as_of", "authorization_assumption", "owner", "probabilities", "cost_ref"}


class MissingInputs(ValueError):
    """Raised by the loader when a file holds nulls. `audit` is the full listing."""

    def __init__(self, audit: dict):
        self.audit = audit
        super().__init__(render(audit))


def _is_null(entry: dict, key: str) -> bool:
    return key in entry and entry[key] is None


def _rejoin(entry: object, known: set[str], where: str, file: str, problems: list[dict],
            cuts_only: bool = False) -> dict:
    """Undo the split YAML makes at an unquoted comma inside braces: `{item: a, b, low: 1}`
    is read as item "a" plus a key "b" with no value. The pieces are joined back for
    display and the split is reported; the file is not changed. With `cuts_only` nothing
    else is reported: any other key is kept as written, for the schema to judge."""
    if not isinstance(entry, dict):
        if not cuts_only:
            problems.append({"file": file, "where": where, "null": False,
                             "problem": "is not a mapping of keys to values"})
        return {}
    clean: dict = {}
    last_text_key = None
    cut: dict[str, list[str]] = {}
    for key, value in entry.items():
        if key in known:
            clean[key] = value
            last_text_key = key if isinstance(value, str) else None
        elif value is None and last_text_key is not None:
            clean[last_text_key] = f"{clean[last_text_key]}, {key}"
            cut.setdefault(last_text_key, []).append(str(key))
        elif cuts_only:
            clean[key] = value
        else:
            problems.append({"file": file, "where": where, "null": value is None,
                             "problem": f"unknown key `{key}`"})
    for key, pieces in cut.items():
        problems.append({
            "file": file, "where": where, "null": False, "cut_at_commas": len(pieces),
            "cut_keys": pieces,
            "problem": f"`{key}` was cut at {len(pieces)} unquoted comma(s): YAML read "
                       + ", ".join(f'"{piece}"' for piece in pieces)
                       + " as separate key(s) with no value. Put the whole value in quotes. "
                         f"As written it reads: \"{clean[key]}\"",
        })
    return clean


def _confirmer(file: str, where: str, item: dict, **more) -> dict | None:
    """A missing `who_can_confirm`, absent or null. It is asked of the user for the
    scenario at hand, never guessed, and it stops the math until it is filled in."""
    if item.get("who_can_confirm"):
        return None
    what = item.get("text") or item.get("name") or ""
    return {"file": file, "where": where, "field": "who_can_confirm",
            "detail": what, "null": True, "kind": "confirmer",
            "owner": item.get("owner"), **more}


def _label(entry: dict, index: int, noun: str) -> str:
    return f"{noun} {entry['id']}" if entry.get("id") else f"{noun} {index + 1}"


def _triple_nulls(value: object, prefix: str = "") -> list[str]:
    if not isinstance(value, dict):
        return [f"{prefix}{name}" for name in TRIPLE] if value is None else []
    return [f"{prefix}{name}" for name in TRIPLE if value.get(name) is None]


def _find_assumption(assumption_id: object, model: dict, record: dict | None) -> dict | None:
    for source in (model.get("assumptions") or [], (record or {}).get("assumptions") or []):
        for item in source:
            if isinstance(item, dict) and item.get("id") == assumption_id:
                return item
    return None


def audit_model(raw: dict, file: str, record: dict | None = None) -> dict:
    """Nulls and gaps in one cost model. `record` is the raw decision record, if the
    model is read through one: its assumptions and uncertainties can be referred to."""
    unanchored: list[dict] = []
    missing: list[dict] = []
    problems: list[dict] = []
    also: list[dict] = []
    left_open: list[dict] = []
    option = raw.get("model_id") or raw.get("option_id") or "?"

    def miss(where: str, field: str, detail: str, null: bool = True) -> None:
        missing.append({"file": file, "option": option, "where": where, "field": field,
                        "detail": detail, "null": null})

    for index, entry in enumerate(raw.get("assumptions") or []):
        if isinstance(entry, dict):
            found = _confirmer(file, _label(entry, index, "assumption"), entry, option=option)
            if found:
                missing.append(found)

    lines = raw.get("lines") or []
    no_unit = 0
    for index, entry in enumerate(lines):
        where = _label(entry if isinstance(entry, dict) else {}, index, "line")
        line = _rejoin(entry, LINE_KEYS, where, file, problems)
        kind = line.get("timing", line.get("type"))
        wbs = line.get("wbs")
        if wbs == FEE_WBS:
            nulls = (_triple_nulls(line.get("fixed_annual"), "fixed_annual.")
                     + _triple_nulls(line.get("revenue_share_pct"), "revenue_share_pct.")
                     + (["annual_minimum"] if line.get("annual_minimum") is None else []))
        else:
            nulls = [name for name in TRIPLE if line.get(name) is None]
            if "unit" not in line:
                no_unit += 1
        anchor, assumption = line.get("anchor"), line.get("assumption")
        if anchor and assumption:
            basis = f"names both anchor {anchor} and assumption {assumption}; a line has one basis"
        elif anchor:
            basis = f"anchor {anchor} is named" + ("; no amount has been taken from it" if nulls else "")
        elif assumption:
            basis = f"assumption {assumption} is named" + ("; it gives no amount yet" if nulls else "")
        else:
            basis = "no published anchor and no owned assumption"
        if nulls or not (anchor or assumption) or (anchor and assumption):
            unanchored.append({
                "file": file, "option": option, "line": where, "wbs": wbs,
                "item": line.get("item", line.get("description", "")),
                "null_fields": nulls, "basis": basis,
                "null": bool(nulls) or _is_null(line, "assumption") or _is_null(line, "anchor"),
            })
        if wbs == "contingency" and nulls:
            cls = raw.get("estimate_class")
            left_open.append({
                "file": file, "where": where, "null": False,
                "detail": (f"contingency will be checked against the Class {cls} range once there is "
                           if cls is not None else
                           "contingency will be checked against the model's estimate-class range "
                           "once there is ")
                          + "a cost basis. No reserve has been filled in, and none has been "
                            "validated."})
        if _is_null(line, "start_month"):
            if kind == "contingent":
                left_open.append({"file": file, "where": where, "null": True,
                                  "detail": "start_month is null: a contingent cost has no fixed "
                                            "date. The stress case charges it in the last month "
                                            "of the horizon and says so."})
            else:
                miss(where, "start_month", "the month this cost starts")
        for key in sorted(line):
            if line[key] is None and key not in NULL_IS_FINE and key not in TRIPLE and key not in (
                    "start_month", "annual_minimum", "fixed_annual", "revenue_share_pct"):
                detail = ("months to reach full staffing, or remove the key if there is no ramp"
                          if key == "ramp" else "null")
                miss(where, key, detail)
    if no_unit:
        also.append({"file": file, "null": False,
                     "detail": f"{no_unit} cost line(s) give no `unit`. State what each amount is "
                               "per (USD per month, USD per year, USD per assessment): a recurring "
                               "amount is charged every month unless `period_months` says otherwise."})
    if lines and not any(isinstance(entry, dict) and entry.get("id") for entry in lines):
        also.append({"file": file, "null": False,
                     "detail": "Cost lines carry no `id`; reports refer to them by position "
                               "(line 1, line 2, ...). Add ids to name them."})

    rate_id = raw.get("discount_rate")
    if rate_id is None:
        miss("model", "discount_rate", "the id of the owned assumption that holds the discount rate",
             null="discount_rate" in raw)
    else:
        found = _find_assumption(rate_id, raw, record)
        if found is None:
            miss("model", "discount_rate", f"assumption {rate_id} is not defined in this model"
                 + (" or in the decision record" if record is not None else
                    "; if it is in the decision record, read the model through the record"),
                 null=False)
        elif found.get("value") is None:
            miss("model", "discount_rate", f"assumption {rate_id} has no `value`: the discount "
                 "rate is an owned assumption and the run stops without it",
                 null=_is_null(found, "value") or _is_null(found, "basis") or found.get("range") is None)

    depends = False
    for index, entry in enumerate(raw.get("revenue") or []):
        where = f"revenue {entry.get('id') or entry.get('stream') or index + 1}" if isinstance(entry, dict) \
            else f"revenue {index + 1}"
        rev = _rejoin(entry, REVENUE_KEYS, where, file, problems)
        depends = depends or bool(rev.get("depends_on_authorization"))
        for key, what in (("acv", "annual contract value"), ("p_stage", "probability of closing"),
                          ("ramp", "share of the annual value realised in each contract year"),
                          ("earliest_month", "the first month revenue can start")):
            value = rev.get(key)
            if value is None:
                miss(where, key, what, null=key in rev)
            elif isinstance(value, str) and key in ("acv", "ramp"):
                found = _find_assumption(value, raw, record)
                if found is None:
                    miss(where, key, f"refers to assumption {value}, which is not defined", null=False)
                elif found.get("value") is None:
                    miss(where, key, f"refers to assumption {value}, which has no `value`",
                         null=_is_null(found, "value") or found.get("range") is None
                         or _is_null(found, "basis"))
            elif isinstance(value, str) and key == "p_stage":
                known = {item.get("id"): item for item in (record or {}).get("uncertainties") or []
                         if isinstance(item, dict)}
                if value not in known:
                    miss(where, key, f"refers to uncertainty {value}, which is not defined"
                         + ("" if record is not None else " here; read the model through its "
                            "decision record"), null=False)
                elif known[value].get("p") is None:
                    miss(where, key, f"refers to uncertainty {value}, whose p is null", null=True)
    if depends and raw.get("authorization_month") is None:
        miss("model", "authorization_month", "revenue depends on authorization, so the model "
             "needs the month authorization is expected, with the owned assumption behind it "
             "(`authorization_assumption`)", null="authorization_month" in raw)

    economics = raw.get("unit_economics")
    if isinstance(economics, dict):
        if economics.get("revenue_per_tenant_month") is None:
            miss("unit_economics", "revenue_per_tenant_month", "revenue per tenant per month")
        calls = economics.get("model_call_cost_per_tenant_month")
        if not isinstance(calls, dict) or not calls:
            miss("unit_economics", "model_call_cost_per_tenant_month",
                 "model-call cost per tenant per month, for each provider", null=calls is None)
        else:
            for provider, value in calls.items():
                if value is None:
                    miss("unit_economics", f"model_call_cost_per_tenant_month.{provider}",
                         "model-call cost per tenant per month")
        if economics.get("hosting_cost_per_tenant_month") is None:
            miss("unit_economics", "hosting_cost_per_tenant_month", "hosting cost per tenant per month")
        if economics.get("managed_boundary_fee") is None:
            miss("unit_economics", "managed_boundary_fee",
                 "write `none` if this option pays no managed-boundary fee, a figure per tenant "
                 "per month, or `see lines.managed_boundary_fee`")

    return {"unanchored": unanchored, "missing": missing, "file_problems": problems,
            "also_needed": also, "left_open": left_open}


def _lists(raw: dict, file: str, problems: list[dict] | None = None) -> dict:
    """The record with every list field a list. One written as something else
    (`uncertainties: 3`) is reported and read as empty."""
    clean = dict(raw)
    for key in LIST_FIELDS:
        if clean.get(key) is not None and not isinstance(clean[key], list):
            if problems is not None:
                problems.append({"file": file, "where": key, "null": False,
                                 "problem": f"is not a list (it is written as {clean[key]!r}); "
                                            "nothing under it was read"})
            clean[key] = []
    return clean


def _null_paths(item: object, prefix: tuple = ()) -> list[tuple]:
    if item is None:
        return [prefix]
    if isinstance(item, dict):
        return [path for key, value in item.items() for path in _null_paths(value, prefix + (key,))]
    if isinstance(item, list):
        return [path for index, value in enumerate(item) for path in _null_paths(value, prefix + (index,))]
    return []


def _within(path: tuple, loc: tuple) -> bool:
    """A schema error's location is the path in the file, sometimes with the kind of
    value added (tree.2.terminal.payoff_ref for tree.2.payoff_ref, range.1.str for
    range.1): the path's parts, in order, are all in it."""
    rest = iter(loc)
    return bool(path) and bool(loc) and path[0] == loc[0] and all(part in rest for part in path)


def other_nulls(raw: dict, file: str) -> tuple[list[dict], list[str]]:
    """Every null in the record that audit_record does not read itself and that the
    record schema refuses: listed as Missing, so no null goes unlisted. Returns the
    listing and the path of every null that is accounted for."""
    paths = _null_paths(raw)
    read = [path for path in paths if _NULLS_READ.fullmatch(".".join(str(part) for part in path))]
    rest = [path for path in paths if path not in read]
    listed: list[tuple] = []
    if rest:
        from pydantic import ValidationError

        from schemas.decision_record import DecisionRecord
        try:
            DecisionRecord.model_validate(raw)
        except ValidationError as error:
            refused = [tuple(item["loc"]) for item in error.errors()
                       if item.get("input") is None and item["type"] != "extra_forbidden"]
            listed = [path for path in rest if any(_within(path, loc) for loc in refused)]
    missing = [{"file": file, "where": ".".join(str(part) for part in path), "field": "null",
                "detail": "a value is needed here", "null": True} for path in listed]
    return missing, [".".join(str(part) for part in path) for path in read + listed]


def audit_record(raw: dict, file: str) -> dict:
    """Nulls and gaps in the decision record itself (not its cost models)."""
    missing: list[dict] = []
    problems: list[dict] = []
    also: list[dict] = []
    left_open: list[dict] = []
    raw = _lists(raw, file, problems)

    def miss(where: str, field: str, detail: str, null: bool = True, **more) -> None:
        missing.append({"file": file, "where": where, "field": field, "detail": detail,
                        "null": null, **more})

    # A claim, option, ask or evidence entry whose text was cut at an unquoted comma
    # would otherwise be checked, costed or quoted without the words after the comma.
    for key, noun, known in (("claims", "claim", CLAIM_KEYS), ("options", "option", OPTION_KEYS),
                             ("asks", "ask", ASK_KEYS), ("evidence", "evidence", EVIDENCE_KEYS)):
        for index, entry in enumerate(raw.get(key) or []):
            if isinstance(entry, dict):
                _rejoin(entry, known, _label(entry, index, noun), file, problems, cuts_only=True)
    for index, entry in enumerate(raw.get("uncertainties") or []):
        where = _label(entry if isinstance(entry, dict) else {}, index, "uncertainty")
        item = _rejoin(entry, UNCERTAINTY_KEYS, where, file, problems)
        if item.get("p") is None:
            miss(where, "p", f"probability of: {item.get('name', '')}", null="p" in item,
                 kind="probability", owner=item.get("owner"),
                 who_can_confirm=item.get("who_can_confirm"),
                 evidence_needed=item.get("evidence_needed"))
        found = _confirmer(file, where, item)
        if found:
            missing.append(found)
    for node in raw.get("tree") or []:
        if isinstance(node, dict) and isinstance(node.get("probabilities"), list) \
                and any(value is None for value in node["probabilities"]):
            miss(f"chance node {node.get('id')}", "probabilities", "a null in the list",
                 kind="probability")
    for index, entry in enumerate(raw.get("assumptions") or []):
        where = _label(entry if isinstance(entry, dict) else {}, index, "assumption")
        item = _rejoin(entry, ASSUMPTION_KEYS, where, file, problems)
        gaps, null = [], False
        if item.get("basis") is None:
            gaps.append("basis")
            null = null or "basis" in item
        bounds = item.get("range")
        if bounds is None:
            gaps.append("range (for a yes/no statement, give the two alternatives)")
            null = null or "range" in item
        elif isinstance(bounds, (list, tuple)) and any(value is None for value in bounds):
            gaps.append("range")
            null = True
        if not item.get("owner"):
            gaps.append("owner")
        found = _confirmer(file, where, item)
        if found:
            missing.append(found)
        if gaps:
            miss(where, ", ".join(gaps), str(item.get("text", "")), null=null, kind="assumption",
                 owner=item.get("owner"))
        if _is_null(item, "value"):
            # Written as null on purpose: not known yet. It stops nothing unless a
            # calculation reads it (the discount rate is checked in the cost model).
            left_open.append({"file": file, "where": where, "null": True,
                              "detail": f"value is null, not known yet: {item.get('text', '')}"
                                        + (f"; who can confirm: {item['who_can_confirm']}"
                                           if item.get("who_can_confirm") else "")})
    for index, entry in enumerate(raw.get("asks") or []):
        if not isinstance(entry, dict):
            continue
        where = _label(entry, index, "ask")
        status = entry.get("status")
        if status != "committed":
            left_open.append({"file": file, "where": where, "null": False,
                              "detail": f"status {status}: not a commitment"
                                        + (" and not in writing" if status in ("heard", "asked")
                                           else "")
                                        + f" ({entry.get('party', '?')})"})
        unknown = [key for key in ("region", "framework", "received_via", "deadline")
                   if _is_null(entry, key)]
        if unknown:
            left_open.append({"file": file, "where": where, "null": True,
                              "detail": "not stated: " + ", ".join(unknown)})
    for index, entry in enumerate(raw.get("evidence") or []):
        if not isinstance(entry, dict):
            continue
        where = _label(entry, index, "evidence")
        unknown = [key for key in ("observed_on", "limits") if _is_null(entry, key)]
        if unknown:
            left_open.append({"file": file, "where": where, "null": True,
                              "detail": "not stated: " + ", ".join(unknown)})
    for index, entry in enumerate(raw.get("leveraged_services") or []):
        name = entry.get("service") if isinstance(entry, dict) else None
        where = f"leveraged service {index + 1}" + (f" ({name})" if name else "")
        item = _rejoin(entry, SERVICE_KEYS, where, file, problems)
        region = item.get("region")
        if region is None or str(region).strip().lower() in REGION_OPEN:
            left_open.append({"file": file, "where": where, "null": region is None,
                              "detail": "region unspecified; cannot confirm scope"})
        for key in ("service", "provider", "role"):
            if not item.get(key):
                miss(where, key, "needed to look the service up", null=key in item)
    criteria = raw.get("qualitative_criteria") or []
    options = [item.get("id") for item in raw.get("options") or [] if isinstance(item, dict)]
    unscored = []
    for entry in criteria:
        scores = entry.get("scores") if isinstance(entry, dict) else None
        name = entry.get("criterion", entry.get("name", "?")) if isinstance(entry, dict) else str(entry)
        lacking = [option for option in options
                   if not isinstance(scores, dict) or not isinstance(scores.get(option), dict)
                   or scores[option].get("score") is None]
        if lacking:
            unscored.append(f"{name} ({', '.join(str(option) for option in lacking)})")
    if unscored:
        left_open.append({"file": file, "where": "qualitative_criteria", "null": False,
                          "detail": "not scored yet, so the matrix shows them empty and no Tension "
                                    "note can be drawn: " + "; ".join(unscored)})
    return {"unanchored": [], "missing": missing, "file_problems": problems,
            "also_needed": also, "left_open": left_open}


def claims(record_path: str | Path) -> dict:
    """The claims to fact-check, read from the raw record so that a record with nulls
    can still be checked: the record's own claims, and one `leveraged_service` claim
    for each entry of `leveraged_services` (ids LS1, LS2, ...)."""
    from schemas.verdict import claim_text_hash     # here: this module loads no schema model

    record_path = Path(record_path)
    raw = _lists(_load(record_path), record_path.name)
    problems: list[dict] = []
    listed = []
    for index, entry in enumerate(raw.get("claims") or []):
        if not isinstance(entry, dict):
            continue
        # A claim cut at an unquoted comma is handed over whole, and the cut is reported.
        item = _rejoin(entry, CLAIM_KEYS, _label(entry, index, "claim"), record_path.name, problems,
                       cuts_only=True)
        if isinstance(item.get("text"), str):
            # The fact check copies this into `claim_text_sha256`, so the summary can tell
            # when a claim was reworded after its verdict was given.
            item["text_sha256"] = claim_text_hash(item["text"])
        listed.append(item)
    services = []
    for index, entry in enumerate(raw.get("leveraged_services") or []):
        item = _rejoin(entry, SERVICE_KEYS, f"leveraged service {index + 1}", record_path.name, problems)
        region = item.get("region")
        unspecified = region is None or str(region).strip().lower() in REGION_OPEN
        services.append({
            "id": f"LS{index + 1}", "type": "leveraged_service",
            "text": f"{item.get('service')} ({item.get('provider')}) is listed in the FedRAMP "
                    f"Marketplace with a certification that covers "
                    + ("the region used (none is given in the record)" if unspecified
                       else f"region {region}")
                    + f" and its role here: {item.get('role')}.",
            "service": item.get("service"), "provider": item.get("provider"),
            "region": region, "region_unspecified": unspecified,
            "models": item.get("models") or [], "role": item.get("role"),
        })
    return {"decision_id": raw.get("decision_id"), "as_of": str(raw.get("as_of")),
            "claims": listed, "leveraged_services": services, "file_problems": problems}


def _load(path: Path) -> dict:
    data = yamlsafe.load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping at the top level")
    return data


def audit(record_path: str | Path) -> dict:
    """The record and every cost model it points at."""
    record_path = Path(record_path)
    raw = _load(record_path)
    parts = [audit_record(raw, record_path.name)]
    more, null_paths = other_nulls(raw, record_path.name)
    parts[0]["missing"] += more
    raw = _lists(raw, record_path.name)
    refs: dict[str, set[str]] = {}
    for option in raw.get("options") or []:
        if isinstance(option, dict) and option.get("cost_ref"):
            refs.setdefault(str(option["cost_ref"]), set())
    for node in raw.get("tree") or []:
        if isinstance(node, dict) and isinstance(node.get("payoff_ref"), str) and "#" in node["payoff_ref"]:
            relative, _, scenario = node["payoff_ref"].partition("#")
            refs.setdefault(relative, set()).add(scenario)
    for relative, scenarios in refs.items():
        model_path = record_path.parent / relative
        if Path(relative).is_absolute() or not model_path.resolve().is_relative_to(record_path.parent.resolve()):
            # A file outside the record's folder is not the record's to read: it is not
            # opened, so nothing in it can be printed.
            parts.append({"unanchored": [], "missing": [], "left_open": [], "also_needed": [],
                          "file_problems": [{"file": relative, "where": "file", "null": False,
                                             "problem": "is outside the record's folder; it was not read"}]})
            continue
        if not model_path.is_file():
            parts.append({"unanchored": [], "missing": [], "left_open": [], "also_needed": [],
                          "file_problems": [{"file": relative, "where": "file", "null": False,
                                             "problem": "does not exist"}]})
            continue
        model = _load(model_path)
        part = audit_model(model, relative, raw)
        defined = {item.get("id") for item in model.get("scenarios") or [] if isinstance(item, dict)}
        absent = sorted(scenarios - defined - {"base"})
        if absent:
            part["also_needed"].append({
                "file": relative, "null": False,
                "detail": "The decision tree points at scenario(s) " + ", ".join(absent)
                          + ", which this model does not define under `scenarios`."})
        parts.append(part)
    result = combine(parts, str(record_path))
    # What the listing accounts for in the record itself, for the schema check that
    # follows it (schemas.validate): the nulls, and the keys made by a cut at a comma.
    result["null_paths"] = null_paths
    result["cut_keys"] = [key for item in parts[0]["file_problems"] for key in item.get("cut_keys", [])]
    return result


def combine(parts: list[dict], source: str) -> dict:
    result = {"source": source}
    for key in ("unanchored", "missing", "file_problems", "also_needed", "left_open"):
        result[key] = [item for part in parts for item in part[key]]
    blocking = result["unanchored"] + result["missing"] + result["file_problems"]
    # Nulls that stop the run. A null that is left open (an exit cost with no date) does not.
    result["nulls"] = sum(1 for key in ("unanchored", "missing", "file_problems")
                          for item in result[key] if item.get("null"))
    result["nulls_left_open"] = sum(1 for item in result["left_open"] if item.get("null"))
    result["complete"] = not blocking
    result["counts"] = {
        "unanchored_lines": len(result["unanchored"]),
        "missing_probabilities": sum(1 for item in result["missing"] if item.get("kind") == "probability"),
        "missing_assumptions": sum(1 for item in result["missing"] if item.get("kind") == "assumption"),
        "missing_confirmers": sum(1 for item in result["missing"] if item.get("kind") == "confirmer"),
        "missing_other": sum(1 for item in result["missing"] if item.get("kind") is None),
        "file_problems": len(result["file_problems"]),
        "also_needed": len(result["also_needed"]),
        "left_open": len(result["left_open"]),
    }
    return result


def render(found: dict) -> str:
    """The listing in plain text, one finding per line."""
    if found["complete"] and not found["left_open"] and not found["also_needed"]:
        return f"Nothing is missing in {found['source']}."
    counts = found["counts"]
    out = []
    if not found["complete"]:
        out.append(
            f"{STOP_LINE} {found['source']}, so no cost, NPV or expected value was "
            f"computed. Nothing was filled in. {counts['unanchored_lines']} cost line(s) "
            f"Unanchored; Missing: {counts['missing_probabilities']} probability(ies), "
            f"{counts['missing_assumptions']} assumption(s), {counts['missing_other']} other "
            f"input(s); {counts['file_problems']} file problem(s)."
            + (f" {counts['missing_confirmers']} item(s) need someone named who can confirm them."
               if counts["missing_confirmers"] else ""))
    by_option: dict[str, list[dict]] = {}
    for item in found["unanchored"]:
        by_option.setdefault(f"option {item['option']} ({item['file']})", []).append(item)
    for heading, items in by_option.items():
        out += ["", f"Unanchored cost lines, {heading}:"]
        for item in items:
            nulls = ("null: " + ", ".join(item["null_fields"])) if item["null_fields"] else "amounts given"
            out.append(f"  - {item['line']} [{item['wbs']}] {item['item']}: {nulls}; {item['basis']}")
    for kind, heading in (("probability", "Missing probabilities"),
                          ("assumption", "Missing assumption values (the owner supplies them)"),
                          ("confirmer", "Who can confirm, not yet named (ask the user for each, "
                                        "for this scenario)"),
                          (None, "Missing, other inputs")):
        items = [item for item in found["missing"] if item.get("kind") == kind]
        if not items:
            continue
        out += ["", heading + ":"]
        for item in items:
            line = f"  - {item['file']}, {item['where']}: {item['field']}"
            if item.get("detail"):
                line += f" ({item['detail']})"
            if item.get("owner"):
                line += f"; owner {item['owner']}"
            if item.get("who_can_confirm"):
                line += f"; who can confirm: {item['who_can_confirm']}"
            out.append(line)
    for key, heading, field in (("file_problems", "File problems (the file reads differently from "
                                                  "what was written)", "problem"),
                                ("also_needed", "Also needed once the nulls are filled", "detail"),
                                ("left_open", "Left open (stops nothing)", "detail")):
        if found[key]:
            out += ["", heading + ":"]
            for item in found[key]:
                where = f", {item['where']}" if item.get("where") else ""
                out.append(f"  - {item['file']}{where}: {item[field]}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("record", help="path to a decision record")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--claims", action="store_true",
                        help="print the claims to fact-check, with one claim for each "
                             "leveraged service, as JSON; works on a record with nulls")
    args = parser.parse_args(argv)
    try:
        if args.claims:
            print(json.dumps(claims(args.record), indent=2))
            return 0
        found = audit(args.record)
    except (OSError, ValueError, TypeError, AttributeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(found, indent=2) if args.json else render(found))
    return 0 if found["complete"] else EXIT_MISSING


if __name__ == "__main__":
    sys.exit(main())
