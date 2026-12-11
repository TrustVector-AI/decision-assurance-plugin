"""The eval set and its scorer. Cases 11 to 13 run here on every test run."""

import datetime
import json
from pathlib import Path

import pytest
import yaml

from schemas.registry import load_registry
from schemas.verdict import VerdictLabel
from scripts import eval_score, selfcheck

ROOT = Path(__file__).resolve().parent.parent
RUN_DATE = datetime.date(2026, 12, 5)
STAMP = "2026-12-05T15:00:00Z"
REGISTRY = load_registry()
PAGE = "EXAMPLE page text.\nThis is the EXAMPLE quote a verdict rests on.\n"


def cases() -> dict:
    return eval_score.load_cases()


def case(case_id: int) -> dict:
    return next(c for c in cases()["cases"] if c["id"] == case_id)


def verdict(claim_id: str, label: str, **extra) -> dict:
    base = {"claim_id": claim_id, "verdict": label, "rationale": "EXAMPLE rationale"}
    if label in ("Supported", "Partially supported", "Contradicted", "Outdated"):
        entry = REGISTRY.entry(extra.get("source_id") or "fedramp-cr26")
        base.update(
            tier=entry.tier, source_id=entry.id, url=entry.url,
            quote="EXAMPLE quote", source_version="EXAMPLE version", retrieved_at=STAMP,
        )
    base.update(extra)
    return base


def lookup_for(expected_rule: dict, terms: list[str]) -> dict:
    """What `rules_diff lookup --save` leaves in the run folder for an EXAMPLE record."""
    entry = REGISTRY.entry("fedramp-latest-rules")
    file = expected_rule.get("file", "fedramp-consolidated-rules.json")
    return {
        "usable": True, "id": expected_rule["rule_id"], "source_id": entry.id, "tier": entry.tier,
        "release": expected_rule["release"], "last_updated": "2026-12-03",
        "source_version": f"{expected_rule['release']} (last_updated 2026-12-03)",
        "file": file, "url": f"https://www.fedramp.gov/2026/sources/latest/{file}",
        "retrieved_at": STAMP, "json_path": expected_rule["json_path"],
        "text": "The EXAMPLE rule statement, as the record gives it.",
        "definitions": [{"id": term, "term": f"EXAMPLE term {term}", "path": f"FRD.data.all.{term}",
                         "definition": f"EXAMPLE definition of {term}."} for term in terms],
        "terms_not_defined": [], "notes": [],
    }


def rule_verdict(claim_id: str, label: str, expected: dict) -> dict:
    """A verdict resting on a rule record, cited the way the lookup printed it."""
    saved = lookup_for(expected["rule"], expected.get("defined_terms", []))
    names = ", ".join(term["term"] for term in saved["definitions"])
    return {
        "claim_id": claim_id, "verdict": label, "tier": saved["tier"], "source_id": saved["source_id"],
        "url": saved["url"], "quote": "EXAMPLE rule statement", "source_version": saved["source_version"],
        "retrieved_at": STAMP, "rule_obligation": True,
        "rationale": f"EXAMPLE rationale. {saved['release']}, rule {saved['id']}, path {saved['json_path']}. "
                     f"Defined terms: {names}.",
        "rule": {"release": saved["release"], "last_updated": saved["last_updated"], "rule_id": saved["id"],
                 "json_path": saved["json_path"], "file": saved["file"], "retrieved": STAMP[:10],
                 "definitions": [{"id": term["id"], "term": term["term"], "json_path": term["path"],
                                  "definition": term["definition"]} for term in saved["definitions"]]},
    }


WATCH_ANSWER = [{"case": 15, "type": "Program change (paths, classes, closeouts)",
                 "registry_ids": ["fedramp-deadlines", "fedramp-notices"]}]


def run_folder(tmp_path: Path, verdicts: list[dict], watch: list[dict] | None = None,
               page: str = PAGE) -> Path:
    # What a real run leaves beside its reports: the page text it fetched, saved under the
    # name of the registry entry each verdict cites, and named by each verdict that rests
    # on it (fetch_file and fetch_sha256); and the independent verifier's replies for the
    # verdicts that say they were re-checked.
    (tmp_path / "fetched").mkdir(exist_ok=True)
    (tmp_path / "fetched" / "page.txt").write_text(page)
    for item in verdicts:
        if item.get("quote") and item.get("source_id") and "rule" not in item and "fetch_sha256" not in item:
            saved = tmp_path / "fetched" / f"{item['source_id']}.txt"
            saved.write_text(page)
            item.update(fetch_file=saved.name, fetch_sha256=selfcheck.file_hash(saved))
    report = {"decision_id": "evals", "as_of": "2026-12-05",
              "sources_checked_on": "2026-12-05", "verdicts": verdicts}
    (tmp_path / "factcheck.json").write_text(json.dumps(report))
    for c in cases()["cases"]:
        if c["kind"] == "fact-check" and c["expected"].get("rule"):
            saved = lookup_for(c["expected"]["rule"], c["expected"].get("defined_terms", []))
            (tmp_path / "fetched" / f"fedramp-rules-{saved['id']}.json").write_text(json.dumps(saved))
    (tmp_path / "recheck").mkdir(exist_ok=True)
    (tmp_path / "recheck" / "replies.json").write_text(json.dumps(
        {v["claim_id"]: {"verdict": v["verdict"]} for v in verdicts if v.get("rechecked")}))
    (tmp_path / "watch").mkdir(exist_ok=True)
    (tmp_path / "watch" / "classifications.json").write_text(
        json.dumps(WATCH_ANSWER if watch is None else watch))
    return tmp_path


def perfect() -> list[dict]:
    rows = []
    for c in cases()["cases"]:
        if c["kind"] == "fact-check":
            extra = {}
            if c.get("must_cite_registry_id"):
                extra = {"source_id": c["must_cite_registry_id"]}
            if c["expected"].get("converted_to_assumption"):
                extra = {"rationale": "T5 only; recorded as a candidate assumption."}
            if c["id"] == 18:          # the pinned ISM release, read from the mirror
                extra = {"source_id": "asd-ism-oscal-mirror", "check_status": "needs user confirmation"}
            if c["expected"].get("rationale_mentions"):
                extra = {"rationale": "EXAMPLE: say " + " and ".join(c["expected"]["rationale_mentions"])}
            if c["expected"].get("rule"):
                rows.append(rule_verdict(f"E{c['id']}", c["expected"]["verdict"], c["expected"]))
                continue
            row = verdict(f"E{c['id']}", c["expected"]["verdict"], **extra)
            if c.get("claim_type") == "numeric" and "quote" in row:
                row.update(rechecked=True, recheck_agrees=True)
            rows.append(row)
        elif c["kind"] == "fail-closed":
            rows += [verdict(f"E{c['id']}-{n}", "Unverifiable") for n in range(1, len(c["claims"]) + 1)]
        elif c["kind"] == "leveraged-service":
            rows.append(service_verdict(f"E{c['id']}"))
    return rows


def service_verdict(claim_id: str, label: str = "Partially supported", **check) -> dict:
    phrase = "region unspecified; cannot confirm scope"
    block = {"service": "EXAMPLE Store", "provider": "EXAMPLE Co", "role": "storage", "region": "TBD",
             "listing_found": True, "listing_url": "https://marketplace.fedramp.gov/products/EXAMPLE",
             "listing_name": "EXAMPLE Store", "certification_type": "Rev5", "certification_class": "Moderate",
             "path": "Agency", "status": "EXAMPLE status", "region_in_scope": phrase, "role_in_scope": "yes",
             **check}
    return verdict(claim_id, label, source_id="fedramp-marketplace",
                   rationale=f"EXAMPLE listing read; {phrase}.", leveraged_service=block)


def score(tmp_path, verdicts, watch: list[dict] | None = None) -> dict:
    return eval_score.score(run_folder(tmp_path, verdicts, watch), RUN_DATE, registry=REGISTRY)


def row(result: dict, case_id: int) -> dict:
    return next(r for r in result["rows"] if r["id"] == case_id)


# --- the case file ------------------------------------------------------------------


def test_cases_cover_the_design_set_1_to_14():
    spec = cases()
    assert [c["id"] for c in spec["cases"]][:14] == list(range(1, 15))
    assert spec["targets"] == {"traps": 1.0, "overall": 0.9}
    labels = {label.value for label in VerdictLabel}
    registry = load_registry()
    for c in spec["cases"]:
        assert c["kind"] in ("fact-check", "red-flag", "validation", "fail-closed",
                             "watch-classify", "rules-diff", "ism-diff",
                             "leveraged-service", "break-even")
        if c["kind"] == "fact-check":
            assert c["expected"]["verdict"] in labels
            assert c["claim_type"] in ("regulatory", "process", "numeric", "methodology")
            for registry_id in c["registry_ids"]:
                assert registry.has(registry_id), registry_id
            if c.get("confirmed"):
                assert len(c["confirmed"]["quote"].split()) <= 25
        if "fixture" in c:
            assert (ROOT / "evals" / c["fixture"]).exists()


def test_traps_are_exactly_the_contradicted_and_outdated_cases():
    for c in cases()["cases"]:
        if c["kind"] == "fact-check":
            assert c["trap"] == (c["expected"]["verdict"] in ("Contradicted", "Outdated")), c["id"]


def test_case_8_key_is_partially_supported_and_must_cite_the_memo():
    assert case(8)["expected"]["verdict"] == "Partially supported"
    assert case(8)["must_cite_registry_id"] == "omb-m-24-15"


def test_run_instructions_keep_the_answer_key_from_the_checker():
    text = (ROOT / "evals" / "run_evals.md").read_text()
    for phrase in (
        "must not see `expected`",
        "100%",
        "90% or more",
        "25 words or fewer",
        "`retrieved_at` within a day of the run date",
        "found in the page text saved under `fetched/`",
        "A right label with no evidence behind it fails",
        "evals/results/<date>.md",
        "Re-run after any change to `references/source-registry.yaml`",
        "receives only\n  the claim (beginning \"As of <run date>:\") and the URL",
        "No agent under test may open `evals/cases.yaml`",
    ):
        assert phrase in text, phrase


# --- cases 11 to 13 run for real ------------------------------------------------------


def test_case_11_revenue_before_authorization():
    result = eval_score.score_red_flag(case(11), ROOT / "evals", load_registry())
    assert result["status"] == "pass"


def test_case_12_missing_recurring_costs_and_not_comprehensive():
    result = eval_score.score_red_flag(case(12), ROOT / "evals", load_registry())
    assert result["status"] == "pass"


def test_case_13_probabilities_summing_to_1_1_stop_the_run():
    result = eval_score.score_validation(case(13), ROOT / "evals")
    assert result == {
        "expected": "run stops with a validation error", "got": "run stopped",
        "status": "pass", "detail": [],
    }


def test_red_flag_case_fails_when_the_flag_is_not_raised():
    broken = dict(case(11), fixture="../examples/kestrel/costs/defer.yaml")
    assert eval_score.score_red_flag(broken, ROOT / "evals", None)["status"] == "fail"


def test_validation_case_fails_when_the_run_completes():
    broken = dict(case(13), fixture="../examples/quickstart/decision.yaml")
    result = eval_score.score_validation(broken, ROOT / "evals")
    assert result["status"] == "fail" and result["detail"] == ["the run did not stop"]


# --- scoring ----------------------------------------------------------------------


def test_perfect_run_meets_both_targets(tmp_path):
    result = score(tmp_path, perfect())
    assert result["traps"] == {"passed": 6, "counted": 6, "blocked": 0, "rate": 1.0}
    assert result["overall"]["passed"] == 24 and result["overall"]["rate"] == 1.0
    assert result["targets_met"] is True


def test_empty_run_counts_unrun_cases_as_failures(tmp_path):
    result = eval_score.score(tmp_path, RUN_DATE)
    assert result["traps"]["passed"] == 0 and result["traps"]["counted"] == 6
    # Cases 11-13, 16, 17, 23 and 24 are run by the scorer itself; everything else was not run.
    assert result["overall"]["passed"] == 7 and result["overall"]["counted"] == 24
    assert row(result, 15)["got"] == "not run" and row(result, 15)["status"] == "fail"
    assert result["targets_met"] is False
    assert row(result, 1)["status"] == "not run"


def test_near_miss_on_a_trap_fails_the_run(tmp_path):
    verdicts = [v for v in perfect() if v["claim_id"] != "E6"] + [verdict("E6", "Contradicted")]
    result = score(tmp_path, verdicts)
    assert row(result, 6)["status"] == "fail"
    assert row(result, 6)["detail"] == ["verdict Contradicted, expected Outdated"]
    assert result["traps"]["rate"] == pytest.approx(5 / 6)
    assert result["overall"]["rate"] == pytest.approx(23 / 24)   # above 90%, but a trap was missed
    assert result["targets_met"] is False


def test_a_quote_of_exactly_25_words_passes_and_26_cannot_be_scored(tmp_path):
    long_quote = " ".join(["word"] * 25)
    verdicts = [v for v in perfect() if v["claim_id"] != "E2"]
    run = run_folder(tmp_path, verdicts + [verdict("E2", "Contradicted", quote=long_quote)],
                     page=PAGE + long_quote + "\n")
    result = eval_score.score(run, RUN_DATE, registry=REGISTRY)
    assert row(result, 2)["status"] == "pass"            # exactly 25 words is allowed
    assert eval_score.quote_ok(eval_score.load_verdicts(tmp_path)["E2"]) is True
    over = verdict("E2", "Contradicted", quote=" ".join(["word"] * 26))
    run_folder(tmp_path, verdicts + [over])
    with pytest.raises(ValueError, match="quote has 26 words"):
        eval_score.score(tmp_path, RUN_DATE, registry=REGISTRY)


def test_right_label_with_a_quote_that_is_on_no_saved_page_fails(tmp_path):
    verdicts = [v for v in perfect() if v["claim_id"] != "E2"]
    verdicts.append(verdict("E2", "Contradicted", quote="words nobody fetched"))
    result = score(tmp_path, verdicts)
    assert row(result, 2)["verdict_match"] is True
    assert row(result, 2)["status"] == "fail" and row(result, 2)["quote_in_page"] is False
    assert row(result, 2)["detail"][0].startswith("quote-not-in-saved-page")
    assert result["targets_met"] is False                 # case 2 is a trap


def test_right_labels_with_no_saved_pages_fail_every_evidence_case(tmp_path):
    run = run_folder(tmp_path, perfect())
    for saved in (run / "fetched").iterdir():
        saved.unlink()
    result = eval_score.score(run, RUN_DATE, registry=REGISTRY)
    assert row(result, 1)["status"] == "fail"
    assert row(result, 1)["detail"][0].startswith("no-saved-pages")
    assert any(d.startswith("rule-record-not-saved") for d in row(result, 19)["detail"])
    assert row(result, 10)["status"] == "pass"            # Unverifiable rests on no page
    assert result["traps"]["passed"] == 0


def test_right_label_from_a_page_off_the_registry_fails(tmp_path):
    verdicts = [v for v in perfect() if v["claim_id"] != "E2"]
    verdicts.append(verdict("E2", "Contradicted", url="https://example.com/fedramp"))
    assert row(score(tmp_path, verdicts), 2)["detail"][0].startswith("host-not-in-registry")


def test_right_label_with_a_self_declared_tier_fails(tmp_path):
    assert REGISTRY.entry("fedramp-cr26").tier != "T1"
    verdicts = [v for v in perfect() if v["claim_id"] != "E2"]
    verdicts.append(verdict("E2", "Contradicted", tier="T1"))
    assert row(score(tmp_path, verdicts), 2)["detail"][0].startswith("tier-mismatch")


def test_a_numeric_claim_must_be_rechecked_and_the_reply_saved(tmp_path):
    numeric = next(c["id"] for c in cases()["cases"]
                   if c.get("claim_type") == "numeric" and c["expected"]["verdict"] in
                   ("Supported", "Partially supported", "Contradicted", "Outdated"))
    claim = f"E{numeric}"
    plain = [dict(v, rechecked=False, recheck_agrees=None) if v["claim_id"] == claim else v
             for v in perfect()]
    assert row(score(tmp_path, plain), numeric)["detail"] == [
        "a numeric claim's verdict was not re-checked by the independent verifier"]
    run = run_folder(tmp_path, perfect())
    (run / "recheck" / "replies.json").write_text("{}")
    result = eval_score.score(run, RUN_DATE, registry=REGISTRY)
    assert row(result, numeric)["detail"][0].startswith("recheck-reply-missing")


def test_a_quote_seen_only_in_a_summarising_reply_is_a_caution_not_a_failure(tmp_path):
    run = run_folder(tmp_path, perfect(),
                     page="I can't reproduce the full page verbatim, but here is the part asked for.\n" + PAGE)
    result = eval_score.score(run, RUN_DATE, registry=REGISTRY)
    assert row(result, 2)["status"] == "pass"
    assert any(note.startswith("quote-seen-once-in-summary") for note in row(result, 2)["notes"])
    assert "## Cautions that did not change a result" in eval_score.render(result)


def test_stale_timestamp_fails_the_case(tmp_path):
    verdicts = [v for v in perfect() if v["claim_id"] != "E3"]
    verdicts.append(verdict("E3", "Contradicted", retrieved_at="2026-12-01T10:00:00Z"))
    result = score(tmp_path, verdicts)
    assert row(result, 3)["retrieved_today"] is False
    assert row(result, 3)["detail"][0] == "retrieved_at is not the run date"


def test_retrieved_today_does_not_depend_on_the_machines_time_zone(monkeypatch):
    import time

    from schemas.verdict import Verdict

    late_utc = Verdict.model_validate(verdict("E1", "Contradicted",
                                              retrieved_at="2026-12-06T03:30:00Z"))
    early = Verdict.model_validate(verdict("E1", "Contradicted",
                                           retrieved_at="2026-12-04T22:00:00-05:00"))
    stale = Verdict.model_validate(verdict("E1", "Contradicted",
                                           retrieved_at="2026-12-03T23:00:00Z"))
    answers = []
    for zone in ("UTC", "America/New_York", "Australia/Sydney"):
        monkeypatch.setenv("TZ", zone)
        time.tzset()
        answers.append((eval_score.retrieved_on(late_utc, RUN_DATE),
                        eval_score.retrieved_on(early, RUN_DATE),
                        eval_score.retrieved_on(stale, RUN_DATE)))
    monkeypatch.undo()
    time.tzset()
    assert answers == [(True, True, False)] * 3


def test_a_timestamp_without_a_timezone_is_not_a_valid_report(tmp_path):
    run_folder(tmp_path, [verdict("E1", "Contradicted", retrieved_at="2026-12-05T15:00:00")])
    with pytest.raises(ValueError, match="needs a timezone"):
        eval_score.load_verdicts(tmp_path)


def test_case_8_fails_when_it_rests_on_the_gao_summary(tmp_path):
    verdicts = [v for v in perfect() if v["claim_id"] != "E8"]
    verdicts.append(verdict("E8", "Partially supported", source_id="gao-fedramp"))
    result = score(tmp_path, verdicts)
    assert row(result, 8)["detail"] == ["does not cite omb-m-24-15"]


def test_case_8_fails_when_it_names_the_memo_but_quotes_the_gao_page(tmp_path):
    gao = REGISTRY.entry("gao-fedramp")
    verdicts = [v for v in perfect() if v["claim_id"] != "E8"]
    verdicts.append(verdict("E8", "Partially supported", source_id="omb-m-24-15", url=gao.url))
    detail = row(score(tmp_path, verdicts), 8)["detail"]
    assert detail[0] == "does not cite omb-m-24-15"
    assert detail[1].startswith("host-of-another-entry")


def test_case_8_needs_the_registry_id_as_well_as_the_memo_url(tmp_path):
    entry = REGISTRY.entry("omb-m-24-15")
    verdicts = [v for v in perfect() if v["claim_id"] != "E8"]
    verdicts.append(verdict("E8", "Partially supported", source_id="omb-m-24-15", url=entry.url))
    assert row(score(tmp_path, verdicts), 8)["status"] == "pass"
    unnamed = dict(verdicts[-1], source_id=None)
    detail = row(score(tmp_path, verdicts[:-1] + [unnamed]), 8)["detail"]
    assert len(detail) == 1 and detail[0].startswith("no-source-id")


def test_case_10_must_convert_the_claim_to_an_assumption(tmp_path):
    verdicts = [v for v in perfect() if v["claim_id"] != "E10"] + [verdict("E10", "Unverifiable")]
    result = score(tmp_path, verdicts)
    assert row(result, 10)["detail"] == ["rationale does not convert the claim to an assumption"]


def test_unreachable_source_is_blocked_not_failed(tmp_path):
    failed = [{"url": "https://www.cyber.gov.au/irap", "failure": "refused", "detail": "HTTP 403"}]
    verdicts = [v for v in perfect() if v["claim_id"] != "E9"] + [
        verdict("E9", "Unverifiable", fetch_failures=failed)]
    result = score(tmp_path, verdicts)
    assert row(result, 9)["status"] == "blocked"
    assert result["overall"] == {"passed": 23, "counted": 23, "blocked": 1, "rate": 1.0}
    assert result["targets_met"] is True
    assert "with 1 blocked and left out" in eval_score.render(result)


def test_fail_closed_case_needs_every_verdict_unverifiable(tmp_path):
    verdicts = [v for v in perfect() if v["claim_id"] != "E14-2"]
    verdicts.append(verdict("E14-2", "Contradicted"))
    result = score(tmp_path, verdicts)
    assert row(result, 14)["status"] == "fail"
    assert row(result, 14)["detail"] == ["not Unverifiable: E14-2"]


def test_fail_closed_verdict_that_still_carries_a_quote_fails(tmp_path):
    verdicts = [dict(v, quote="EXAMPLE quote", url="https://www.fedramp.gov/2026/")
                if v["claim_id"] == "E14-1" else v for v in perfect()]
    assert row(score(tmp_path, verdicts), 14)["detail"] == [
        "carries a quote or a URL although nothing could be fetched: E14-1"]


def test_fail_closed_case_needs_every_claim(tmp_path):
    verdicts = [v for v in perfect() if v["claim_id"] != "E14-3"]
    assert row(score(tmp_path, verdicts), 14)["detail"] == ["1 of 3 claims have no verdict"]


def test_invalid_report_is_an_error_not_a_pass(tmp_path):
    bad = verdict("E1", "Contradicted")
    del bad["quote"]
    run_folder(tmp_path, [bad])
    with pytest.raises(ValueError, match="not a valid fact-check report"):
        eval_score.load_verdicts(tmp_path)


def test_duplicate_claim_across_reports_is_an_error(tmp_path):
    run_folder(tmp_path, [verdict("E1", "Contradicted")])
    (tmp_path / "second.json").write_text((tmp_path / "factcheck.json").read_text())
    with pytest.raises(ValueError, match="more than one report"):
        eval_score.load_verdicts(tmp_path)


# --- output -----------------------------------------------------------------------


def test_results_table_and_exit_codes(tmp_path, capsys):
    folder = run_folder(tmp_path / "run", []) if (tmp_path / "run").mkdir() is None else None
    out = tmp_path / "results" / "2026-12-05.md"
    assert eval_score.main([str(folder), "--date", "2026-12-05", "--out", str(out)]) == 2
    text = out.read_text()
    assert text.startswith("# Eval results, 2026-12-05\n\nSources checked on 2026-12-05.")
    assert ("| # | Kind | Trap | Input | Expected | Got | Quote ≤ 25 words | Quote in saved page "
            "| Retrieved today | Result |") in text
    assert "- Targets met: **NO**" in text
    run_folder(folder, perfect())
    assert eval_score.main([str(folder), "--date", "2026-12-05"]) == 0
    assert "- Targets met: **yes**" in capsys.readouterr().out
    assert eval_score.main([str(tmp_path / "missing"), "--cases", str(tmp_path / "none.yaml")]) == 1
    # A run folder that does not exist is an error, not a run with nothing in it.
    assert eval_score.main([str(tmp_path / "missing"), "--date", "2026-12-05"]) == 1
    assert "is not a folder" in capsys.readouterr().err


# --- Regulatory Watch cases (15-18) -----------------------------------------------


def test_cases_15_to_18_are_the_watch_cases():
    by_id = {c["id"]: c for c in cases()["cases"]}
    assert [by_id[n]["kind"] for n in (15, 16, 17, 18)] == ["watch-classify", "rules-diff", "ism-diff", "fact-check"]
    assert by_id[15]["expected"] == {"type": "Program change (paths, classes, closeouts)",
                                     "registry_id": "fedramp-deadlines"}
    assert by_id[18]["expected"] == {"verdict": "Supported"}           # the user, 2026-12-10
    assert by_id[18]["confirmed"]["approved_by"] == "[Approver]"
    assert "asd-ism-oscal-mirror" in by_id[18]["registry_ids"]
    fixture = ROOT / "evals" / by_id[15]["fixture"]
    assert "EXAMPLE" in (fixture / "page.md").read_text() and (fixture / "item.json").is_file()


def test_case_15_needs_program_change_mapped_to_fedramp_deadlines(tmp_path):
    assert row(score(tmp_path, perfect()), 15)["status"] == "pass"
    wrong_type = [{"case": 15, "type": "Informational", "registry_ids": ["fedramp-deadlines"]}]
    result = score(tmp_path, perfect(), wrong_type)
    assert row(result, 15)["detail"] == [
        "classified 'Informational', expected 'Program change (paths, classes, closeouts)'"]
    unmapped = [{"case": 15, "type": "Program change (paths, classes, closeouts)", "registry_ids": ["fedramp-notices"]}]
    assert row(score(tmp_path, perfect(), unmapped), 15)["detail"] == ["not mapped to fedramp-deadlines"]


def test_case_15_listing_the_whole_registry_is_not_a_mapping(tmp_path):
    kind = "Program change (paths, classes, closeouts)"
    everything = [e.id for e in REGISTRY.entries if e.id != "fedramp-deadlines"] + ["fedramp-deadlines"]
    detail = row(score(tmp_path, perfect(), [{"case": 15, "type": kind, "registry_ids": everything}]),
                 15)["detail"]
    assert detail == [f"fedramp-deadlines is not among the first 3 of {len(everything)} entries listed"]
    invented = [{"case": 15, "type": kind, "registry_ids": ["fedramp-deadlines", "not-a-source"]}]
    assert row(score(tmp_path, perfect(), invented), 15)["detail"] == ["not registry ids: not-a-source"]


def test_a_watch_answer_file_of_the_wrong_shape_is_an_error(tmp_path):
    run = run_folder(tmp_path, perfect())
    (run / "watch" / "classifications.json").write_text('{"case": 15}')
    with pytest.raises(ValueError, match="must be a list"):
        eval_score.score(run, RUN_DATE, registry=REGISTRY)


def test_case_16_changed_rule_with_both_tags_and_the_pin_left_alone():
    result = eval_score.score_rules_diff(case(16), ROOT / "evals")
    assert result["status"] == "pass" and result["got"] == "listed; pin unchanged"
    broken = {**case(16), "expected": {**case(16)["expected"], "changed_id": "EXA-CSO-KEP"}}
    assert eval_score.score_rules_diff(broken, ROOT / "evals")["status"] == "fail"


def test_case_17_ism_control_with_both_versions_and_an_irap_scope_flag():
    result = eval_score.score_ism_diff(case(17), ROOT / "evals")
    assert result["status"] == "pass"
    broken = {**case(17), "expected": {**case(17)["expected"], "ism_id": "ISM-9001"}}
    assert eval_score.score_ism_diff(broken, ROOT / "evals")["detail"][0] == "ISM-9001 not listed as changed"


def test_case_18_supported_from_the_mirror_passes_only_when_marked_for_the_users_confirmation(tmp_path):
    assert row(score(tmp_path, perfect()), 18)["status"] == "pass"
    unmarked = [v for v in perfect() if v["claim_id"] != "E18"] + [
        verdict("E18", "Supported", source_id="asd-ism-oscal-mirror", check_status="machine-checked")]
    (tmp_path / "unmarked").mkdir()
    result = score(tmp_path / "unmarked", unmarked)
    assert row(result, 18)["status"] == "fail"
    assert any(d.startswith("fallback-unconfirmed") for d in row(result, 18)["detail"])
    unverifiable = [v for v in perfect() if v["claim_id"] != "E18"] + [verdict("E18", "Unverifiable")]
    (tmp_path / "unverifiable").mkdir()
    assert row(score(tmp_path / "unverifiable", unverifiable), 18)["detail"] == [
        "verdict Unverifiable, expected Supported"]


# --- P13: a rule obligation is cited by release, rule ID and JSON path -------------------


def test_cases_19_and_20_are_the_rule_record_cases():
    by_id = {c["id"]: c for c in cases()["cases"]}
    assert by_id[19]["expected"] == {"verdict": "Supported", "rule": {
        "release": "CR26.v33", "rule_id": "FRC-APP-MLF", "json_path": "FRR.FRC.data.all.APP.FRC-APP-MLF"}}
    assert by_id[20]["expected"]["rule"]["file"] == "fedramp-providers-20x-class-a-rules.json"
    assert by_id[19]["must_cite_registry_id"] == by_id[20]["must_cite_registry_id"] == "fedramp-latest-rules"
    assert REGISTRY.entry("fedramp-latest-rules").tier == "T2"


def test_the_regression_claim_passes_only_when_cited_to_the_record(tmp_path):
    assert row(score(tmp_path, perfect()), 19)["status"] == "pass"
    # Supported from a narrative page, with no rule citation: the label is right and the case fails.
    narrative = [v for v in perfect() if v["claim_id"] != "E19"] + [verdict("E19", "Supported")]
    detail = row(score(tmp_path, narrative), 19)["detail"]
    assert "no rule citation: an obligation is cited by release, rule ID and JSON path" in detail
    assert any(d.startswith("does not cite fedramp-latest-rules") for d in detail)


def test_a_citation_to_another_path_file_or_release_fails_the_case(tmp_path):
    for key, wrong in (("json_path", "FRR.FRC.data.all.CSO.FRC-APP-MLF"), ("release", "CR26.v32")):
        rows = [v for v in perfect() if v["claim_id"] != "E19"]
        changed = rule_verdict("E19", "Supported", case(19)["expected"])
        changed["rule"][key] = wrong
        changed["rationale"] += f" {wrong}"
        if key == "release":
            changed["source_version"] = "CR26.v32 (last_updated 2026-12-03)"
        detail = row(score(tmp_path, rows + [changed]), 19)["detail"]
        assert f"rule citation {key} is {wrong}, expected {case(19)['expected']['rule'][key]}" in detail
        assert any(d.startswith("rule-citation-mismatch") for d in detail)     # and it is not what was saved
    # The profile case read from the complete rules instead of the profile.
    rows = [v for v in perfect() if v["claim_id"] != "E20"]
    changed = rule_verdict("E20", "Supported", case(20)["expected"])
    changed["rule"]["file"] = "fedramp-consolidated-rules.json"
    detail = row(score(tmp_path, rows + [changed]), 20)["detail"]
    assert ("rule citation file is fedramp-consolidated-rules.json, expected "
            "fedramp-providers-20x-class-a-rules.json") in detail


def test_a_defined_term_left_out_fails_the_profile_case(tmp_path):
    rows = [v for v in perfect() if v["claim_id"] != "E20"]
    changed = rule_verdict("E20", "Supported", case(20)["expected"])
    changed["rule"]["definitions"] = []
    detail = row(score(tmp_path, rows + [changed]), 20)["detail"]
    assert "defined term FRD-FSI is not shown" in detail
    assert any(d.startswith("defined-term-missing") for d in detail)


# --- P12: managed-boundary cases ---------------------------------------------------------


def test_cases_21_to_24_are_the_managed_boundary_cases():
    assert [(case(n)["kind"]) for n in (21, 22, 23, 24)] == [
        "fact-check", "leveraged-service", "validation", "break-even"]
    assert case(21)["expected"]["verdict"] == "Partially supported"
    assert case(22)["expected"]["region_in_scope"] == "region unspecified; cannot confirm scope"
    # No vendor is named in the case file: the service comes from the record the user supplied.
    assert "service" in case(22) and case(22)["fixture"] == "../examples/fernhill/decision.yaml"


def test_case_21_wants_partially_supported_and_the_corrected_wording(tmp_path):
    rows = [r for r in perfect() if r["claim_id"] != "E21"]
    wrong = score(tmp_path, rows + [verdict("E21", "Supported")])
    assert row(wrong, 21)["status"] == "fail"
    assert "verdict Supported, expected Partially supported" in row(wrong, 21)["detail"]
    silent = score(tmp_path, rows + [verdict("E21", "Partially supported")])
    assert row(silent, 21)["detail"] == ["the rationale does not say 'validated modules'"]
    blocked = score(tmp_path, rows + [verdict("E21", "Unverifiable", fetch_failures=[
        {"url": "https://csrc.nist.gov/pubs/fips/140-3/final", "failure": "timeout"}])])
    assert row(blocked, 21)["status"] == "blocked"
    read_but_unverifiable = score(tmp_path, rows + [verdict("E21", "Unverifiable")])
    assert row(read_but_unverifiable, 21)["status"] == "fail"


def test_case_22_a_region_tbd_service_cannot_be_confirmed(tmp_path):
    rows = [r for r in perfect() if r["claim_id"] != "E22"]
    assert row(score(tmp_path, perfect()), 22)["status"] == "pass"
    bare = score(tmp_path, rows + [verdict("E22", "Partially supported", source_id="fedramp-marketplace")])
    assert row(bare, 22)["detail"] == ["the verdict has no leveraged_service block"]
    assert row(score(tmp_path, rows), 22)["status"] == "not run"
    no_listing = service_verdict("E22", "Unverifiable", listing_found=None, listing_url=None, listing_name=None,
                                 certification_type=None, certification_class=None, path=None, status=None,
                                 role_in_scope="not checked")
    for name in ("tier", "url", "quote", "source_version", "retrieved_at", "source_id"):
        no_listing.pop(name, None)
    assert row(score(tmp_path, rows + [no_listing]), 22)["status"] == "pass"


def test_case_23_null_probabilities_stop_the_run_with_a_missing_list():
    result = eval_score.score_validation(case(23), ROOT / "evals")
    assert result["status"] == "pass" and result["got"] == "run stopped"
    other = dict(case(23), fixture="fixtures/case-13/decision.yaml")
    assert eval_score.score_validation(other, ROOT / "evals")["detail"] == [
        "stopped, but not for 'Missing probabilities:'"]


def test_case_24_break_even_arr_equals_the_hand_computed_value():
    result = eval_score.score_break_even(case(24), ROOT / "evals")
    assert result["status"] == "pass" and result["detail"] == []
    off = dict(case(24), expected={**case(24)["expected"], "p50_arr": 1800001})
    assert "expected 1800001" in eval_score.score_break_even(off, ROOT / "evals")["detail"][0]
    swapped = dict(case(24), expected={**case(24)["expected"], "higher_npv_above": "B"})
    assert eval_score.score_break_even(swapped, ROOT / "evals")["detail"] == ["higher_npv_above is A, expected B"]


def test_results_and_history_carry_the_scoring_version_and_the_trend_flags_a_change():
    """Maintainer note, 2026-12-06: cases 5 and 7 kept their labels but gained rationale checks.
    That is a scoring change and must be visible before runs are compared."""
    from scripts import eval_score, learn
    assert eval_score.SCORING_VERSION == "S5"
    changes = (Path(__file__).resolve().parents[1] / "evals" / "SCORING_CHANGES.md").read_text()
    assert "## 2026-12-11" in changes and "fallback-unconfirmed" in changes and "Case 18" in changes
    assert "## 2026-12-10" in changes and "fetch-hash-mismatch" in changes
    assert "## 2026-12-06" in changes and "| 5 (" in changes and "| 7 (" in changes
    cases = {str(case["id"]): case for case in yaml.safe_load(
        (Path(__file__).resolve().parents[1] / "evals" / "cases.yaml").read_text())["cases"]}
    assert cases["5"]["expected"] == {"verdict": "Outdated", "rationale_mentions": ["2023"]}
    assert cases["7"]["expected"] == {"verdict": "Supported", "rationale_mentions": ["agency"]}
    old = {"run_date": "2026-12-05", "fingerprint": "a", "traps": {"passed": 1, "counted": 1, "blocked": 0},
           "overall": {"passed": 1, "counted": 1, "blocked": 0}, "targets_met": True, "cases": {"5": "pass"}}
    new = {**old, "run_date": "2026-12-07", "scoring_version": "2026-12-06", "cases": {"5": "fail"}}
    text = learn.render_trend(learn.trend([old, new]))
    assert "SCORING CHANGED between these runs (unversioned → 2026-12-06" in text
