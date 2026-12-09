"""Self-checks on skill output: quotes, dates, hosts, figures, report contents."""

import datetime
import json
from pathlib import Path

import pytest

from schemas.registry import load_registry
from scripts import learn, selfcheck
from helpers_fetch import stamp

NOW = datetime.datetime(2026, 12, 5, 20, 0, tzinfo=datetime.timezone.utc)
REGISTRY = load_registry()
ENTRY = next(e for e in REGISTRY.entries if e.id == "fedramp-notices")
PAGE = (
    "FedRAMP Notices\n\nNTC-0002\nThe proposed rules from RFC-0019 Reporting Assessment "
    "Costs will not be finalized or\nimplemented by FedRAMP. Providers continue under the "
    "certifi-\ncation rules of the Li-\nSaaS path.\n"
)


def verdict(**changes) -> dict:
    base = {
        "claim_id": "C1", "verdict": "Contradicted", "tier": "T3",
        "source_id": "fedramp-notices", "url": ENTRY.url,
        "quote": "The proposed rules from RFC-0019 Reporting Assessment Costs will not be "
                 "finalized or implemented by FedRAMP.",
        "source_version": "NTC-0002", "retrieved_at": "2026-12-05T19:00:00Z",
        "rationale": "The notice withdraws the proposal the claim relies on.",
        "check_status": "machine-checked",
    }
    base.update(changes)
    return base


def run(tmp_path: Path, verdicts: list[dict], page: str | None = PAGE, **kwargs) -> list[str]:
    report = {"decision_id": "d1", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
              "verdicts": verdicts}
    path = tmp_path / "factcheck.json"
    if page is not None:
        (tmp_path / "fetched").mkdir(exist_ok=True)
        (tmp_path / "fetched" / "fedramp-notices.txt").write_text(page)
    stamp(Path(kwargs.get("fetched") or tmp_path / "fetched"), verdicts)
    path.write_text(json.dumps(report))
    found = selfcheck.check_factcheck(path, registry=REGISTRY, now=NOW, **kwargs)
    return [item["code"] for item in found]


# ---------------------------------------------------------------- fact-check


def test_a_sound_verdict_is_clean(tmp_path):
    assert run(tmp_path, [verdict()]) == []


def test_quote_is_found_across_a_line_break(tmp_path):
    assert run(tmp_path, [verdict()]) == []  # "finalized or\nimplemented" in PAGE


def test_quote_is_found_with_curly_quotes_and_long_dashes(tmp_path):
    page = "The provider’s plan — as filed — “must” be current."
    quote = "The provider's plan - as filed - \"must\" be current."
    assert run(tmp_path, [verdict(quote=quote)], page=page) == []


def test_a_word_hyphenated_over_a_line_matches_either_way(tmp_path):
    assert run(tmp_path, [verdict(quote="under the certification rules")]) == []
    assert run(tmp_path, [verdict(quote="rules of the Li-SaaS path")]) == []


def test_quote_with_an_ellipsis_is_refused_whatever_its_parts(tmp_path):
    # Code review 0.4 (C1): two true fragments joined by "..." can say what the page does
    # not. A quote is one unbroken passage; this test used to assert the joined form passed.
    assert run(tmp_path, [verdict(quote="The proposed rules ... will not be finalized")]) == [
        "quote-has-ellipsis"]
    assert run(tmp_path, [verdict(quote="will not be finalized ... The proposed rules")]) == [
        "quote-has-ellipsis"]


def test_a_quote_that_is_not_on_any_saved_page_is_caught(tmp_path):
    codes = run(tmp_path, [verdict(quote="The proposed rules will be finalized by FedRAMP.")])
    assert codes == ["quote-not-in-saved-page"]


def test_a_paraphrase_that_differs_by_one_word_is_caught(tmp_path):
    quote = verdict()["quote"].replace("will not be", "won't be")
    assert run(tmp_path, [verdict(quote=quote)]) == ["quote-not-in-saved-page"]


def test_no_saved_pages_at_all_is_one_problem_not_one_per_claim(tmp_path):
    codes = run(tmp_path, [verdict(), verdict(claim_id="C2")], page=None)
    assert codes == ["no-saved-pages"]


def test_saved_pages_in_a_run_subfolder_are_read(tmp_path):
    (tmp_path / "fetched" / "g1").mkdir(parents=True)
    (tmp_path / "fetched" / "g1" / "fedramp-notices.txt").write_text(PAGE)
    assert run(tmp_path, [verdict()], page=None) == []


def test_a_page_fetched_on_another_day_is_caught(tmp_path):
    codes = run(tmp_path, [verdict(retrieved_at="2026-11-20T10:00:00Z")])
    assert codes == ["retrieved-not-this-run"]


def test_one_day_of_clock_difference_is_allowed_and_two_is_not(tmp_path):
    late = datetime.datetime(2026, 12, 6, 3, 0, tzinfo=datetime.timezone.utc)
    report = {"decision_id": "d1", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
              "verdicts": [verdict(retrieved_at="2026-12-06T02:20:09Z")]}
    path = tmp_path / "factcheck.json"
    (tmp_path / "fetched").mkdir()
    (tmp_path / "fetched" / "fedramp-notices.txt").write_text(PAGE)
    stamp(tmp_path / "fetched", report["verdicts"])
    path.write_text(json.dumps(report))
    assert selfcheck.check_factcheck(path, registry=REGISTRY, now=late) == []
    report["verdicts"][0]["retrieved_at"] = "2026-12-07T02:20:09Z"
    path.write_text(json.dumps(report))
    codes = [p["code"] for p in selfcheck.check_factcheck(
        path, registry=REGISTRY, now=late + datetime.timedelta(days=2))]
    assert codes == ["retrieved-not-this-run"]


def test_a_timestamp_in_the_future_is_caught(tmp_path):
    codes = run(tmp_path, [verdict(retrieved_at="2026-12-06T01:00:00Z")])
    assert codes == ["retrieved-in-future"]


def test_a_timestamp_without_a_timezone_is_a_schema_error(tmp_path):
    # Without a timezone "this run" cannot be decided, so the report itself is invalid.
    assert run(tmp_path, [verdict(retrieved_at="2026-12-05T19:00:00")]) == ["schema"]


def test_a_host_outside_the_registry_is_caught(tmp_path):
    codes = run(tmp_path, [verdict(url="https://vendor-blog.example.com/fedramp-costs")])
    assert codes == ["host-not-in-registry"]


def test_a_lookalike_host_is_not_accepted(tmp_path):
    assert run(tmp_path, [verdict(url="https://fedramp.gov.example.com/notices/0002")]) == [
        "host-not-in-registry"]
    # Code review 0.4: a URL with a user name before the host is refused outright by the
    # Verdict schema (it used to reach the host check and be caught there).
    assert run(tmp_path, [verdict(url="https://www.fedramp.gov@evil.example/notices")]) == ["schema"]


def test_a_page_from_a_different_registry_entry_is_named(tmp_path):
    other = next(e for e in REGISTRY.entries
                 if selfcheck.host(e.url) not in selfcheck.registry_hosts(REGISTRY)[ENTRY.id])
    assert run(tmp_path, [verdict(url=other.url)]) == ["host-of-another-entry"]


def test_www_and_case_do_not_matter_for_the_host(tmp_path):
    bare = "https://" + selfcheck.host(ENTRY.url).upper() + "/notices/0002"
    assert run(tmp_path, [verdict(url=bare)]) == []


def test_missing_and_unknown_source_ids_are_caught(tmp_path):
    assert run(tmp_path, [verdict(source_id=None)]) == ["no-source-id"]
    assert run(tmp_path, [verdict(source_id="not-a-source")]) == ["unknown-source-id"]


def test_a_derived_source_citation_is_caught(tmp_path):
    derived = next(e for e in REGISTRY.entries if e.tier == "T2-derived")
    codes = run(tmp_path, [verdict(source_id=derived.id, url=derived.url, tier="T2")])
    assert "never-cited" in codes


def test_a_mirror_citation_must_wait_on_the_user(tmp_path):
    mirror = REGISTRY.entry("asd-ism-oscal-mirror")
    codes = run(tmp_path, [verdict(source_id=mirror.id, url=mirror.url, tier=mirror.tier)])
    assert "fallback-unconfirmed" in codes
    codes = run(tmp_path, [verdict(source_id=mirror.id, url=mirror.url, tier=mirror.tier,
                                   check_status="needs user confirmation")])
    assert "fallback-unconfirmed" not in codes and "never-cited" not in codes


def test_a_schema_violation_is_reported_as_such(tmp_path):
    assert run(tmp_path, [verdict(quote=" ".join(["word"] * 26))]) == ["schema"]


def test_duplicate_verdicts_for_one_claim_are_a_schema_error(tmp_path):
    assert run(tmp_path, [verdict(), verdict()]) == ["schema"]


def test_blank_evidence_fields_are_a_schema_error(tmp_path):
    for change in ({"quote": " "}, {"quote": "..."}, {"source_version": "-"},
                   {"url": "https://"}, {"url": "https:///path"}):
        assert run(tmp_path, [verdict(**change)]) == ["schema"], change


def test_words_joined_without_spaces_still_count_towards_the_limit(tmp_path):
    from schemas.verdict import word_count

    assert word_count("one two three") == 3
    assert word_count("one/two\u2014three\u200bfour") == 4          # slash, em dash, zero-width
    joined = "/".join(["word"] * 26)
    assert run(tmp_path, [verdict(quote=joined)]) == ["schema"]
    assert run(tmp_path, [verdict(quote="x" * 401)]) == ["schema"]  # one 401-character "word"


def test_the_tier_comes_from_the_registry_not_from_the_verdict(tmp_path):
    assert ENTRY.tier == "T3"
    assert run(tmp_path, [verdict(tier="T1")]) == ["tier-mismatch"]


def test_a_page_another_entry_supersedes_cannot_support_a_claim(tmp_path):
    newer = next(e for e in REGISTRY.entries if e.supersedes)
    old_url = newer.supersedes[0]
    owner = next((e for e in REGISTRY.entries
                  if selfcheck.host(old_url) in selfcheck.registry_hosts(REGISTRY)[e.id]), None)
    if owner is None:
        pytest.skip("no registry entry shares a host with a superseded page")
    quote = "The proposed rules from RFC-0019 Reporting Assessment Costs will not be finalized"
    base = dict(source_id=owner.id, tier=owner.tier, url=old_url, quote=quote)
    assert "superseded-page" in run(tmp_path, [verdict(verdict="Supported", **base)])
    assert "superseded-page" in run(tmp_path, [verdict(verdict="Partially supported",
                                                       check_status="needs user confirmation",
                                                       **base)])
    # The same page is exactly what an Outdated verdict rests on.
    assert "superseded-page" not in run(tmp_path, [verdict(verdict="Outdated", **base)])


def test_a_mirror_page_is_caught_by_its_url_whatever_source_id_says(tmp_path):
    mirror = REGISTRY.entry("asd-ism-oscal-mirror")
    official = REGISTRY.entry("asd-ism-oscal")
    codes = run(tmp_path, [verdict(source_id=official.id, tier=official.tier,
                                   url=mirror.url + "/blob/main/README.md")])
    # Naming cyber.gov.au's entry for a mirror page is caught: the page is the mirror's.
    assert "host-of-another-entry" in codes


def test_a_quote_found_only_in_a_summarising_reply_needs_a_second_reply(tmp_path):
    summary = ("I can't reproduce the full page, but here is the relevant part.\n\n"
               "The proposed rules from RFC-0019 Reporting Assessment Costs will not be "
               "finalized or implemented by FedRAMP.")
    assert run(tmp_path, [verdict()], page=summary) == ["quote-seen-once-in-summary"]
    # A second, separate reply with the same words confirms it.
    (tmp_path / "fetched" / "second").mkdir()
    (tmp_path / "fetched" / "second" / "fedramp-notices.txt").write_text(summary)
    assert run(tmp_path, [verdict()], page=summary) == [
        "quote-seen-once-in-summary"]                    # the same reply saved twice is one reply
    (tmp_path / "fetched" / "second" / "fedramp-notices.txt").write_text(
        "The passage you asked for, as it appears on the page. I can't share the whole page.\n"
        "The proposed rules from RFC-0019 Reporting Assessment Costs will not be finalized or "
        "implemented by FedRAMP.")
    assert run(tmp_path, [verdict()], page=summary) == []


@pytest.mark.parametrize("opening", [
    "I can't return the full notice verbatim, but here is a concise summary.",
    "I cannot give you the complete text of this page.",
    "I'm unable to reproduce the notice in full; a summary of its contents follows.",
    "I am not able to quote the entire document.",
    "Here is a brief summary of what the page covers.",
])
def test_the_ways_a_fetch_reply_says_it_is_not_the_page_are_recognised(tmp_path, opening):
    reply = (opening + "\n\nThe proposed rules from RFC-0019 Reporting Assessment Costs will "
             "not be finalized or implemented by FedRAMP.")
    assert run(tmp_path, [verdict()], page=reply) == ["quote-seen-once-in-summary"]


def test_page_text_that_merely_mentions_a_summary_is_not_taken_for_a_reply(tmp_path):
    page = ("Executive summary. This notice gives a summary table of deadlines.\n"
            "The proposed rules from RFC-0019 Reporting Assessment Costs will not be finalized "
            "or implemented by FedRAMP.")
    assert run(tmp_path, [verdict()], page=page) == []


def test_a_quote_on_a_page_saved_in_full_needs_no_second_reply(tmp_path):
    (tmp_path / "fetched").mkdir()
    (tmp_path / "fetched" / "other.txt").write_text("Here is a summary of the page: nothing.")
    assert run(tmp_path, [verdict()]) == []


def test_a_recheck_needs_the_verifiers_saved_reply(tmp_path):
    checked = verdict(rechecked=True, recheck_agrees=True)
    assert run(tmp_path, [checked]) == ["recheck-reply-missing"]
    (tmp_path / "recheck").mkdir()
    (tmp_path / "recheck" / "C10.json").write_text('{"claim_id": "C10", "verdict": "Contradicted"}')
    assert run(tmp_path, [checked]) == ["recheck-reply-missing"]      # C10 is not C1
    (tmp_path / "recheck" / "C1.json").write_text('{"claim_id": "C1", "verdict": "Contradicted"}')
    assert run(tmp_path, [checked]) == []


def test_a_verdict_without_a_check_status_is_caught(tmp_path):
    assert run(tmp_path, [verdict(check_status=None)]) == ["status-missing"]


def test_unverifiable_marked_machine_checked_is_caught(tmp_path):
    weak = {"claim_id": "C1", "verdict": "Unverifiable", "rationale": "The fetch timed out.",
            "check_status": "machine-checked"}
    assert run(tmp_path, [weak]) == ["status-mismatch"]
    weak["check_status"] = "needs user confirmation"
    assert run(tmp_path, [weak]) == []


def test_changed_source_marked_machine_checked_is_caught(tmp_path):
    assert run(tmp_path, [verdict(source_changed=True)]) == ["status-mismatch"]


def record(tmp_path: Path, claims: list[dict]) -> Path:
    path = tmp_path / "decision.yaml"
    path.write_text(json.dumps({"claims": claims}))  # JSON is YAML
    return path


def test_a_numeric_claim_without_a_recheck_is_caught(tmp_path):
    decision = record(tmp_path, [{"id": "C1", "type": "numeric", "text": "x"}])
    assert run(tmp_path, [verdict()], decision_path=decision) == ["recheck-missing"]
    checked = verdict(rechecked=True, recheck_agrees=True)
    (tmp_path / "recheck").mkdir()
    # Code review 0.4 (C3): the saved reply is read, so it carries the verifier's verdict.
    (tmp_path / "recheck" / "C1.json").write_text('{"claim_id": "C1"}')
    assert run(tmp_path, [checked], decision_path=decision) == ["recheck-disagrees"]
    (tmp_path / "recheck" / "C1.json").write_text('{"claim_id": "C1", "verdict": "Contradicted"}')
    assert run(tmp_path, [checked], decision_path=decision) == []


def test_high_stakes_flag_forces_the_recheck_and_fast_waives_it(tmp_path):
    decision = record(tmp_path, [{"id": "C1", "type": "regulatory", "text": "x",
                                  "high_stakes": True}])
    assert run(tmp_path, [verdict()], decision_path=decision) == ["recheck-missing"]
    assert run(tmp_path, [verdict()], decision_path=decision, fast=True) == []


def test_an_ordinary_claim_needs_no_recheck(tmp_path):
    decision = record(tmp_path, [{"id": "C1", "type": "process", "text": "x"}])
    assert run(tmp_path, [verdict()], decision_path=decision) == []


def test_claims_and_verdicts_must_line_up(tmp_path):
    decision = record(tmp_path, [{"id": "C1", "type": "process", "text": "x"},
                                 {"id": "C2", "type": "process", "text": "y"}])
    codes = run(tmp_path, [verdict(), verdict(claim_id="C9")], decision_path=decision)
    assert sorted(codes) == ["claim-without-verdict", "verdict-without-claim"]


def test_a_probability_that_names_a_source_is_checked_like_a_claim(tmp_path):
    import yaml
    decision = record(tmp_path, [{"id": "C1", "type": "process", "text": "x"}])
    data = yaml.safe_load(decision.read_text())
    data["uncertainties"] = [{"id": "U1", "basis": "source:src-a"},
                             {"id": "U2", "basis": "assumption"}]
    decision.write_text(yaml.safe_dump(data))
    # No verdict for the sourced probability: said, not passed over.
    assert run(tmp_path, [verdict()], decision_path=decision) == [
        "sourced-probability-without-verdict"]
    # A verdict under the uncertainty's id is expected, not a stray one.
    assert run(tmp_path, [verdict(), verdict(claim_id="U1")], decision_path=decision) == []
    # A verdict under the id of a probability that is the user's assumption is still stray.
    assert run(tmp_path, [verdict(), verdict(claim_id="U1"), verdict(claim_id="U2")],
               decision_path=decision) == ["verdict-without-claim"]


# ---------------------------------------------------------------- figures


def figures(text: str) -> list[str]:
    return [n["text"] for n in selfcheck.numbers_in(selfcheck.strip_unchecked(text))
            if selfcheck.worth_checking(n)]


def test_figures_are_read_in_the_forms_a_report_uses():
    text = "Cost is $1,234,567 at P50 and $1.8M at P80; margin 42.5%; payback month 27."
    assert figures(text) == ["$1,234,567", "$1.8M", "42.5%", "27"]


def test_identifiers_dates_code_links_and_quotes_are_not_figures():
    text = ('NTC-0021 and CR26.v33 on 2026-12-05 cite `sha256:f3f4` at '
            'https://example.gov/a/123456 and say "at least 1,192 controls". '
            "SP 800-53, M-24-15, FIPS 140-3, IL5, T5, P80, 06:47.\n"
            "1. First item\n## 3. Heading\nIn 2027 there were 4 options.")
    assert figures(text) == []


def test_a_bullet_dash_is_not_a_minus_sign():
    assert figures("- 41 of the changes") == ["41"]
    assert selfcheck.numbers_in("-41")[0]["text"] == "-41"


def test_matching_respects_the_precision_shown():
    allowed = [1_849_312.44, 0.4251, -250_000.0]
    def ok(text):
        return selfcheck.matches(selfcheck.numbers_in(text)[0], allowed)
    assert ok("$1.8M") and ok("$1,849,312") and ok("1.85M") and ok("$1,849K")
    assert not ok("$1.9M") and not ok("$1,849,400")
    assert ok("42.5%") and ok("43%") and not ok("44%")
    assert ok("$250,000")  # a cost shown without its sign


def test_numbers_check_finds_the_invented_figure(tmp_path):
    (tmp_path / "engine.json").write_text(json.dumps(
        {"npv_p50": 1849312.44, "payback_month": 27, "note": "peak of 6.5 FTE in month 14"}))
    report = tmp_path / "report.md"
    report.write_text("NPV is $1.8M, payback in month 27, peak 6.5 FTE in month 14.\n"
                      "Savings of $420,000 follow.\n")
    found = selfcheck.check_numbers(report, [tmp_path / "engine.json"])
    assert [p["where"] for p in found] == ["$420,000"]
    assert found[0]["code"] == "number-not-from-source"


def test_numbers_check_reads_yaml_inputs_and_text_files_in_a_folder(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "cost.yaml").write_text("lines:\n  - likely: 185000\n")
    (tmp_path / "in" / "page.txt").write_text("Mean annual wage $132,270")
    report = tmp_path / "report.md"
    report.write_text("The line is $185,000 against a wage of $132,270.\n")
    assert selfcheck.check_numbers(report, [tmp_path / "in"]) == []


def test_numbers_check_can_be_limited_to_one_section(tmp_path):
    (tmp_path / "diff.json").write_text(json.dumps({"added": 44}))
    report = tmp_path / "digest.md"
    report.write_text("## Top 3\nA figure of 999 here.\n## Releases\nAdded 44.\n## After\n888\n")
    assert selfcheck.check_numbers(report, [tmp_path / "diff.json"], "Releases") == []
    assert len(selfcheck.check_numbers(report, [tmp_path / "diff.json"])) == 2


# ---------------------------------------------------------------- reports


def test_first_line_rule(tmp_path):
    good, bad = tmp_path / "good.md", tmp_path / "bad.md"
    good.write_text("Sources checked on 2026-12-05.\n\n# Report\n")
    bad.write_text("# Report\n\nSources checked on 2026-12-05.\n")
    assert selfcheck.check_first_line(good) == []
    assert [p["code"] for p in selfcheck.check_first_line(bad)] == ["first-line"]


def test_cost_report_must_mention_every_red_flag_and_give_p80(tmp_path):
    (tmp_path / "engine.json").write_text(json.dumps({"p50": 500000.0}))
    (tmp_path / "flags.json").write_text(json.dumps(
        [{"flag": "revenue_before_authorization", "evidence": "e", "fix": "f"},
         {"flag": "missing_recurring_costs", "evidence": "e", "fix": "f"}]))
    report = tmp_path / "cost-roi.md"
    report.write_text("Sources checked on 2026-12-05.\n\n## Executive summary\n\nCost at P50 is $500,000.\n"
                      "Red flags: revenue before authorization.\n")
    codes = [p["code"] for p in selfcheck.check_cost(
        report, [tmp_path / "engine.json"], tmp_path / "flags.json")]
    assert sorted(codes) == ["p50-without-p80", "red-flag-missing"]


def test_cost_report_for_two_models_is_read_against_both_red_flag_outputs(tmp_path, capsys):
    (tmp_path / "engine-one.json").write_text(json.dumps({"p50": 500000.0, "p80": 600000.0}))
    (tmp_path / "red_flags-one.json").write_text(json.dumps(
        [{"flag": "revenue_before_authorization", "evidence": "e", "fix": "f"}]))
    (tmp_path / "red_flags-two.json").write_text(json.dumps(
        [{"flag": "missing_recurring_costs", "evidence": "e", "fix": "f"},
         {"flag": "missing_recurring_costs", "evidence": "e2", "fix": "f"}]))
    report = tmp_path / "cost-roi.md"
    report.write_text("Sources checked on 2026-12-05.\n\n## Executive summary\n\nCost at P50 is $500,000 and at P80 "
                      "$600,000.\nRed flags: revenue before authorization.\n")
    # The second model's flag is missing from the report, and is listed once.
    assert selfcheck.main(["--no-log", "cost", str(report)]) == 2
    out = capsys.readouterr().out
    assert "1 problem(s)" in out and "missing_recurring_costs" in out
    assert "revenue_before" not in out


def decision_result(**changes) -> dict:
    base = {
        "recommended": {"p50": "A", "p80": "A", "stable": True},
        "ev_table": [
            {"option": "A", "name": "Build", "ev_p50": 900000.0, "ev_p80": 700000.0,
             "best_at_p50": True, "best_at_p80": True},
            {"option": "B", "name": "Buy", "ev_p50": 400000.0, "ev_p80": 300000.0,
             "best_at_p50": False, "best_at_p80": False},
        ],
    }
    base.update(changes)
    return base


def decision_files(tmp_path: Path, result: dict, text: str) -> tuple[Path, Path]:
    report, data = tmp_path / "decision.md", tmp_path / "decision.json"
    report.write_text("Sources checked on 2026-12-05.\n\n" + text)
    data.write_text(json.dumps(result))
    return report, data


def test_decision_report_clean(tmp_path):
    report, data = decision_files(
        tmp_path, decision_result(),
        "Recommendation: A (Build), expected value $900,000 at P50 and $700,000 at P80.\n")
    assert selfcheck.check_decision(report, data) == []


def test_decision_report_must_name_the_recommended_option(tmp_path):
    report, data = decision_files(tmp_path, decision_result(), "We suggest going ahead.\n")
    assert [p["code"] for p in selfcheck.check_decision(report, data)] == [
        "recommendation-missing", "recommendation-missing"]


def test_decision_report_must_say_when_p50_and_p80_disagree(tmp_path):
    result = decision_result(recommended={"p50": "A", "p80": "B", "stable": False})
    result["ev_table"][0]["best_at_p80"] = False
    result["ev_table"][0]["ev_p80"] = 200000.0
    result["ev_table"][1]["best_at_p80"] = True
    report, data = decision_files(tmp_path, result, "Recommendation: A at P50, B at P80.\n")
    assert [p["code"] for p in selfcheck.check_decision(report, data)] == [
        "p50-p80-disagreement-not-stated"]
    report.write_text(report.read_text() + "The answer depends on cost risk.\n")
    assert selfcheck.check_decision(report, data) == []


def test_a_best_flag_on_the_wrong_option_is_caught(tmp_path):
    result = decision_result()
    result["ev_table"][0]["best_at_p50"] = False
    result["ev_table"][1]["best_at_p50"] = True
    report, data = decision_files(tmp_path, result, "Recommendation: A.\n")
    assert "best-option-inconsistent" in [
        p["code"] for p in selfcheck.check_decision(report, data)]


def test_a_tie_must_be_called_a_tie(tmp_path):
    result = decision_result()
    result["ev_table"][1]["ev_p50"] = 900000.0
    result["ev_table"][1]["best_at_p50"] = True
    report, data = decision_files(tmp_path, result, "Recommendation: A.\n")
    assert "tie-not-stated" in [p["code"] for p in selfcheck.check_decision(report, data)]


def test_a_failed_claim_must_be_carried_into_the_decision_report(tmp_path):
    report, data = decision_files(tmp_path, decision_result(), "Recommendation: A (Build).\n")
    factcheck = tmp_path / "factcheck.json"
    factcheck.write_text(json.dumps({
        "decision_id": "d1", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
        "verdicts": [verdict(), {"claim_id": "C2", "verdict": "Unverifiable",
                                 "rationale": "The fetch timed out."}]}))
    codes = [(p["code"], p["where"]) for p in selfcheck.check_decision(report, data, factcheck)]
    assert codes == [("failed-claim-not-carried", "claim C1"),
                     ("failed-claim-not-carried", "claim C2")]
    report.write_text(report.read_text() + "What this rests on: C1 is Contradicted; C2 is "
                                           "Unverifiable.\n")
    assert selfcheck.check_decision(report, data, factcheck) == []


DIGEST = """Sources checked on 2026-12-05.

## Top 3 items that matter

## Items

| Date | Source | Item | Type | Impact | Link |
| --- | --- | --- | --- | --- | --- |
| 2026-12-03 | fedramp-notices | NTC-0021 | Rule or control change | x | https://www.fedramp.gov/notices/0021 |
| 2026-12-01 | fedramp-notices | NTC-0020 | Program change (paths, classes, closeouts) | x | https://www.fedramp.gov/notices/0020 |

## Releases

Added 3, removed 5.

## Open decisions for the user

## Proposed changes
"""


def test_digest_clean(tmp_path):
    digest = tmp_path / "digest.md"
    digest.write_text(DIGEST)
    (tmp_path / "diff.json").write_text(json.dumps({"added": 3, "removed": 5}))
    assert selfcheck.check_digest(digest, against=[tmp_path / "diff.json"],
                                  registry=REGISTRY) == []


def test_digest_catches_a_bad_type_an_off_list_link_and_a_missing_section(tmp_path):
    text = DIGEST.replace("Rule or control change", "Important change")
    text = text.replace("https://www.fedramp.gov/notices/0020", "https://news.example.com/x")
    text = text.replace("## Open decisions for the user\n", "")
    digest = tmp_path / "digest.md"
    digest.write_text(text)
    codes = sorted(p["code"] for p in selfcheck.check_digest(digest, registry=REGISTRY))
    assert codes == ["link-off-list", "section-missing", "unknown-type"]


def test_digest_patch_that_is_missing_or_overquotes_is_caught(tmp_path):
    digest = tmp_path / "digest.md"
    digest.write_text(DIGEST)
    missing = selfcheck.check_digest(digest, patch_path=tmp_path / "none.patch",
                                     registry=REGISTRY)
    assert [p["code"] for p in missing] == ["patch-missing"]
    patch = tmp_path / "d.patch"
    patch.write_text('# No change needed.\n#     "' + " ".join(["word"] * 26) + '"\n')
    found = selfcheck.check_digest(digest, patch_path=patch, registry=REGISTRY)
    assert [p["code"] for p in found] == ["patch-quote-too-long"]


def test_digest_patch_that_no_longer_applies_is_caught(tmp_path):
    digest = tmp_path / "digest.md"
    digest.write_text(DIGEST)
    patch = tmp_path / "d.patch"
    patch.write_text("--- a/references/source-registry.yaml\n"
                     "+++ b/references/source-registry.yaml\n"
                     "@@ -1,3 +1,4 @@\n this line is not in the file\n and nor is this\n"
                     "+new\n nor this\n")
    found = selfcheck.check_digest(digest, patch_path=patch, registry=REGISTRY)
    assert [p["code"] for p in found] == ["patch-not-clean"]


# ---------------------------------------------------------------- command line and log


def test_cli_logs_one_event_per_problem_code_and_exits_2(tmp_path, capsys):
    report = {"decision_id": "d1", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
              "verdicts": [verdict(quote="Not on the page at all."),
                           verdict(claim_id="C2", quote="Nor is this one.")]}
    path = tmp_path / "factcheck.json"
    path.write_text(json.dumps(report))
    (tmp_path / "fetched").mkdir()
    (tmp_path / "fetched" / "fedramp-notices.txt").write_text(PAGE)
    events = tmp_path / "events.jsonl"
    code = selfcheck.main(["--events", str(events), "factcheck", str(path)])
    assert code == 2
    assert "Never loosen a result" in capsys.readouterr().out
    logged = learn.read_events(events)
    assert [(e["check"], e["result"], e["count"]) for e in logged] == [
        ("quote-not-in-saved-page", "fail", 2)]
    assert logged[0]["skill"] == "fact-check"


def test_cli_logs_a_pass_and_exits_0(tmp_path):
    report = {"decision_id": "d1", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
              "verdicts": [{"claim_id": "C1", "verdict": "Unverifiable",
                            "rationale": "The fetch timed out.",
                            "check_status": "needs user confirmation"}]}
    path = tmp_path / "factcheck.json"
    path.write_text(json.dumps(report))
    events = tmp_path / "events.jsonl"
    assert selfcheck.main(["--events", str(events), "factcheck", str(path)]) == 0
    assert [(e["check"], e["result"]) for e in learn.read_events(events)] == [
        ("selfcheck:factcheck", "pass")]


def test_cli_no_log_writes_nothing_and_missing_file_exits_1(tmp_path):
    events = tmp_path / "events.jsonl"
    assert selfcheck.main(["--events", str(events), "--no-log", "factcheck",
                           str(tmp_path / "absent.json")]) == 1
    assert not events.exists()


# --- defects found by mutation testing ------------------------------------------------


def test_figures_written_with_a_country_prefix_a_hyphen_or_as_a_range_are_scanned(tmp_path):
    report = tmp_path / "r.md"
    report.write_text("Sources checked on 2026-12-05.\n\nSavings are A$420,000 over a 60-month term, "
                      "20-30% below budget, or $250,000-a-year, against $1,000-$2,000 a seat.\n")
    source = tmp_path / "s.json"
    source.write_text('{"npv": 1}')
    listed = sorted(p["where"] for p in selfcheck.check_numbers(report, [source]))
    assert len(listed) == 7, listed            # 420,000; 60; 20; 30%; 250,000; 1,000; 2,000
    source.write_text('{"a": 420000, "b": 60, "c": 20, "d": 0.30, "e": 250000, "f": 1000, "g": 2000}')
    assert selfcheck.check_numbers(report, [source]) == []


def test_a_recommendation_that_is_not_the_best_option_in_the_table_is_caught(tmp_path):
    result = {"ev_table": [
        {"option": "A", "name": "Build", "ev_p50": 900000, "ev_p80": 700000,
         "best_at_p50": True, "best_at_p80": True},
        {"option": "B", "name": "Buy", "ev_p50": 400000, "ev_p80": 300000,
         "best_at_p50": False, "best_at_p80": False}],
        "recommended": {"p50": "B", "p80": "B", "stable": True}}
    path = tmp_path / "decision.json"
    path.write_text(json.dumps(result))
    report = tmp_path / "decision.md"
    report.write_text("Sources checked on 2026-12-05.\n\nRecommendation: B (Buy), $400,000 at P50 "
                      "and $300,000 at P80. A (Build) is $900,000 and $700,000.\n")
    codes = [p["code"] for p in selfcheck.check_decision(report, path)]
    assert codes.count("recommendation-not-best") == 2
    # No option marked best although one is highest: also inconsistent.
    for row in result["ev_table"]:
        row["best_at_p50"] = row["best_at_p80"] = False
    result["recommended"] = {"p50": "A", "p80": "A", "stable": True}
    path.write_text(json.dumps(result))
    codes = [p["code"] for p in selfcheck.check_decision(report, path)]
    assert codes.count("best-option-inconsistent") == 2 and "recommendation-not-best" not in codes


# ---------------------------------------------------------------- which fetch a verdict rests on


def test_a_verdict_records_the_hash_of_the_saved_text_it_rests_on(tmp_path):
    (tmp_path / "fetched").mkdir()
    saved = tmp_path / "fetched" / "fedramp-notices.txt"
    saved.write_text(PAGE)
    # No hash: the check names the file and the hash to record.
    path = tmp_path / "factcheck.json"
    path.write_text(json.dumps({"decision_id": "d1", "as_of": "2026-12-05",
                                "sources_checked_on": "2026-12-05", "verdicts": [verdict()]}))
    found = selfcheck.check_factcheck(path, registry=REGISTRY, now=NOW)
    assert [p["code"] for p in found] == ["fetch-hash-missing"]
    assert f"fedramp-notices.txt {selfcheck.file_hash(saved)}" in found[0]["message"]
    # With the hash of the saved file: clean.
    good = verdict(fetch_file="fedramp-notices.txt", fetch_sha256=selfcheck.file_hash(saved))
    assert run(tmp_path, [good]) == []
    # A hash of nothing saved in this run.
    stray = verdict(fetch_file="fedramp-notices.txt", fetch_sha256="sha256:" + "0" * 64)
    assert run(tmp_path, [stray]) == ["fetch-hash-mismatch"]
    # The hash of a saved file that does not hold the quote.
    other = tmp_path / "fetched" / "other.txt"
    other.write_text("Another page.")
    wrong = verdict(fetch_file="other.txt", fetch_sha256=selfcheck.file_hash(other))
    assert run(tmp_path, [wrong]) == ["fetch-hash-mismatch"]
    # Saved text edited after it was hashed no longer matches.
    saved.write_text(PAGE + "\nA line added later.\n")
    assert run(tmp_path, [good], page=None) == ["fetch-hash-mismatch"]


def test_a_malformed_fetch_hash_is_refused_by_the_format(tmp_path):
    assert run(tmp_path, [verdict(fetch_sha256="abc123")]) == ["schema"]
    assert run(tmp_path, [verdict(fetch_sha256="sha256:" + "A" * 64)]) == ["schema"]


def test_two_saved_replies_that_do_not_agree_must_be_flagged(tmp_path):
    (tmp_path / "fetched" / "second").mkdir(parents=True)
    second = tmp_path / "fetched" / "second" / "fedramp-notices.txt"
    second.write_text("NTC-0002: FedRAMP has paused work on RFC-0019.")        # other words
    assert run(tmp_path, [verdict()]) == ["fetches-differ-not-flagged"]
    flagged = verdict(fetches_differ=True, check_status="needs user confirmation",
                      rationale="The notice withdraws the proposal. Fetches differ: the second "
                                "reply gave other words for the same notice.")
    assert run(tmp_path, [flagged]) == []
    # The flag sends the verdict to the user and says why; the format insists on both.
    assert run(tmp_path, [verdict(fetches_differ=True)]) == ["schema"]
    assert run(tmp_path, [verdict(fetches_differ=True, check_status="needs user confirmation")]) == ["schema"]
    # Two replies with the same words: nothing to flag.
    second.write_text("The proposed rules from RFC-0019 Reporting Assessment Costs will not be "
                      "finalized or implemented by FedRAMP.")
    assert run(tmp_path, [verdict()]) == []


def test_two_claims_on_one_page_read_the_same_saved_text(tmp_path):
    (tmp_path / "fetched" / "zz-again").mkdir(parents=True)
    again = tmp_path / "fetched" / "zz-again" / "fedramp-notices.txt"
    again.write_text(PAGE + "\nFetched a second time.\n")
    first = verdict()
    second = verdict(claim_id="C2", fetch_file="zz-again/fedramp-notices.txt",
                     fetch_sha256=selfcheck.file_hash(again))
    codes = run(tmp_path, [first, second])
    assert codes == ["same-page-different-fetch"]
    # Reusing the saved text for both claims is what the run should do.
    assert run(tmp_path, [verdict(), verdict(claim_id="C2")]) == []


DATED_PAGE = PAGE + "\nProviders may use the closeout route until June 11, 2027.\n"


def test_a_claim_about_a_date_keeps_the_date_the_saved_page_gives(tmp_path):
    decision = record(tmp_path, [{"id": "C1", "type": "regulatory",
                                  "text": "The closeout route stays open through 2028."}])
    found = run(tmp_path, [verdict()], page=DATED_PAGE, decision_path=decision, fast=True)
    assert found == ["source-date-dropped"]
    for wording in ("The page gives June 11, 2027 (fetched/fedramp-notices.txt).",
                    "The page gives 11 June 2027.", "The cut-off on the page is 2027-06-11."):
        kept = verdict(rationale="The notice withdraws the proposal. " + wording)
        assert run(tmp_path, [kept], page=DATED_PAGE, decision_path=decision, fast=True) == []
    # A claim that is not about a date, or a page that gives none, raises nothing.
    plain = record(tmp_path, [{"id": "C1", "type": "regulatory", "text": "The proposal was withdrawn."}])
    assert run(tmp_path, [verdict()], page=DATED_PAGE, decision_path=plain, fast=True) == []
    assert run(tmp_path, [verdict()], decision_path=decision, fast=True) == []


def test_dates_are_read_in_the_forms_pages_write_them():
    day = datetime.date(2027, 6, 11)
    for text in ("June 11, 2027", "Jun. 11 2027", "11 June 2027", "11th June, 2027", "2027-06-11"):
        assert selfcheck.dates_in(text) == {day}, text
    assert selfcheck.dates_in("February 30, 2027 and June 2027 and FY2027") == set()


def test_pages_lists_each_saved_file_with_its_hash(tmp_path, capsys):
    (tmp_path / "second").mkdir()
    (tmp_path / "a.txt").write_text(PAGE)
    (tmp_path / "second" / "a.txt").write_text("I cannot reproduce the page, but here is a summary.")
    assert selfcheck.main(["--json", "pages", str(tmp_path)]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [(row["file"], row["summary_reply"]) for row in rows] == [("a.txt", False), ("second/a.txt", True)]
    assert rows[0]["sha256"] == selfcheck.file_hash(tmp_path / "a.txt")
    assert selfcheck.main(["pages", str(tmp_path)]) == 0
    assert "(reply is a summary)" in capsys.readouterr().out


# ---------------------------------------------------------------- length limits


def summary_report(tmp_path: Path, summary: str) -> Path:
    (tmp_path / "engine.json").write_text(json.dumps({"p50": 500000.0, "p80": 600000.0}))
    report = tmp_path / "cost-roi.md"
    report.write_text("Sources checked on 2026-12-05.\n\n# Cost\n\n## 1. Executive summary for a CIO/CFO\n\n"
                      + summary + "\n\n## 2. Next part\n\n" + "word " * 2000 + "\n")
    return report


def cost_codes(report: Path) -> list[str]:
    return [p["code"] for p in selfcheck.check_cost(report, [report.parent / "engine.json"])]


def test_the_executive_summary_has_a_word_limit_and_a_figure_limit(tmp_path):
    at_limit = "Cost at P50 is $500,000 and at P80 $600,000. " + "word " * (selfcheck.SUMMARY_MAX_WORDS - 9)
    assert selfcheck.count_words(at_limit) == selfcheck.SUMMARY_MAX_WORDS == 350
    assert cost_codes(summary_report(tmp_path, at_limit)) == []           # the rest of the report is not counted
    assert cost_codes(summary_report(tmp_path, at_limit + "more")) == ["summary-too-long"]
    figures = "Cost at P50 is $500,000 and at P80 $600,000. " + "500,000 " * (selfcheck.SUMMARY_MAX_FIGURES - 4)
    assert selfcheck.count_figures(figures) == selfcheck.SUMMARY_MAX_FIGURES == 47
    assert cost_codes(summary_report(tmp_path, figures)) == []
    assert cost_codes(summary_report(tmp_path, figures + "600,000")) == ["summary-too-many-figures"]
    both = cost_codes(summary_report(tmp_path, at_limit + "600,000 " * 50))
    assert both == ["summary-too-long", "summary-too-many-figures"]


def test_a_cost_report_without_an_executive_summary_heading_is_a_problem(tmp_path):
    (tmp_path / "engine.json").write_text(json.dumps({"p50": 500000.0, "p80": 600000.0}))
    report = tmp_path / "cost-roi.md"
    report.write_text("Sources checked on 2026-12-05.\n\nCost at P50 is $500,000 and at P80 $600,000.\n")
    assert cost_codes(report) == ["executive-summary-missing"]


def test_words_are_counted_as_a_reader_reads_them():
    table = "| Option | Cost |\n| --- | ---: |\n| Build | $500,000 |\n"
    assert selfcheck.count_words(table) == 4                 # cells, not rules or pipes
    assert selfcheck.count_words("One two.\n\n```mermaid\ngraph TD; A-->B\n```\n\n<!-- note -->\n— three") == 3
    assert selfcheck.count_figures("P50 $1,598,441.50 in 2027, 69.7%") == 4      # 50 / 1,598,441.50 / 2027 / 69.7


def test_the_brief_has_a_word_ceiling_and_only_figures_from_the_reports(tmp_path):
    (tmp_path / "decision.json").write_text(json.dumps({"ev_p50": 501690.0}))
    (tmp_path / "cost-roi.md").write_text("Sources checked on 2026-12-05.\n\nNPV at P50 is 305,694.\n")
    brief = tmp_path / "brief.md"
    body = "# Brief\n\nExpected value 501,690; NPV 305,694.\n\n```mermaid\n" + "node " * 3000 + "\n```\n"
    filler = selfcheck.BRIEF_MAX_WORDS - selfcheck.count_words(body)
    brief.write_text(body + "word " * filler)
    assert selfcheck.BRIEF_MAX_WORDS == 1500
    assert selfcheck.main(["--no-log", "brief", str(brief)]) == 0         # at the ceiling; the diagram is not counted
    brief.write_text(body + "word " * (filler + 1))
    found = selfcheck.check_brief(brief, selfcheck.result_files(tmp_path) + [tmp_path / "cost-roi.md"])
    assert [p["code"] for p in found] == ["brief-too-long"]
    assert "1501 words; the limit is 1500" in found[0]["message"]
    brief.write_text("# Brief\n\nExpected value 501,960.\n")              # digits swapped
    assert selfcheck.main(["--no-log", "brief", str(brief)]) == 2


# --- independent QA review, 2026-12-06: signs ------------------------------------------


@pytest.mark.parametrize("line, code", [
    ("NPV +45,000 over the horizon.", "number-sign-differs"),
    ("NPV is 45,000.", "npv-sign-missing"),
    ("NPV −45,000.", None),
    ("NPV -45,000.", None),
    ("The option loses 45,000; its NPV is negative.", None),
    ("NPV of option A: a loss of 45,000.", None),
])
def test_the_numbers_check_keeps_the_sign(tmp_path, line, code):
    reference = tmp_path / "result.json"
    reference.write_text(json.dumps({"options": [{"option": "A", "npv_p50": -45000}]}))
    report = tmp_path / "report.md"
    report.write_text(f"# Report\n\n{line}\n")
    found = [p["code"] for p in selfcheck.check_numbers(report, [reference])]
    assert found == ([code] if code else [])


def test_a_positive_figure_matches_a_positive_reference_and_a_signed_one_its_own_sign(tmp_path):
    reference = tmp_path / "result.json"
    reference.write_text(json.dumps({"a": 45000, "b": -12000}))
    report = tmp_path / "report.md"
    report.write_text("# R\n\nNPV +45,000 and NPV 45,000. A cost of 12,000; NPV −12,000.\n")
    assert selfcheck.check_numbers(report, [reference]) == []


# --- independent QA review, 2026-12-06: where a quote came from -------------------------


def test_a_quote_saved_for_another_source_does_not_support_the_verdict(tmp_path):
    """QA probe: a verdict citing FedRAMP whose quote was saved only in a file fetched
    from a GAO page. Neither the quote check nor the fetch-hash check may accept it."""
    (tmp_path / "fetched").mkdir()
    other = tmp_path / "fetched" / "gao-fedramp.txt"
    other.write_text("--- https://www.gao.gov/products/gao-24-106591 ---\n" + PAGE)
    bare = verdict()
    assert run(tmp_path, [bare], page=None) == ["quote-from-another-source", "fetch-file-for-another-source"]
    hashed = verdict(fetch_file="gao-fedramp.txt", fetch_sha256=selfcheck.file_hash(other))
    assert run(tmp_path, [hashed], page=None) == ["quote-from-another-source", "fetch-file-for-another-source"]


def test_in_a_file_of_several_pages_the_quote_must_be_under_the_cited_url(tmp_path):
    (tmp_path / "fetched").mkdir()
    url = verdict()["url"]
    saved = tmp_path / "fetched" / "fedramp-notices.txt"
    saved.write_text(f"--- https://www.fedramp.gov/other-page/ ---\n{PAGE}\n--- {url} ---\nNothing here.\n")
    assert "quote-from-another-source" in run(tmp_path, [verdict()], page=None)
    saved.write_text(f"--- https://www.fedramp.gov/other-page/ ---\nNothing here.\n--- {url} ---\n{PAGE}\n")
    assert run(tmp_path, [verdict()], page=None) == []


# --- Maintainer note, 2026-12-06: P50 figures carry their P80 ----------------------------------------


@pytest.mark.parametrize("markdown, codes", [
    ("Cost is 9.4 million at P50 and 9.7 million at P80.", []),
    ("Cost is 9.4 million at P50. P80 is 9.7 million.", ["p50-without-p80"]),
    ("| Option | One-time P50 | Recurring P50 |\n| --- | --- | --- |\n| A | 1 | 2 |", ["p50-without-p80"]),
    ("| Option | Cost P50 | Cost P80 |\n| --- | --- | --- |\n| A | 1 | 2 |", []),
    ("| Total (cost P50) | 9,449,583 |", ["p50-without-p80"]),
    ("Option A pays back in month 42.", ["payback-without-p80"]),
    ("Option A pays back in month 42 at P50 and month 43 at P80.", []),
    ("P50 and P80 are explained below.", []),
    ("```\nCost P50 9,449,583\n```", []),
])
def test_a_p50_figure_needs_its_p80_in_the_same_row_or_sentence(markdown, codes):
    assert [p["code"] for p in selfcheck.check_p80_pairs(markdown)] == codes


# --- Maintainer note, 2026-12-06: a category's P80 is a share of the total P80 -----------------------


@pytest.mark.parametrize("markdown, codes", [
    ("Labor is 5,383,583 at P50 and 5,501,952 at P80.", ["p80-allocation-unlabelled"]),
    ("Labor is 5,383,583 at P50; its share of the total P80 is 5,501,952.", []),
    ("| Option | Vendor P50 | Vendor P80 |\n| --- | --- | --- |\n| A | 1 | 2 |", ["p80-allocation-unlabelled"]),
    ("| Option | Vendor P50 | Vendor, share of total P80 |\n| --- | --- | --- |\n| A | 1 | 2 |", []),
    ("Total cost is 9,449,583 at P50 and 9,657,351 at P80.", []),
    ("Payback is month 42 at P50 and month 43 at P80.", []),
])
def test_a_category_figure_at_p80_is_labelled_as_a_share_of_the_total(markdown, codes):
    assert [p["code"] for p in selfcheck.check_p80_allocations(markdown)] == codes
