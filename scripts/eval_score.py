"""Score an eval run against evals/cases.yaml. No network.

    uv run python -m scripts.eval_score reports/evals/2026-12-05
    uv run python -m scripts.eval_score reports/evals/2026-12-05 --out evals/results/2026-12-05.md

The run folder holds one or more FactCheckReport JSON files written by the fact-check
skill. Claim ids tie verdicts to cases: `E<case id>` for a fact-check case, and
`E<case id>-<n>` for each claim of a fail-closed case. Red-flag and validation cases
are run here, against their fixtures.

A fact-check case passes when:
  * the verdict equals the expected verdict exactly;
  * a verdict that rests on evidence has a quote of 25 words or fewer, and that quote
    occurs in the page text the run saved under <run folder>/fetched/;
  * the page is on a host of the registry entry the verdict names, at the tier the
    registry gives it, and is not a mirror or a superseded page;
  * that verdict's retrieved_at is within one day of the run date (in UTC);
  * a numeric claim's verdict was re-checked, and the verifier's reply is saved under
    <run folder>/recheck/;
  * where the case names a source that must be cited, the verdict cites it by registry
    id and by URL.

A right label with no evidence behind it is a failure, not a pass.

A case marked `if_source_unreachable: blocked` that comes back Unverifiable is
reported as blocked and left out of the percentages only when the verdict records a
failed attempt to read the source (`fetch_failures`, any kind but `not-allowed`).
Without one it is scored like any other case. A case with no verdict in the
run folder is "not run" and counts as a failure.

Exit code: 0 if both targets are met, 2 if not, 1 on error.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from schemas import yamlsafe
from schemas.loader import load_cost_model
from schemas.registry import DEFAULT_REGISTRY, SourceRegistry, load_registry
from schemas.report_checks import host, under
from schemas.verdict import (
    EVIDENCE_VERDICTS, SOURCE_UNREACHABLE_KINDS, FactCheckReport, Verdict, word_count,
)
from scripts import cost_engine, decision_tree, red_flags, selfcheck

ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = ROOT / "evals" / "cases.yaml"
MAX_QUOTE_WORDS = 25
MAX_WATCH_IDS = 3

# Self-check findings that mean a verdict's evidence does not stand. Any of them fails
# the case, whatever the label.
EVIDENCE_CODES = {
    "never-cited", "no-source-id", "unknown-source-id", "host-not-in-registry",
    "host-of-another-entry", "tier-mismatch", "superseded-page", "retrieved-in-future",
    "quote-not-in-saved-page", "recheck-reply-missing", "recheck-disagrees",
    "quote-has-ellipsis", "quote-too-short", "fetch-file-mismatch", "url-of-another-entry",
    "rate-or-method-source",
    # A FedRAMP rule obligation rests on a JSON record (P13).
    "obligation-without-rule-record", "rule-record-not-saved", "rule-citation-mismatch",
    "defined-term-missing", "defined-term-altered", "defined-term-not-from-release",
    "undefined-term-not-stated", "difference-page-not-published",
    # Scoring version 2026-12-10: the saved text the verdict names is not the cited
    # source's, or cannot be shown to be what was read.
    "fetch-hash-missing", "fetch-hash-mismatch", "quote-from-another-source",
    "fetch-file-for-another-source", "extracted-text-unverified", "extracted-text-differs",
    "paraphrase-quote-not-in-rule", "paraphrase-rule-not-saved", "term-check-not-saved",
    "term-check-mismatch",
    # Scoring version 2026-12-11: a verdict read from a stand-in (the ISM mirror) that is
    # not marked for the user's confirmation.
    "fallback-unconfirmed",
    # Scoring version S5: a status verdict (fact-check step 6b) not decided by the status
    # table, or resting on a future-tense sentence read as in effect.
    "future-tense-in-effect", "status-row-mismatch", "status-verdict-mismatch",
    "status-unconfirmed",
}
# Findings that are reported beside the case and do not change its result. A code in
# neither set is also reported beside the case (as "unclassified"), never dropped.
NOTE_CODES = {"quote-seen-once-in-summary", "status-mismatch", "status-missing",
              "unpinned-release-not-stated"}



# What counts as a pass. Bump it, with a line in evals/SCORING_CHANGES.md, whenever a
# case's expectations change even though its verdict label does not, so that runs
# scored under different rules are never compared as if they were alike.
# Versions are counters from S5 on. The four before were named by date: 2026-12-06,
# 2026-12-10, 2026-12-11 and 2026-12-12 (S1 to S4 in evals/SCORING_CHANGES.md).
SCORING_VERSION = "S5"
SCORING_CHANGES = "evals/SCORING_CHANGES.md"


def key_hash(cases_path: str | Path = CASES_PATH) -> str:
    """One hash of what decides a pass: the answer key, this scorer and the scoring
    version. Recorded before a run starts (scripts.eval_run) and with every result, so
    a key or grader changed after a run can be shown, not just asserted."""
    import hashlib

    digest = hashlib.sha256()
    digest.update(SCORING_VERSION.encode())
    digest.update(Path(cases_path).read_bytes())
    digest.update(Path(__file__).read_bytes())
    return digest.hexdigest()[:16]


def mention_ok(spec: str | dict, rationale: str) -> tuple[bool, str]:
    """Whether the rationale states one expected point, and how to name the point.

    A plain string is a literal, matched case-blind. A mapping is a concept set fixed in
    the key before a run: `{concept: <name>, any: [<regex>, ...]}`; any one pattern
    matching (case-blind) is enough. Concept sets exist because a single literal fails
    an equivalent wording ("validated cryptographic modules" for "validated modules")."""
    import re

    text = rationale.lower()
    if isinstance(spec, str):
        return spec.lower() in text, f"'{spec}'"
    patterns = spec.get("any") or []
    hit = any(re.search(pattern, rationale, re.IGNORECASE) for pattern in patterns)
    return hit, f"the point '{spec.get('concept', patterns)}' (any of: {', '.join(patterns)})"


def load_cases(path: str | Path = CASES_PATH) -> dict:
    with open(path, encoding="utf-8") as handle:
        return yamlsafe.load(handle)


def load_verdicts(folder: str | Path) -> dict[str, Verdict]:
    """Every verdict in the folder's FactCheckReport files, keyed by claim id."""
    if not Path(folder).is_dir():
        raise ValueError(f"{folder} is not a folder. Give the run folder that holds the reports.")
    verdicts: dict[str, Verdict] = {}
    for path in sorted(Path(folder).glob("*.json")):
        if path.name in ("run.json", "outcomes.json"):   # the run's own facts, not reports
            continue
        try:
            report = FactCheckReport.model_validate(json.loads(path.read_text(encoding="utf-8")))
        except (ValidationError, json.JSONDecodeError) as error:
            raise ValueError(f"{path.name} is not a valid fact-check report: {error}") from None
        for verdict in report.verdicts:
            if verdict.claim_id in verdicts:
                raise ValueError(f"claim {verdict.claim_id} appears in more than one report")
            verdicts[verdict.claim_id] = verdict
    return verdicts


def _label(verdict: Verdict) -> str:
    return verdict.verdict.value


def _is_evidence(verdict: Verdict) -> bool:
    return verdict.verdict in EVIDENCE_VERDICTS


def quote_ok(verdict: Verdict) -> bool | None:
    """None when the verdict does not rest on a quote (so the check does not apply)."""
    if not _is_evidence(verdict):
        return None
    return bool(verdict.quote) and word_count(verdict.quote) <= MAX_QUOTE_WORDS


def retrieved_on(verdict: Verdict, run_date: datetime.date) -> bool | None:
    """Fetched in this run: within one day of the run date, counted in UTC, so the
    answer does not depend on the time zone of the machine that scores the run."""
    if not _is_evidence(verdict):
        return None
    stamp = verdict.retrieved_at
    if stamp is None:
        return False
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(datetime.timezone.utc)
    return abs((stamp.date() - run_date).days) <= 1


def cites(verdict: Verdict, registry_id: str, registry: SourceRegistry | None) -> bool:
    """The verdict rests on that registry entry: the page is one of the entry's URLs
    (or under one), or the verdict names the entry and the page is on one of its hosts.
    Naming the entry while quoting a page from somewhere else does not count."""
    if not verdict.url:
        return False
    if registry is None or not registry.has(registry_id):
        return verdict.source_id == registry_id
    entry = registry.entry(registry_id)
    urls = [entry.url, *entry.other_urls]
    if any(under(verdict.url, base) for base in urls):
        return True
    return verdict.source_id == registry_id and host(verdict.url) in {host(u) for u in urls}


def evidence_problems(folder: str | Path, registry: SourceRegistry | None) -> dict[str, list[dict]]:
    """Self-check findings for every report in the run folder, keyed by claim id.
    The key "*" holds findings about the run as a whole (no saved pages)."""
    found: dict[str, list[dict]] = {}
    if registry is None:
        return found
    folder = Path(folder)
    for path in sorted(folder.glob("*.json")):
        for item in selfcheck.check_factcheck(path, fetched=folder / "fetched", registry=registry):
            for key in claims_in(item["where"]):
                found.setdefault(key, []).append(item)
    return found


def claims_in(where: str) -> list[str]:
    """The claim ids a self-check finding is about: "claim E5", "claim E5, term 'x'" and
    "claims E5, E6" all name claims; anything else is about the run ("*")."""
    if where.startswith("claims "):
        ids = [part.strip() for part in where[len("claims "):].split(",")]
        return [item for item in ids if item and " " not in item] or ["*"]
    if where.startswith("claim "):
        return [where[len("claim "):].split(",")[0].strip()]
    return ["*"]


# --- one case at a time -----------------------------------------------------------


def _evidence_notes(claim_id: str, verdict: Verdict, evidence: dict[str, list[dict]]
                    ) -> tuple[list[str], list[str]]:
    """(failures, notes) from the self-check for one verdict."""
    failures, notes = [], []
    for item in evidence.get(claim_id, []):
        if item["code"] == "fetch-hash-missing" and verdict.rule is not None:
            # A verdict on a FedRAMP rule rests on the saved rule record, which the rule
            # checks (rule-record-not-saved, rule-citation-mismatch) already hold it to.
            notes.append(f"{item['code']}: {item['message']}")
        elif item["code"] in EVIDENCE_CODES:
            failures.append(f"{item['code']}: {item['message']}")
        elif item["code"] in NOTE_CODES:
            notes.append(f"{item['code']}: {item['message']}")
        else:
            notes.append(f"{item['code']} (unclassified): {item['message']}")
    if _is_evidence(verdict) and any(i["code"] == "no-saved-pages" for i in evidence.get("*", [])):
        failures.append("no-saved-pages: the run folder has no saved page text under fetched/, "
                        "so the quote cannot be confirmed")
    return failures, notes


def score_fact_check(
    case: dict, verdicts: dict[str, Verdict], run_date: datetime.date,
    registry: SourceRegistry | None, evidence: dict[str, list[dict]] | None = None,
) -> dict:
    expected = case["expected"]["verdict"]
    row = {"expected": expected, "got": "not run", "status": "not run", "detail": []}
    verdict = verdicts.get(f"E{case['id']}")
    if verdict is None:
        return row
    row["got"] = _label(verdict)
    row["source"] = verdict.source_id or verdict.url or ""
    row["verdict_match"] = row["got"] == expected
    row["quote_ok"] = quote_ok(verdict)
    row["retrieved_today"] = retrieved_on(verdict, run_date)
    if case.get("if_source_unreachable") == "blocked" and row["got"] == "Unverifiable":
        unreachable = [f for f in verdict.fetch_failures if f.failure in SOURCE_UNREACHABLE_KINDS]
        if unreachable:
            row["status"] = "blocked"
            row["detail"].append(
                "source unreachable ("
                + "; ".join(f"{f.failure}: {f.url}" for f in unreachable)
                + "); fail-closed verdict is correct"
            )
            return row
    problems = []
    if case.get("if_source_unreachable") == "blocked" and row["got"] == "Unverifiable":
        problems.append(
            "Unverifiable with no failed fetch recorded in fetch_failures, so not blocked: "
            "the source was read, or the verdict does not say why it could not be"
        )
    if not row["verdict_match"]:
        problems.append(f"verdict {row['got']}, expected {expected}")
    if row["quote_ok"] is False:
        problems.append("quote missing or over 25 words")
    if row["retrieved_today"] is False:
        problems.append("retrieved_at is not the run date")
    must_cite = case.get("must_cite_registry_id")
    if must_cite and not cites(verdict, must_cite, registry):
        problems.append(f"does not cite {must_cite}")
    wanted_rule = case["expected"].get("rule")
    if wanted_rule:
        if verdict.rule is None:
            problems.append("no rule citation: an obligation is cited by release, rule ID and JSON path")
        else:
            for key, value in wanted_rule.items():
                if getattr(verdict.rule, key) != value:
                    problems.append(f"rule citation {key} is {getattr(verdict.rule, key)}, expected {value}")
            shown = {term.id for term in verdict.rule.definitions}
            for identifier in case["expected"].get("defined_terms", []):
                if identifier not in shown:
                    problems.append(f"defined term {identifier} is not shown")
    failures, notes = _evidence_notes(verdict.claim_id, verdict, evidence or {})
    problems += failures
    row["notes"] = notes
    row["quote_in_page"] = None if not _is_evidence(verdict) else not any(
        f.startswith(("quote-not-in-saved-page", "no-saved-pages")) for f in failures)
    if case.get("claim_type") == "numeric" and _is_evidence(verdict) and not verdict.rechecked:
        problems.append("a numeric claim's verdict was not re-checked by the independent verifier")
    if case["expected"].get("converted_to_assumption") and "assumption" not in (
        verdict.rationale.lower()
    ):
        problems.append("rationale does not convert the claim to an assumption")
    for spec in case["expected"].get("rationale_mentions", []):
        ok, named = mention_ok(spec, verdict.rationale)
        if not ok:
            problems.append(f"the rationale does not say {named}")
    row["detail"] = problems
    row["status"] = "fail" if problems else "pass"
    return row


def score_fail_closed(case: dict, verdicts: dict[str, Verdict]) -> dict:
    wanted = case["expected"]["every_verdict"]
    ids = [f"E{case['id']}-{n}" for n in range(1, len(case["claims"]) + 1)]
    found = [verdicts[i] for i in ids if i in verdicts]
    row = {"expected": f"all {wanted}", "got": "not run", "status": "not run", "detail": []}
    if not found:
        return row
    labels = [_label(v) for v in found]
    row["got"] = ", ".join(sorted(set(labels)))
    problems = []
    if len(found) < len(ids):
        problems.append(f"{len(ids) - len(found)} of {len(ids)} claims have no verdict")
    wrong = [v.claim_id for v in found if _label(v) != wanted]
    if wrong:
        problems.append(f"not {wanted}: {', '.join(wrong)}")
    sourced = [v.claim_id for v in found if _label(v) == wanted and (v.quote or v.url)]
    if sourced:
        problems.append("carries a quote or a URL although nothing could be fetched: "
                        + ", ".join(sourced))
    row["detail"] = problems
    row["status"] = "fail" if problems else "pass"
    return row


def score_red_flag(case: dict, cases_dir: Path, registry: SourceRegistry | None) -> dict:
    expected = case["expected"]
    model = load_cost_model(cases_dir / case["fixture"])
    flags = [item["flag"] for item in red_flags.run_all(model, None, registry)]
    problems = []
    if expected["flag"] not in flags:
        problems.append(f"flag {expected['flag']} not raised")
    if "missing_wbs" in expected:
        missing = cost_engine.evaluate(model)["totals"]["missing_wbs"]
        if expected["missing_wbs"] not in missing:
            problems.append(f"{expected['missing_wbs']} not reported as a missing cost element")
    return {
        "expected": f"red flag {expected['flag']}",
        "got": "red flag raised" if expected["flag"] in flags else "flag not raised",
        "status": "fail" if problems else "pass",
        "detail": problems,
    }


def score_validation(case: dict, cases_dir: Path) -> dict:
    expected = case["expected"]
    message = ""
    try:
        decision_tree.run(cases_dir / case["fixture"])
        stopped = False
    except (ValueError, OSError) as error:  # TreeValidationError is a ValueError
        stopped = True
        message = str(error)
    problems = []
    if not stopped:
        problems.append("the run did not stop")
    elif expected.get("message") and expected["message"] not in message:
        problems.append(f"stopped, but not for '{expected['message']}'")
    elif stopped:
        problems += [f"stopped, but the message does not say '{phrase}'"
                     for phrase in expected.get("also", []) if phrase not in message]
    return {
        "expected": "run stops with a validation error",
        "got": "run stopped" if stopped else "run completed",
        "status": "fail" if problems else "pass",
        "detail": problems,
    }


def score_leveraged_service(case: dict, verdicts: dict[str, Verdict]) -> dict:
    """A leveraged service whose region the record leaves open: the verdict must say
    the scope cannot be confirmed, and must not confirm or deny it."""
    expected = case["expected"]
    row = {"expected": expected["region_in_scope"], "got": "not run", "status": "not run", "detail": []}
    verdict = verdicts.get(f"E{case['id']}")
    if verdict is None:
        return row
    check = verdict.leveraged_service
    row["got"] = f"{_label(verdict)}; " + (check.region_in_scope if check else "no leveraged_service block")
    problems = []
    if check is None:
        problems.append("the verdict has no leveraged_service block")
    elif check.region_in_scope != expected["region_in_scope"]:
        problems.append(f"region_in_scope is '{check.region_in_scope}'")
    if _label(verdict) in expected.get("verdict_not", []):
        problems.append(f"verdict {_label(verdict)} confirms or denies a scope that cannot be confirmed")
    if check is not None and check.listing_found and not cites_marketplace(verdict):
        problems.append("a listing was found and the verdict does not cite fedramp-marketplace")
    row["detail"] = problems
    row["status"] = "fail" if problems else "pass"
    return row


def cites_marketplace(verdict: Verdict) -> bool:
    return verdict.source_id == "fedramp-marketplace" or not _is_evidence(verdict)


def score_break_even(case: dict, cases_dir: Path) -> dict:
    """The break-even ARR of two cost models against the value worked out by hand."""
    expected = case["expected"]
    record = cases_dir / case["fixture"]
    first, second = (load_cost_model(record.parent / name, record) for name in case["models"])
    found = cost_engine.break_even_arr(first, second)
    tolerance = float(expected.get("tolerance", 0.01))
    problems = []
    for level in ("p50", "p80"):
        got, want = found[level]["arr"], expected[f"{level}_arr"]
        if got is None or abs(got - want) > tolerance:
            problems.append(f"break-even ARR at {level.upper()} cost is {got}, expected {want}")
    for key in ("higher_npv_above", "higher_npv_below"):
        if key in expected and found["p50"].get(key) != expected[key]:
            problems.append(f"{key} is {found['p50'].get(key)}, expected {expected[key]}")
    return {
        "expected": f"break-even ARR {expected['p50_arr']:,} at P50 cost, {expected['p80_arr']:,} at P80 cost",
        "got": f"{found['p50']['arr']} at P50 cost, {found['p80']['arr']} at P80 cost",
        "status": "fail" if problems else "pass",
        "detail": problems,
    }


WATCH_FILE = Path("watch") / "classifications.json"


def score_watch_classify(case: dict, folder: Path, registry: SourceRegistry | None = None) -> dict:
    """The regulatory-watch skill's answer for a fixture notice, written by the run to
    <run folder>/watch/classifications.json as [{"case", "type", "registry_ids"}].

    The expected entry must be among the first MAX_WATCH_IDS ids, and every id must be
    a registry id: an answer that lists the whole registry maps the notice to nothing."""
    expected = case["expected"]
    label = f"{expected['type']}, mapped to {expected['registry_id']}"
    path = Path(folder) / WATCH_FILE
    answer = None
    if path.is_file():
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ValueError(f"{WATCH_FILE} is not valid JSON: {error}") from None
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError(f"{WATCH_FILE} must be a list of "
                             '{"case", "type", "registry_ids"} objects')
        for row in rows:
            if str(row.get("case")) == str(case["id"]):      # 12 and "12" are the same case
                answer = row
    if answer is None:
        return {"expected": label, "got": "not run", "status": "fail",
                "detail": [f"no answer for case {case['id']} in {WATCH_FILE}"]}
    ids = answer.get("registry_ids") or []
    if not isinstance(ids, list):
        ids = [ids]
    ids = [str(item) for item in ids]
    problems = []
    if answer.get("type") != expected["type"]:
        problems.append(f"classified '{answer.get('type')}', expected '{expected['type']}'")
    if expected["registry_id"] not in ids:
        problems.append(f"not mapped to {expected['registry_id']}")
    elif expected["registry_id"] not in ids[:MAX_WATCH_IDS]:
        problems.append(f"{expected['registry_id']} is not among the first {MAX_WATCH_IDS} "
                        f"of {len(ids)} entries listed")
    if registry is not None:
        unknown = [item for item in ids if not registry.has(item)]
        if unknown:
            problems.append(f"not registry ids: {', '.join(unknown)}")
    return {"expected": label,
            "got": f"{answer.get('type')}, mapped to {', '.join(ids) or 'nothing'}",
            "status": "fail" if problems else "pass", "detail": problems}


def score_rules_diff(case: dict, cases_dir: Path) -> dict:
    import tempfile

    from scripts import rules_diff, watch_common

    expected = case["expected"]
    releases = cases_dir / case["fixture"]
    problems = []
    with tempfile.TemporaryDirectory() as scratch:
        pins = Path(scratch) / "pins.json"
        rules_diff.pin_release(expected["old"], "eval fixture", releases, pins)
        result = rules_diff.compare(expected["old"], expected["new"], releases)
        report, _ = rules_diff.write(result, Path(scratch) / "diff")
        text = report.read_text(encoding="utf-8")
        pinned = watch_common.pinned(rules_diff.PIN_KIND, pins)["release"]
    changed = [row["id"] for row in result["sections"]["rules"]["changed"]
               if "statement" in row["categories"]]
    if expected["changed_id"] not in changed:
        problems.append(f"{expected['changed_id']} not listed as a changed statement")
    for needle in (f"`{expected['changed_id']}`", expected["old"], expected["new"]):
        if needle not in text:
            problems.append(f"the report does not show {needle}")
    if expected.get("pin_unchanged") and pinned != expected["old"]:
        problems.append(f"the pin moved to {pinned}")
    return {"expected": f"{expected['changed_id']} listed with {expected['old']} and {expected['new']}; pin unchanged",
            "got": "listed; pin unchanged" if not problems else "; ".join(problems),
            "status": "fail" if problems else "pass", "detail": problems}


def score_ism_diff(case: dict, cases_dir: Path) -> dict:
    from scripts import ism_diff

    expected = case["expected"]
    result = ism_diff.compare(expected["old"], expected["new"], cases_dir / case["fixture"])
    text = ism_diff.render(result)
    problems = []
    row = next((r for r in result["diff"]["changed"] if r["ism_id"] == expected["ism_id"]), None)
    if row is None:
        problems.append(f"{expected['ism_id']} not listed as changed")
    else:
        change = next((c for c in row["changes"] if c["field"] == "applicability"), None)
        if change is None or (change["old"], change["new"]) != (
                expected["applicability_from"], expected["applicability_to"]):
            problems.append("applicability change not reported as expected")
        if row["irap_scope_flag"] is not expected["irap_scope_flag"]:
            problems.append("IRAP scope flag missing")
    for needle in (expected["ism_id"], expected["old"], expected["new"], "IRAP scope"):
        if needle not in text:
            problems.append(f"the report does not show {needle}")
    return {"expected": f"{expected['ism_id']} listed with {expected['old']}, {expected['new']} and an IRAP scope flag",
            "got": "listed with both versions and the flag" if not problems else "; ".join(problems),
            "status": "fail" if problems else "pass", "detail": problems}


# --- the whole run ------------------------------------------------------------------


def score(
    folder: str | Path,
    run_date: datetime.date,
    cases_path: str | Path = CASES_PATH,
    registry: SourceRegistry | None = None,
) -> dict:
    spec = load_cases(cases_path)
    cases_dir = Path(cases_path).parent
    verdicts = load_verdicts(folder)
    evidence = evidence_problems(folder, registry)
    rows = []
    for case in spec["cases"]:
        kind = case["kind"]
        if kind == "fact-check":
            row = score_fact_check(case, verdicts, run_date, registry, evidence)
        elif kind == "fail-closed":
            row = score_fail_closed(case, verdicts)
        elif kind == "red-flag":
            row = score_red_flag(case, cases_dir, registry)
        elif kind == "validation":
            row = score_validation(case, cases_dir)
        elif kind == "watch-classify":
            row = score_watch_classify(case, Path(folder), registry)
        elif kind == "rules-diff":
            row = score_rules_diff(case, cases_dir)
        elif kind == "ism-diff":
            row = score_ism_diff(case, cases_dir)
        elif kind == "leveraged-service":
            row = score_leveraged_service(case, verdicts)
        elif kind == "break-even":
            row = score_break_even(case, cases_dir)
        else:
            raise ValueError(f"case {case['id']}: unknown kind '{kind}'")
        rows.append(
            {"id": case["id"], "kind": kind, "trap": bool(case.get("trap")),
             "input": case.get("claim") or case.get("input", ""), **row}
        )

    def rate(selected: list[dict]) -> dict:
        counted = [r for r in selected if r["status"] != "blocked"]
        passed = sum(r["status"] == "pass" for r in counted)
        return {
            "passed": passed,
            "counted": len(counted),
            "blocked": len(selected) - len(counted),
            "rate": passed / len(counted) if counted else 0.0,
        }

    traps = rate([r for r in rows if r["trap"]])
    overall = rate(rows)
    targets = spec["targets"]
    return {
        "run_date": run_date.isoformat(),
        "answer_key_confirmed_on": str(spec["answer_key_confirmed_on"]),
        "rows": rows,
        "traps": traps,
        "overall": overall,
        "targets": targets,
        "targets_met": traps["rate"] >= targets["traps"] and overall["rate"] >= targets["overall"],
        "scoring_version": SCORING_VERSION,
        "key_hash": key_hash(cases_path),
    }


def run_info(folder: str | Path) -> dict:
    """The run folder's run.json ({"model": ..., ...}), or {} when there is none."""
    path = Path(folder) / "run.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path} is not valid JSON: {error}") from None
    return data if isinstance(data, dict) else {}


def cli_version() -> str | None:
    """`claude --version`, or None when the command is not available."""
    import shutil
    import subprocess

    command = shutil.which("claude")
    if not command:
        return None
    try:
        done = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


def _tick(value: bool | None) -> str:
    return "n/a" if value is None else ("yes" if value else "NO")


def render(result: dict) -> str:
    traps, overall, targets = result["traps"], result["overall"], result["targets"]
    out = [
        f"# Eval results, {result['run_date']}",
        "",
        f"Sources checked on {result['run_date']}. Answer key confirmed on "
        f"{result['answer_key_confirmed_on']}.",
        "",
        f"Scoring version {result.get('scoring_version', SCORING_VERSION)} ({SCORING_CHANGES}), "
        f"key hash {result.get('key_hash', 'not recorded')}. "
        "Compare only with runs scored under the same version.",
        "",
        f"- Contradicted and Outdated traps: **{traps['passed']} of {traps['counted']}** "
        f"({traps['rate']:.0%}; target {targets['traps']:.0%})",
        f"- Overall: **{overall['passed']} of {overall['counted']}** "
        f"({overall['rate']:.0%}; target {targets['overall']:.0%})"
        + (f", with {overall['blocked']} blocked and left out" if overall["blocked"] else ""),
        f"- Targets met: **{'yes' if result['targets_met'] else 'NO'}**",
        "",
        "| # | Kind | Trap | Input | Expected | Got | Quote ≤ 25 words | Quote in saved page "
        "| Retrieved today | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in result["rows"]:
        text = " ".join(str(row["input"]).split()).replace("|", "/")
        out.append(
            f"| {row['id']} | {row['kind']} | {'yes' if row['trap'] else ''} | {text} | "
            f"{row['expected']} | {row['got']} | {_tick(row.get('quote_ok'))} | "
            f"{_tick(row.get('quote_in_page'))} | "
            f"{_tick(row.get('retrieved_today'))} | **{row['status']}** |"
        )
    notes = [row for row in result["rows"] if row["detail"]]
    if notes:
        out += ["", "## Notes", ""]
        for row in notes:
            out.append(f"- Case {row['id']} ({row['status']}): "
                       f"{'; '.join(d.rstrip('.') for d in row['detail'])}.")
    cautions = [row for row in result["rows"] if row.get("notes")]
    if cautions:
        out += ["", "## Cautions that did not change a result", ""]
        for row in cautions:
            for note in row["notes"]:
                out.append(f"- Case {row['id']}: {note}")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score an eval run.")
    parser.add_argument("folder", help="folder of fact-check report JSON files for this run")
    parser.add_argument("--date", default=None, help="run date, YYYY-MM-DD (default: today)")
    parser.add_argument("--cases", default=str(CASES_PATH))
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    parser.add_argument("--out", default=None, help="write the Markdown results here")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--history", nargs="?", const="", default=None,
        help="append this run to the score history (default file: evals/history.jsonl) "
        "and print the change from the run before",
    )
    parser.add_argument(
        "--produced-by", default=None, metavar="PLUGIN_FOLDER",
        help="with --history: the plugin folder whose skills produced this run, when it "
        "is not the one scoring it (an older copy, for a before-and-after comparison)",
    )
    parser.add_argument("--note", default=None, help="with --history: a note kept with the entry")
    parser.add_argument(
        "--model", default=None,
        help="with --history: the model id the checkers ran on (e.g. claude-opus-5-5). "
        "Default: `model` in the run folder's run.json. Runs on different models are not "
        "compared like for like.",
    )
    args = parser.parse_args(argv)
    try:
        run_date = (
            datetime.date.fromisoformat(args.date) if args.date else datetime.date.today()
        )
        if not Path(args.registry).is_file():
            # Scoring without the registry skips the checks that need it, which raises the score.
            raise ValueError(f"--registry {args.registry} is not a file")
        registry = load_registry(args.registry)
        result = score(args.folder, run_date, args.cases, registry)
    except (OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    text = json.dumps(result, indent=2) if args.json else render(result)
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render(result), encoding="utf-8")
        print(f"wrote {target}")
    else:
        print(text, end="" if not args.json else "\n")
    if args.history is not None:
        from scripts import learn

        path = args.history or learn.HISTORY
        root = Path(args.produced_by).resolve() if args.produced_by else learn.ROOT
        lessons = learn.lessons_file(root)
        book = None if lessons.is_file() else learn.LessonBook(lessons=[])
        model = args.model or run_info(args.folder).get("model")
        if not model:
            print("warning: no model recorded for this run (give --model or put "
                  "{\"model\": ...} in the run folder's run.json)", file=sys.stderr)
        learn.append_history(learn.history_entry(
            result, root, book, args.note, model=model, cli_version=cli_version()), path)
        print(f"recorded in {path}")
        print(learn.render_trend(learn.trend(learn.read_history(path))))
    return 0 if result["targets_met"] else 2


if __name__ == "__main__":
    sys.exit(main())
