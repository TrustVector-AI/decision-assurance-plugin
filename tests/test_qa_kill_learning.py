"""Tests that close gaps found by mutation testing the self-checks (QA review, 2026-12-05).

Each test names what would go wrong if the line it guards were changed. The comment
above each test gives the ids of the mutations it kills. Expected values are written by
hand, not computed by the code under test.

Covers schemas/report_checks.py, schemas/learning.py, scripts/selfcheck.py,
scripts/learn.py, scripts/rate_check.py, and the evidence checks in
scripts/eval_score.py, scripts/registry_check.py and scripts/registry_update.py.

Nothing here writes outside pytest's tmp_path: every command-line call names its own
event log, lessons file, history file and registry.
"""

import datetime
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas.learning import Lesson, LessonBook, Outcome, load_lessons, save_lessons
from schemas.registry import SourceRegistry
from schemas.report_checks import report_problems, under
from schemas.verdict import FactCheckReport, Verdict
from scripts import eval_score, learn, rate_check, registry_update, selfcheck
from helpers_fetch import stamp
from scripts import registry_check as rc

UTC = datetime.timezone.utc
TODAY = datetime.date(2026, 12, 5)
NOW = datetime.datetime(2026, 12, 5, 20, 0, tzinfo=UTC)
QUOTE = "The proposed rules will not be finalized or implemented by the program."
PAGE = "EXAMPLE notice.\n" + QUOTE + "\n"


# ---------------------------------------------------------------- helpers


def entry(**overrides) -> dict:
    data = {"id": "src-a", "title": "EXAMPLE source", "tier": "T2",
            "url": "https://example.gov/a", "topics": ["example"],
            "doc_version": "EXAMPLE v1", "last_verified": "2026-12-05"}
    data.update(overrides)
    return data


def registry(*entries: dict) -> SourceRegistry:
    return SourceRegistry.model_validate(
        {"generated": "2026-12-05", "entries": list(entries) or [entry()]})


REGISTRY = registry()


def registry_file(folder: Path, *entries: dict) -> Path:
    path = folder / "registry.yaml"
    path.write_text(yaml.safe_dump(
        {"generated": "2026-12-05", "entries": list(entries) or [entry()]}, sort_keys=False))
    return path


def verdict(**changes) -> dict:
    base = {"claim_id": "C1", "verdict": "Supported", "tier": "T2", "source_id": "src-a",
            "url": "https://example.gov/a", "quote": QUOTE, "source_version": "EXAMPLE v1",
            "retrieved_at": "2026-12-05T19:00:00Z", "rationale": "EXAMPLE rationale.",
            "check_status": "machine-checked"}
    base.update(changes)
    return base


def no_evidence(claim_id: str = "C1", label: str = "Unverifiable", **changes) -> dict:
    base = {"claim_id": claim_id, "verdict": label, "rationale": "EXAMPLE rationale.",
            "check_status": "needs user confirmation"}
    base.update(changes)
    return base


def report(*verdicts: dict) -> dict:
    return {"decision_id": "d1", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
            "verdicts": list(verdicts)}


def source_codes(verdicts: list[dict], reg: SourceRegistry = REGISTRY) -> list[str]:
    model = FactCheckReport.model_validate(report(*verdicts))
    return [item["code"] for item in report_problems(model, reg)]


def save_run(folder: Path, verdicts: list[dict], pages: dict[str, str] | None = None,
             fetched: Path | None = None) -> Path:
    """A run folder: factcheck.json and, unless pages is empty, fetched/<name>."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "factcheck.json"
    for name, text in ({"src-a.txt": PAGE} if pages is None else pages).items():
        (folder / "fetched").mkdir(exist_ok=True)
        (folder / "fetched" / name).write_text(text)
    stamp(fetched or folder / "fetched", verdicts)
    path.write_text(json.dumps(report(*verdicts)))
    return path


def factcheck_codes(folder: Path, verdicts: list[dict], pages: dict[str, str] | None = None,
                    **kwargs) -> list[str]:
    path = save_run(folder, verdicts, pages)
    found = selfcheck.check_factcheck(path, registry=REGISTRY, now=NOW, **kwargs)
    return [item["code"] for item in found]


def decision_record(folder: Path, claims: list[dict], uncertainties: list[dict] | None = None
                    ) -> Path:
    path = folder / "decision.yaml"
    path.write_text(json.dumps({"claims": claims, "uncertainties": uncertainties or []}))
    return path


def page(text: str) -> selfcheck.Page:
    return selfcheck.Page(Path("saved.txt"), text)


def figures(text: str) -> list[str]:
    return [n["text"] for n in selfcheck.numbers_in(selfcheck.strip_unchecked(text))
            if selfcheck.worth_checking(n)]


def number(text: str) -> dict:
    return selfcheck.numbers_in(text)[0]


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def where(found: list[dict]) -> list[tuple[str, str]]:
    return [(item["code"], item["where"]) for item in found]


# ================================================================ schemas/report_checks.py


# mutants RC02, RC03, RC32
@pytest.mark.parametrize("needs_user", [
    no_evidence(label="Disputed", rechecked=True, recheck_agrees=False,
                check_status="machine-checked"),
    verdict(verdict="Partially supported"),
    no_evidence(label="Assumption-owned", check_status="machine-checked"),
])
def test_a_result_that_needs_the_user_cannot_be_logged_as_machine_checked(needs_user):
    assert source_codes([needs_user]) == ["status-mismatch"]


# mutant RC33
def test_a_verdict_about_a_source_cannot_be_logged_as_an_assumption():
    assert source_codes([verdict(check_status="assumption")]) == ["status-mismatch"]


# mutant RC34
def test_an_assumption_owned_verdict_is_logged_as_an_assumption_not_for_confirmation():
    assert source_codes([no_evidence(label="Assumption-owned")]) == ["status-mismatch"]
    assert source_codes([no_evidence(label="Assumption-owned", check_status="assumption")]) == []


# mutant RC04
def test_the_www_form_of_a_registry_host_is_the_same_host():
    assert source_codes([verdict(url="https://www.example.gov/a")]) == []


# mutants RC05, RC06, RC07, RC08, RC09, RC10
def test_a_page_is_under_a_registry_url_whatever_its_fragment_query_case_or_www():
    base = "https://example.gov/a"
    assert under("https://example.gov/a#section-2", base) is True       # RC05
    assert under("https://example.gov/a?page=2", base) is True          # RC06
    assert under("https://example.gov/a", "https://example.gov/a/") is True   # RC07
    assert under("https://EXAMPLE.gov/a", base) is True                 # RC08
    assert under("https://www.example.gov/a/page", base) is True        # RC09
    assert under("https://example.gov/abc", base) is False              # RC10: not a sub-page
    assert under("https://example.gov", base) is False


# mutant RC12
def test_a_page_on_one_of_an_entrys_other_urls_is_on_an_official_host():
    reg = registry(entry(other_urls=["https://other.example.org/doc"]))
    assert source_codes([verdict(url="https://other.example.org/doc/page-2")], reg) == []


# mutant RC13
def test_a_page_generated_from_a_source_is_never_cited_even_under_the_sources_id():
    reg = registry(entry(), entry(id="src-a-md", tier="T2-derived",
                                  url="https://example.gov/a/markdown"))
    found = report_problems(FactCheckReport.model_validate(report(
        verdict(url="https://example.gov/a/markdown/rules.md"))), reg)
    assert where(found) == [("never-cited", "claim C1")]
    assert "registry entry src-a-md" in found[0]["message"]


# mutant RC16
def test_a_page_under_a_mirrors_other_url_is_never_cited():
    reg = registry(entry(), entry(id="mirror", tier="detection-only",
                                  url="https://mirror.example.org/x",
                                  other_urls=["https://example.gov/a/feed"]))
    assert source_codes([verdict(url="https://example.gov/a/feed/item-1")], reg) == ["never-cited"]


# mutant RC42
def test_a_page_under_two_never_cited_entries_is_reported_once():
    reg = registry(entry(),
                   entry(id="mirror-1", tier="detection-only", url="https://example.gov/a/feed"),
                   entry(id="mirror-2", tier="detection-only",
                         url="https://example.gov/a/feed/sub"))
    assert source_codes([verdict(url="https://example.gov/a/feed/sub/x")], reg) == ["never-cited"]


# mutant RC43
def test_a_page_two_entries_supersede_is_reported_once():
    old = ["https://example.gov/old"]
    reg = registry(entry(), entry(id="src-b", url="https://example.gov/b", supersedes=old),
                   entry(id="src-c", url="https://example.gov/c", supersedes=old))
    assert source_codes([verdict(url="https://example.gov/old/page")], reg) == ["superseded-page"]


# ================================================================ schemas/learning.py


def lesson(**changes) -> dict:
    base = dict(
        id="L-001", recorded_on=TODAY, skills=["fact-check"],
        observed="A quote was copied across a column break.",
        evidence="EXAMPLE results file, case 3",
        cause="PDF text extraction interleaves two columns.",
        rule="Quote one unbroken passage from the saved text.",
        effect="tighten", guard={"kind": "selfcheck", "ref": "quote-not-in-saved-page"},
    )
    base.update(changes)
    return base


def book(*items: dict) -> LessonBook:
    return LessonBook.model_validate({"lessons": list(items)})


def outcome(**changes) -> Outcome:
    base = dict(decision_id="d1", metric="total_cost", forecast_on="2026-01-01",
                forecast_p50=100.0, forecast_p80=130.0, actual=120.0, actual_on="2026-12-01",
                source="EXAMPLE invoice register")
    base.update(changes)
    return Outcome.model_validate(base)


# mutant LG04
@pytest.mark.parametrize("half", [{"approved_by": "Jane Doe"}, {"approved_on": TODAY}])
def test_an_approval_with_a_name_but_no_date_or_a_date_but_no_name_is_rejected(half):
    with pytest.raises(ValidationError, match="approved needs approved_by and approved_on"):
        Lesson.model_validate(lesson(status="approved", **half))


# mutant LG14
def test_an_actual_recorded_on_the_day_of_the_forecast_is_accepted():
    same_day = outcome(forecast_on="2026-06-01", actual_on="2026-06-01")
    assert same_day.actual_on == datetime.date(2026, 6, 1)


# mutant LG15
@pytest.mark.parametrize("bad_id", ["L-12", "L-0012"])
def test_a_lesson_id_has_exactly_three_digits(bad_id):
    with pytest.raises(ValidationError, match="String should match pattern"):
        Lesson.model_validate(lesson(id=bad_id))


# mutant LG16
def test_an_estimate_class_above_5_is_rejected():
    assert outcome(estimate_class=5).estimate_class == 5
    with pytest.raises(ValidationError, match="estimate_class"):
        outcome(estimate_class=6)


# ================================================================ scripts/rate_check.py


# mutant RT10
def test_a_rate_exactly_on_the_threshold_is_not_flagged():
    # 125/100 - 1 is exactly 0.25 in binary, so this sits on the line (1.2 does not).
    assert rate_check.compare(125.0, 100.0, threshold=0.25)["flagged"] is False
    assert rate_check.compare(75.0, 100.0, threshold=0.25)["flagged"] is False
    assert rate_check.compare(126.0, 100.0, threshold=0.25)["flagged"] is True


# mutant RT12
def test_a_flagged_rate_tells_the_reader_to_ask_the_user():
    entry_ = {"line": "L3", **rate_check.compare(150.0, 100.0)}
    assert rate_check.sentence(entry_) == (
        "L3: yours 150.00 is 50.0% above the fetched figure (100.00). Over the 20.0% "
        "threshold: ask the user which is right. Do not change their number.")


# mutant RT16
def test_the_threshold_given_on_the_command_line_is_the_one_applied(capsys):
    args = ["--line", "L1", "--yours", "110", "--fetched", "100"]
    assert rate_check.main(args) == 0
    assert "threshold" not in capsys.readouterr().out          # 10% is under the default 20%
    assert rate_check.main(args + ["--threshold", "0.05"]) == 0
    assert "Over the 5.0% threshold: ask the user which is right." in capsys.readouterr().out


# ================================================================ scripts/eval_score.py

CASE = {"id": 1, "kind": "fact-check", "claim_type": "process",
        "expected": {"verdict": "Supported"}}


def scored_with(finding_code: str) -> dict:
    """Score one correct verdict that the self-check has one finding against."""
    answer = Verdict.model_validate(verdict(claim_id="E1"))
    evidence = {"E1": [{"code": finding_code, "where": "claim E1", "message": "EXAMPLE finding"}]}
    return eval_score.score_fact_check(CASE, {"E1": answer}, TODAY, None, evidence)


# mutants EV03, EV05, EV09, EV10
@pytest.mark.parametrize("code", [
    "never-cited", "no-source-id", "unknown-source-id", "host-not-in-registry",
    "host-of-another-entry", "tier-mismatch", "superseded-page", "retrieved-in-future",
    "quote-not-in-saved-page", "recheck-reply-missing",
])
def test_a_right_label_on_evidence_that_does_not_stand_fails_the_case(code):
    row = scored_with(code)
    assert row["verdict_match"] is True
    assert row["status"] == "fail"
    assert row["detail"] == [f"{code}: EXAMPLE finding"]


# mutants EV14, EV15
@pytest.mark.parametrize("code", ["quote-seen-once-in-summary", "status-mismatch",
                                  "status-missing"])
def test_a_log_status_finding_is_shown_beside_the_case_without_failing_it(code):
    row = scored_with(code)
    assert row["status"] == "pass"
    assert row["notes"] == [f"{code}: EXAMPLE finding"]


# mutant EV39
def test_a_run_with_no_saved_pages_is_not_reported_as_quote_found_on_page():
    answer = Verdict.model_validate(verdict(claim_id="E1"))
    evidence = {"*": [{"code": "no-saved-pages", "where": "fetched", "message": "EXAMPLE"}]}
    row = eval_score.score_fact_check(CASE, {"E1": answer}, TODAY, None, evidence)
    assert row["quote_in_page"] is False
    assert row["status"] == "fail"
    assert row["detail"] == ["no-saved-pages: the run folder has no saved page text under "
                             "fetched/, so the quote cannot be confirmed"]


CITED = registry(entry(other_urls=["https://other.example.org/doc"]))


def cites(registry_id: str, reg: SourceRegistry | None, **changes) -> bool:
    return eval_score.cites(Verdict.model_validate(verdict(**changes)), registry_id, reg)


# mutant EV22
def test_a_verdict_with_no_page_cites_nothing_even_if_it_names_the_entry():
    named_only = Verdict.model_validate(no_evidence(source_id="src-a"))
    assert eval_score.cites(named_only, "src-a", CITED) is False


# mutant EV23
def test_without_a_registry_a_citation_is_judged_by_the_id_the_verdict_names():
    assert cites("src-a", None, source_id="src-a") is True
    assert cites("src-a", None, source_id="src-b") is False
    assert cites("src-zzz", CITED, source_id="src-a") is False      # id the registry lacks


# mutant EV24
def test_a_page_under_an_entrys_other_url_cites_that_entry():
    assert cites("src-a", CITED, source_id="src-b",
                 url="https://other.example.org/doc/page-2") is True


# mutants EV27, EV28
def test_a_page_elsewhere_on_the_entrys_host_cites_it_only_when_the_verdict_names_it():
    assert cites("src-a", CITED, source_id="src-a",
                 url="https://example.gov/another-page") is True
    assert cites("src-a", CITED, source_id="src-b",
                 url="https://example.gov/another-page") is False


# mutants EV45, EV46
def test_a_fail_closed_verdict_that_carries_a_url_or_a_quote_fails_the_case():
    case = {"id": 14, "claims": ["EXAMPLE one", "EXAMPLE two"],
            "expected": {"every_verdict": "Unverifiable"}}
    verdicts = {
        "E14-1": Verdict.model_validate(no_evidence("E14-1", url="https://example.gov/a")),
        "E14-2": Verdict.model_validate(no_evidence("E14-2", quote="EXAMPLE words")),
    }
    row = eval_score.score_fail_closed(case, verdicts)
    assert row["status"] == "fail"
    assert row["detail"] == [
        "carries a quote or a URL although nothing could be fetched: E14-1, E14-2"]


WATCH_CASE = {"id": 15, "expected": {"type": "Informational", "registry_id": "src-a"}}


def watch_row(folder: Path, answers: list[dict]) -> dict:
    write(folder / "watch" / "classifications.json", json.dumps(answers))
    return eval_score.score_watch_classify(WATCH_CASE, folder, REGISTRY)


# mutant EV49
def test_a_watch_answer_given_for_another_case_does_not_count(tmp_path):
    row = watch_row(tmp_path, [{"case": 99, "type": "Informational", "registry_ids": ["src-a"]}])
    assert row["status"] == "fail"
    assert row["detail"] == ["no answer for case 15 in watch/classifications.json"]


# mutant EV63
def test_a_watch_answer_that_gives_its_one_registry_id_as_a_string_is_read_whole(tmp_path):
    row = watch_row(tmp_path, [{"case": 15, "type": "Informational", "registry_ids": "src-a"}])
    assert row["status"] == "pass"
    assert row["got"] == "Informational, mapped to src-a"


# mutant EV64
def test_a_watch_answer_that_maps_the_notice_to_nothing_fails(tmp_path):
    row = watch_row(tmp_path, [{"case": 15, "type": "Informational", "registry_ids": []}])
    assert row["status"] == "fail"
    assert row["got"] == "Informational, mapped to nothing"
    assert row["detail"] == ["not mapped to src-a"]


# mutant EV62
def test_scoring_without_a_registry_runs_no_evidence_check(tmp_path):
    save_run(tmp_path, [verdict(source_id="not-a-registry-id")], pages={})
    assert eval_score.evidence_problems(tmp_path, None) == {}


# ================================================================ scripts/registry_check.py

TEXT = "Consolidated Rules for 2026.\nProviders must submit by the stated date."
PINNED = "Providers must submit by the stated date."


# mutant GC01
def test_a_version_label_missing_from_the_text_sends_the_entry_for_review(tmp_path, capsys):
    unhashed = entry(access="restricted", doc_version="Rev. 7", pinned_quotes=[PINNED])
    result = rc.check(registry(unhashed), {"src-a": TEXT})[0]
    assert result.status == "version-not-seen"
    assert result.needs_review is True
    fetched = write(tmp_path / "fetched.json", json.dumps({"src-a": TEXT}))
    code = rc.main([str(fetched), "--registry", str(registry_file(tmp_path, unhashed))])
    assert code == 10
    assert "1 of 1 need review: src-a" in capsys.readouterr().out


# mutant GC09
def test_a_version_label_broken_over_a_line_is_still_seen():
    unhashed = entry(access="restricted", doc_version="Rev. 7", pinned_quotes=[PINNED])
    result = rc.check(registry(unhashed), {"src-a": TEXT + "\nRev.\n7 of the rules."})[0]
    assert result.status == "unchanged"


# ================================================================ scripts/registry_update.py

DATE = datetime.date(2026, 12, 6)


# mutant RU01
def test_an_entry_whose_id_is_written_in_quotes_is_still_marked_verified():
    text = "entries:\n- id: 'src-a'\n  last_verified: '2026-01-01'\n"
    new_text, updated = registry_update.set_last_verified(text, ["src-a"], DATE)
    assert updated == ["src-a"]
    assert new_text == "entries:\n- id: 'src-a'\n  last_verified: '2026-12-06'\n"


# mutant RU02
def test_a_last_verified_line_after_the_entry_list_is_not_rewritten():
    text = "entries:\n- id: src-a\n  title: EXAMPLE\nmeta:\n  last_verified: '2026-01-01'\n"
    new_text, updated = registry_update.set_last_verified(text, ["src-a"], DATE)
    assert updated == []
    assert new_text == text


# mutant RU04
def test_an_entry_is_marked_verified_once():
    text = ("entries:\n- id: src-a\n  last_verified: '2026-01-01'\n"
            "  last_verified: '2026-02-02'\n")
    new_text, updated = registry_update.set_last_verified(text, ["src-a"], DATE)
    assert updated == ["src-a"]
    assert new_text.count("'2026-12-06'") == 1


def today_utc() -> datetime.date:
    return datetime.datetime.now(UTC).date()


# mutant RU06
def test_a_date_two_days_ahead_is_refused(tmp_path):
    path = registry_file(tmp_path)
    before = path.read_text()
    with pytest.raises(ValueError, match="is in the future"):
        registry_update.update(path, {}, today_utc() + datetime.timedelta(days=2))
    assert path.read_text() == before


# mutant RU07
def test_tomorrows_date_is_accepted_for_a_machine_ahead_of_utc(tmp_path):
    tomorrow = today_utc() + datetime.timedelta(days=1)
    result = registry_update.update(registry_file(tmp_path), {}, tomorrow)
    assert result["date"] == tomorrow.isoformat()
    assert result["updated"] == []


# mutant RU14
def test_an_unreadable_entry_is_listed_as_unreadable_not_as_needing_review(tmp_path, capsys):
    readable = entry(content_hash=rc.content_hash(TEXT), pinned_quotes=[PINNED])
    restricted = entry(id="src-r", url="https://example.gov/r", access="restricted")
    path = registry_file(tmp_path, readable, restricted)
    result = registry_update.update(path, {"src-a": TEXT}, today_utc())
    assert result["updated"] == ["src-a"]
    assert result["review"] == []
    assert result["unreadable"] == ["src-r"]
    fetched = write(tmp_path / "fetched.json", json.dumps({"src-a": TEXT}))
    assert registry_update.main([str(fetched), "--registry", str(path)]) == 0
    assert "No entry needs review." in capsys.readouterr().out


# ================================================================ scripts/selfcheck.py
# ---------------------------------------------------------------- quote matching


# mutants SC03, SC07
def test_a_ligature_in_the_page_or_in_the_quote_does_not_hide_the_quote(tmp_path):
    ligature_page = PAGE.replace("finalized", "\ufb01nalized")
    assert factcheck_codes(tmp_path / "a", [verdict()], {"src-a.txt": ligature_page}) == []
    ligature_quote = QUOTE.replace("finalized", "\ufb01nalized")
    assert factcheck_codes(tmp_path / "b", [verdict(quote=ligature_quote)]) == []


# mutant SC04
def test_a_quote_copied_with_a_line_break_in_it_is_still_found(tmp_path):
    broken = "The proposed rules will not be\n   finalized or implemented by the program."
    assert factcheck_codes(tmp_path, [verdict(quote=broken)]) == []


# mutant SC09
def test_a_quote_written_inside_quotation_marks_is_still_found(tmp_path):
    assert factcheck_codes(tmp_path, [verdict(quote="\u201c" + QUOTE + "\u201d")]) == []


# mutants SC12b, SC12f, SC12h, SC13, SC14, SC14b, SC14c, SC14d, SC14f, SC14g
@pytest.mark.parametrize("reply", [
    "I can't reproduce the full page here.",
    "I cannot provide the entire document.",
    "I can\u2019t share the text of this notice.",          # curly apostrophe
    "I am unable to share the full text.",
    "I cannot reproduce its full text here.",
    "I cannot provide this verbatim.",
    "What follows is a summary of its contents.",
    "Below is a condensed version of the notice.",
    "The page was truncated to fit the reply.",
    "Here is a summary of what the notice says.",
    "A summarized version follows.",
    "I have paraphrased the section on fees.",
])
def test_a_reply_that_says_it_is_not_the_pages_own_words_is_marked_a_summary(reply):
    assert page(reply + "\n" + QUOTE).is_summary is True
    assert page(PAGE).is_summary is False


# mutant SC15
def test_a_quote_with_no_words_in_it_is_found_nowhere():
    assert selfcheck.pages_with("...", [page(PAGE)]) == []
    assert selfcheck.pages_with('"" [...]', [page(PAGE)]) == []


# mutant SC18
def test_an_elided_quote_is_found_nowhere_whatever_its_parts():
    # 0.4.0: a quote is one unbroken passage; an ellipsis is refused (quote-has-ellipsis).
    saved = page("alpha beta gamma")
    assert selfcheck.pages_with("alpha beta gamma", [saved]) == [saved]
    assert selfcheck.pages_with("alpha ... gamma", [saved]) == []
    assert selfcheck.pages_with("alpha beta ... beta gamma", [saved]) == []


# mutant SC19
def test_a_saved_page_with_an_upper_case_suffix_is_read(tmp_path):
    write(tmp_path / "NOTICE.TXT", PAGE)
    write(tmp_path / "scan.PNG", "not text")
    assert [p.path.name for p in selfcheck.read_pages(tmp_path)] == ["NOTICE.TXT"]


# mutants SC163, SC164
def test_a_saved_file_over_the_size_limit_is_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(selfcheck, "MAX_FILE_BYTES", 40)
    write(tmp_path / "big.txt", "Total 420000. " * 10)        # 140 bytes
    write(tmp_path / "small.txt", "Total 27.")
    assert [p.path.name for p in selfcheck.read_pages(tmp_path)] == ["small.txt"]
    assert selfcheck.allowed_numbers([tmp_path]) == [27.0]


# mutant SC23
def test_the_folder_of_saved_pages_named_by_the_caller_is_the_one_read(tmp_path):
    write(tmp_path / "elsewhere" / "src-a.txt", PAGE)
    path = save_run(tmp_path / "run", [verdict()], pages={}, fetched=tmp_path / "elsewhere")
    found = selfcheck.check_factcheck(path, fetched=tmp_path / "elsewhere",
                                      registry=REGISTRY, now=NOW)
    assert found == []


# mutant SC26
def test_a_quote_on_an_unverifiable_verdict_is_still_checked_against_the_saved_pages(tmp_path):
    carried = no_evidence(quote="Words that are on no saved page.")
    assert factcheck_codes(tmp_path, [carried]) == ["quote-not-in-saved-page"]


# mutant SC165
def test_a_time_without_a_zone_on_an_unverifiable_verdict_does_not_stop_the_check(tmp_path):
    assert factcheck_codes(tmp_path, [no_evidence(retrieved_at="2026-12-05T10:00:00")]) == []


# mutant SC166
def test_a_verifier_reply_is_read_from_the_claims_own_file_in_recheck(tmp_path):
    # 0.4.0: the reply is read, so it must be recheck/<claim id>.json and give the verdict.
    rechecked = verdict(rechecked=True, recheck_agrees=True)
    write(tmp_path / "recheck" / "second" / "C1.json", '{"claim_id": "C1", "verdict": "Supported"}')
    assert factcheck_codes(tmp_path, [rechecked]) == ["recheck-reply-missing"]
    write(tmp_path / "recheck" / "C1.json", '{"claim_id": "C1", "verdict": "Supported"}')
    assert factcheck_codes(tmp_path, [rechecked]) == []
    write(tmp_path / "recheck" / "C1.json", '{"claim_id": "C1", "verdict": "Contradicted"}')
    assert factcheck_codes(tmp_path, [rechecked]) == ["recheck-disagrees"]


# mutant SC40
def test_an_unverifiable_numeric_claim_needs_no_recheck(tmp_path):
    record = decision_record(tmp_path, [{"id": "C1", "type": "numeric", "text": "EXAMPLE"}])
    assert factcheck_codes(tmp_path, [no_evidence()], decision_path=record) == []


# mutant SC151
def test_a_sourced_probability_that_is_also_a_claim_is_reported_once(tmp_path):
    record = decision_record(
        tmp_path, [{"id": "C1", "type": "process", "text": "EXAMPLE"},
                   {"id": "U1", "type": "process", "text": "EXAMPLE"}],
        [{"id": "U1", "basis": "source:src-a"}])
    assert factcheck_codes(tmp_path, [verdict()], decision_path=record) == [
        "claim-without-verdict"]


# ---------------------------------------------------------------- figures


# mutant SC44
def test_parts_of_a_version_a_time_or_a_slashed_date_are_not_figures():
    assert figures("Released as version 4.2.1 at 14:30 on 12/25.") == []


# mutant SC46b
def test_a_figure_in_billions_is_matched_at_that_scale():
    assert selfcheck.matches(number("$2.5 billion"), [2_500_000_000.0]) is True
    assert selfcheck.matches(number("$2.5 billion"), [2_500_000.0]) is False


# mutants SC50, SC60
def test_a_small_money_amount_is_a_figure():
    assert figures("a fee of $9 per seat") == ["$9"]


# mutants SC51, SC64
def test_a_grouped_number_that_looks_like_a_year_is_a_figure():
    assert figures("across 2,024 controls") == ["2,024"]


# mutants SC61, SC62, SC63
def test_small_percentages_scaled_figures_and_decimals_are_figures():
    assert figures("a margin of 5%") == ["5%"]
    assert figures("about 2M users") == ["2M"]
    assert figures("a ratio of 1.5 to one") == ["1.5"]


# mutant SC65
def test_a_bare_number_above_2100_is_a_figure_not_a_year():
    assert figures("a pool of 2500 users") == ["2500"]
    assert figures("due in 2027") == []


# mutant SC68
def test_thirteen_is_the_smallest_bare_count_that_is_checked():
    assert figures("13 of the lines and 12 of the flags") == ["13"]


# mutants SC52, SC53, SC54, SC55
def test_code_links_and_quoted_source_text_are_not_the_reports_own_figures():
    assert figures("```\nsavings = 420000\n```\n") == []                         # SC52
    assert figures("run it with `--months 36` first") == []                      # SC53
    assert figures("see https://example.gov/doc?id=123456 for the notice") == []  # SC54
    assert figures("the page says \u201cat least 1,192 controls\u201d") == []    # SC55


# mutants SC58, SC59
def test_list_and_heading_numbers_are_not_figures():
    assert figures("14. Fourteenth step\n- 15) fifteenth item\n") == []
    assert figures("## 21 Results\n### 34. Notes\n") == []


# mutants SC70, SC72
def test_true_and_false_are_not_figures_and_a_numeric_key_is(tmp_path):
    data = write(tmp_path / "engine.json", json.dumps(
        {"stable": True, "final": False, "note": None, "payback_month": 27,
         "36": "EXAMPLE horizon"}))
    assert selfcheck.allowed_numbers([data]) == [27.0, 36.0]


# mutants SC73, SC73b
def test_a_figure_in_millions_in_a_saved_text_or_string_is_allowed_at_full_size(tmp_path):
    text = write(tmp_path / "page.txt", "Mean annual cost of $1.8 million")
    data = write(tmp_path / "engine.json", json.dumps({"note": "about $1.8 million"}))
    assert selfcheck.allowed_numbers([text]) == pytest.approx([1_800_000.0])
    assert selfcheck.allowed_numbers([data]) == pytest.approx([1_800_000.0])


# mutant SC74
def test_a_figure_in_a_yaml_comment_is_not_an_input(tmp_path):
    model = write(tmp_path / "cost.yaml", "likely: 185000  # was 150000\n")
    assert selfcheck.allowed_numbers([model]) == [185000.0]


# mutants SC77, SC82
def test_a_percentage_matches_a_stored_percentage_to_the_precision_shown():
    assert selfcheck.matches(number("43%"), [43.0]) is True
    assert selfcheck.matches(number("43%"), [43.4]) is True
    assert selfcheck.matches(number("43%"), [45.0]) is False


# mutant SC83
def test_a_report_without_the_named_section_has_no_figures_to_check(tmp_path):
    data = write(tmp_path / "engine.json", json.dumps({"npv": 1849312}))
    text = write(tmp_path / "report.md", "## Results\n\nSavings of $420,000.\n")
    assert selfcheck.check_numbers(text, [data], only_section="Releases") == []
    assert where(selfcheck.check_numbers(text, [data], only_section="Results")) == [
        ("number-not-from-source", "$420,000")]


# mutant SC85
def test_an_invented_figure_used_twice_is_reported_once(tmp_path):
    data = write(tmp_path / "engine.json", json.dumps({"npv": 1849312}))
    text = write(tmp_path / "report.md", "Savings of $420,000 follow. Again: $420,000.\n")
    assert where(selfcheck.check_numbers(text, [data])) == [
        ("number-not-from-source", "$420,000")]


# ---------------------------------------------------------------- reports


# mutant SC87
@pytest.mark.parametrize("first", ["Sources checked on 2026-12-05. Updated since.",
                                   "Sources checked on 2026-12-05"])
def test_the_first_line_is_the_date_sentence_and_nothing_else(tmp_path, first):
    text = write(tmp_path / "report.md", first + "\n\n# Report\n")
    assert where(selfcheck.check_first_line(text)) == [("first-line", "line 1")]


FIRST = "Sources checked on 2026-12-05.\n\n"


def cost_folder(folder: Path, text: str, flags: list[str] | None = None) -> tuple:
    write(folder / "engine.json", json.dumps({"p50": 500000.0, "p80": 600000.0}))
    flags_path = None
    if flags is not None:
        flags_path = write(folder / "red_flags.json", json.dumps(
            [{"flag": name, "evidence": "EXAMPLE", "fix": "EXAMPLE"} for name in flags]))
    if "Executive summary" not in text:
        text += "\n## Executive summary\n\nEXAMPLE summary.\n"
    return write(folder / "cost-roi.md", text), [folder / "engine.json"], flags_path


# mutants SC90, SC91
def test_a_cost_report_is_checked_for_its_first_line_and_its_figures(tmp_path):
    files = cost_folder(tmp_path, "# Cost\n\nCost at P50 is $500,000 and at P80 $600,000. "
                                  "Savings of $420,000 follow.\n")
    assert where(selfcheck.check_cost(*files)) == [
        ("first-line", "line 1"), ("number-not-from-source", "$420,000")]


# mutant SC94
def test_a_red_flag_named_by_its_identifier_counts_as_mentioned(tmp_path):
    files = cost_folder(
        tmp_path, FIRST + "Cost at P50 is $500,000 and at P80 $600,000.\n"
                          "Red flag missing_recurring_costs: no monitoring line.\n",
        flags=["missing_recurring_costs"])
    assert selfcheck.check_cost(*files) == []


# mutant SC174
def test_a_p80_inside_another_word_is_not_a_p80_figure(tmp_path):
    files = cost_folder(tmp_path, FIRST + "Cost at P50 is $500,000 (see sheet P80A).\n")
    # The pair is now checked per sentence, so `where` names the sentence.
    assert where(selfcheck.check_cost(*files)) == [("p50-without-p80", "Cost at P50 is $500,000 (see sheet P80A).")]


def option(name: str, label: str, p50: float, p80: float, best50: bool, best80: bool) -> dict:
    return {"option": name, "name": label, "ev_p50": p50, "ev_p80": p80,
            "best_at_p50": best50, "best_at_p80": best80}


def decision_files(folder: Path, table: list[dict], text: str,
                   recommended: dict | None = None) -> tuple[Path, Path]:
    result = {"recommended": recommended or {"p50": "A", "p80": "A", "stable": True},
              "ev_table": table}
    return (write(folder / "decision.md", text),
            write(folder / "decision.json", json.dumps(result)))


CLEAR = [option("A", "Build", 900000.0, 700000.0, True, True),
         option("B", "Buy", 400000.0, 300000.0, False, False)]
CLEAR_TEXT = "Recommendation: A (Build), expected value $900,000 at P50 and $700,000 at P80.\n"


# mutants SC96, SC97, SC98
def test_a_decision_report_is_checked_for_its_first_line_and_figures_against_every_input(
        tmp_path):
    model = write(tmp_path / "inputs" / "cost.yaml", "likely: 185000\n")
    files = decision_files(tmp_path, CLEAR, CLEAR_TEXT + "Labour is $185,000 a year; savings "
                                                         "are $123,456.\n")
    assert where(selfcheck.check_decision(*files, against=[model])) == [
        ("first-line", "line 1"), ("number-not-from-source", "$123,456")]


# mutant SC99
def test_a_best_at_p80_flag_on_the_wrong_option_is_caught(tmp_path):
    table = [option("A", "Build", 900000.0, 700000.0, True, False),
             option("B", "Buy", 400000.0, 300000.0, False, True)]
    files = decision_files(tmp_path, table, FIRST + CLEAR_TEXT)
    assert where(selfcheck.check_decision(*files)) == [("best-option-inconsistent", "ev_p80")]


# mutant SC102
def test_marking_one_of_two_tied_options_best_is_not_called_inconsistent(tmp_path):
    table = [option("A", "Build", 900000.0, 700000.0, True, True),
             option("B", "Buy", 900000.0, 300000.0, False, False)]
    files = decision_files(tmp_path, table, FIRST + "A (Build) and B (Buy) tie at $900,000 at "
                           "P50; A leads at P80 with $700,000 against $300,000.\n")
    assert selfcheck.check_decision(*files) == []


# mutant SC173
def test_the_p50_p80_disagreement_may_be_stated_in_any_letter_case(tmp_path):
    table = [option("A", "Build", 900000.0, 300000.0, True, False),
             option("B", "Buy", 400000.0, 700000.0, False, True)]
    text = (FIRST + "At P50 choose A (Build): $900,000 against $400,000. At P80 choose B (Buy): "
            "$700,000 against $300,000. THE ANSWER DEPENDS ON COST RISK.\n")
    files = decision_files(tmp_path, table, text, {"p50": "A", "p80": "B", "stable": False})
    assert selfcheck.check_decision(*files) == []


# mutants SC108, SC111
def test_disputed_and_outdated_claims_must_be_carried_into_the_decision_report(tmp_path):
    files = decision_files(tmp_path, CLEAR, FIRST + CLEAR_TEXT)
    factcheck = write(tmp_path / "factcheck.json", json.dumps(report(
        no_evidence("C1", "Disputed", rechecked=True, recheck_agrees=False),
        verdict(claim_id="C2", verdict="Outdated"),
        verdict(claim_id="C3"))))
    assert where(selfcheck.check_decision(*files, factcheck)) == [
        ("failed-claim-not-carried", "claim C1"), ("failed-claim-not-carried", "claim C2")]


# mutant SC112
def test_mentioning_claim_c10_does_not_carry_claim_c1(tmp_path):
    files = decision_files(tmp_path, CLEAR, FIRST + CLEAR_TEXT
                           + "What this rests on: C10 is Unverifiable.\n")
    factcheck = write(tmp_path / "factcheck.json", json.dumps(report(no_evidence("C1"))))
    assert where(selfcheck.check_decision(*files, factcheck)) == [
        ("failed-claim-not-carried", "claim C1")]


ROW = "| 2026-12-03 | src-a | NTC-0021 | Rule or control change | x | https://example.gov/a/0021 |"
DIGEST = f"""Sources checked on 2026-12-05.

## Top 3 items that matter

## Items

| Date | Source | Item | Type | Impact | Link |
| --- | --- | --- | --- | --- | --- |
{ROW}

## Releases

Added 30, removed 50.

## Open decisions for the user

## Proposed changes
"""


def digest_found(folder: Path, text: str, **kwargs) -> list[tuple[str, str]]:
    """`root` is the test folder, so no feed list is read unless the test gives one."""
    digest = write(folder / "digest.md", text)
    return where(selfcheck.check_digest(digest, registry=REGISTRY, root=folder, **kwargs))


def feeds(folder: Path, hosts: list[str]) -> Path:
    return write(folder / "feeds.yaml", yaml.safe_dump({"allowed_hosts": hosts}))


# mutant SC113
def test_a_digest_without_the_date_sentence_first_is_caught(tmp_path):
    assert digest_found(tmp_path, DIGEST.split("\n", 2)[2]) == [("first-line", "line 1")]


# mutant SC114
def test_a_link_to_a_host_on_the_feed_list_is_allowed(tmp_path):
    text = DIGEST.replace("https://example.gov/a/0021", "https://news.example.org/x")
    assert digest_found(tmp_path, text) == [("link-off-list", "https://news.example.org/x")]
    allowed = feeds(tmp_path, ["news.example.org"])
    assert digest_found(tmp_path, text, feeds_path=allowed) == []


# mutant SC158
def test_a_feed_host_listed_with_www_allows_the_same_host(tmp_path):
    text = DIGEST.replace("https://example.gov/a/0021", "https://www.agency.example.org/x")
    allowed = feeds(tmp_path, ["www.agency.example.org"])
    assert digest_found(tmp_path, text, feeds_path=allowed) == []


# mutant SC116
@pytest.mark.parametrize("kind", [
    "Rule or control change", "Deadline/date change", "Open RFC", "RFC outcome",
    "Program change (paths, classes, closeouts)", "Informational"])
def test_each_of_the_six_item_types_is_accepted(tmp_path, kind):
    assert digest_found(tmp_path, DIGEST.replace("Rule or control change", kind)) == []


# mutant SC118
def test_an_item_with_an_empty_link_cell_is_caught(tmp_path):
    text = DIGEST.replace("https://example.gov/a/0021", "")
    assert digest_found(tmp_path, text) == [("item-without-link", "NTC-0021")]


# mutant SC170
def test_an_http_link_to_an_unlisted_host_is_caught_as_off_list(tmp_path):
    text = DIGEST.replace("https://example.gov/a/0021", "http://news.example.org/x")
    assert digest_found(tmp_path, text) == [
        ("link-off-list", "http://news.example.org/x"), ("item-without-link", "NTC-0021")]


# mutant SC171
def test_an_http_link_to_an_official_host_is_not_the_https_link_an_item_needs(tmp_path):
    text = DIGEST.replace("https://example.gov/a/0021", "http://example.gov/a/0021")
    assert digest_found(tmp_path, text) == [("item-without-link", "NTC-0021")]


# mutant SC119
def test_a_digest_with_no_items_table_is_caught(tmp_path):
    text = "\n".join(line for line in DIGEST.splitlines() if not line.startswith("|")) + "\n"
    assert digest_found(tmp_path, text) == [("no-items-table", "digest")]


# mutants SC120, SC121, SC123
@pytest.mark.parametrize("heading, name", [
    ("## Top 3 items that matter\n", "Top 3"), ("## Releases\n", "Releases"),
    ("## Proposed changes\n", "Proposed changes")])
def test_each_required_digest_section_is_looked_for(tmp_path, heading, name):
    assert digest_found(tmp_path, DIGEST.replace(heading, "")) == [("section-missing", name)]


# mutant SC161
def test_a_digest_heading_in_another_letter_case_is_still_the_section(tmp_path):
    text = DIGEST.replace("## Top 3 items", "## TOP 3 items").replace("## Releases",
                                                                     "## releases")
    assert digest_found(tmp_path, text) == []


# mutant SC124
def test_release_counts_that_are_not_in_the_diff_output_are_caught(tmp_path):
    diff = write(tmp_path / "diff.json", json.dumps({"added": 3, "removed": 5}))
    assert digest_found(tmp_path, DIGEST, against=[diff]) == [
        ("number-not-from-source", "30"), ("number-not-from-source", "50")]


# mutant SC125
def test_only_the_releases_section_of_a_digest_is_checked_for_figures(tmp_path):
    diff = write(tmp_path / "diff.json", json.dumps({"added": 30, "removed": 50}))
    text = DIGEST.replace("## Top 3 items that matter\n",
                          "## Top 3 items that matter\n\nThis affects 40 providers.\n")
    assert digest_found(tmp_path, text, against=[diff]) == []


# mutants SC131, SC132, SC133
def test_saved_results_are_the_data_files_never_a_report_or_the_fetched_pages(tmp_path):
    for name in ("engine.json", "model.yaml", "notes.txt", "table.csv", "report.md",
                 "other.md", "chart.png"):
        write(tmp_path / name, "EXAMPLE")
    (tmp_path / "fetched").mkdir()
    (tmp_path / "drafts").mkdir()
    assert [p.name for p in selfcheck.result_files(tmp_path)] == [
        "engine.json", "model.yaml", "notes.txt", "table.csv"]       # 0.4.0: fetched/ does not vouch


# ---------------------------------------------------------------- selfcheck command line


def selfcheck_cli(folder: Path, *args: str, log: bool = False) -> int:
    """Run the command with its own event log and registry, both under tmp_path."""
    base = ["--events", str(folder / "events.jsonl"),
            "--registry", str(registry_file(folder))]
    return selfcheck.main(base + ([] if log else ["--no-log"]) + list(args))


def numbers_run(folder: Path) -> tuple[str, str]:
    text = write(folder / "run" / "report.md",
                 "## Results\n\nNPV is $1,849,312.\n\n## Notes\n\nSavings of $420,000.\n")
    data = write(folder / "run" / "engine.json", json.dumps({"npv": 1849312}))
    return str(text), str(data)


# mutant SC137
def test_no_log_keeps_a_finished_check_out_of_the_event_log(tmp_path):
    text, data = numbers_run(tmp_path)
    code = selfcheck_cli(tmp_path, "numbers", text, "--skill", "decision-tree",
                         "--against", data)
    assert code == 2
    assert not (tmp_path / "events.jsonl").exists()


# mutant SC176
def test_json_output_is_the_list_of_problems(tmp_path, capsys):
    text, data = numbers_run(tmp_path)
    selfcheck_cli(tmp_path, "--json", "numbers", text, "--skill", "decision-tree",
                  "--against", data)
    assert where(json.loads(capsys.readouterr().out)) == [
        ("number-not-from-source", "$420,000")]


# mutants SC177, SC178
def test_a_numbers_check_keeps_to_its_section_and_logs_under_the_skill_named(tmp_path):
    text, data = numbers_run(tmp_path)
    code = selfcheck_cli(tmp_path, "numbers", text, "--skill", "decision-tree",
                         "--against", data, "--section", "Results", log=True)
    assert code == 0
    logged = learn.read_events(tmp_path / "events.jsonl")
    assert [(e["skill"], e["check"], e["result"]) for e in logged] == [
        ("decision-tree", "selfcheck:numbers", "pass")]


# mutant SC140
def test_a_cost_report_with_no_saved_output_beside_it_is_an_error_not_a_pass(tmp_path, capsys):
    text = write(tmp_path / "run" / "cost-roi.md", FIRST + "No figures yet.\n")
    assert selfcheck_cli(tmp_path, "cost", str(text)) == 1
    assert "no saved script output beside" in capsys.readouterr().err


# mutant SC157
def test_the_red_flag_file_named_on_the_command_line_is_read(tmp_path, capsys):
    text, _, _ = cost_folder(tmp_path / "run",
                             FIRST + "Cost at P50 is $500,000 and at P80 $600,000.\n")
    flags = write(tmp_path / "other" / "flags.json", json.dumps(
        [{"flag": "missing_recurring_costs", "evidence": "EXAMPLE", "fix": "EXAMPLE"}]))
    assert selfcheck_cli(tmp_path, "cost", str(text)) == 0
    capsys.readouterr()
    assert selfcheck_cli(tmp_path, "cost", str(text), "--flags", str(flags)) == 2
    assert "[red-flag-missing] missing_recurring_costs" in capsys.readouterr().out


# mutants SC142, SC143
def test_the_decision_record_and_the_fast_switch_reach_the_fact_check(tmp_path):
    path = save_run(tmp_path / "run", [verdict()])
    record = decision_record(tmp_path, [{"id": "C1", "type": "regulatory", "text": "EXAMPLE",
                                         "high_stakes": True}])
    assert selfcheck_cli(tmp_path, "factcheck", str(path)) == 0
    assert selfcheck_cli(tmp_path, "factcheck", str(path), "--decision", str(record)) == 2
    assert selfcheck_cli(tmp_path, "factcheck", str(path), "--decision", str(record),
                         "--fast") == 0


# mutant SC181
def test_the_fetched_folder_named_on_the_command_line_is_read(tmp_path):
    write(tmp_path / "elsewhere" / "src-a.txt", PAGE)
    path = save_run(tmp_path / "run", [verdict()], pages={}, fetched=tmp_path / "elsewhere")
    assert selfcheck_cli(tmp_path, "factcheck", str(path)) == 2              # no saved pages
    assert selfcheck_cli(tmp_path, "factcheck", str(path), "--fetched",
                         str(tmp_path / "elsewhere")) == 0


# mutant SC145
def test_a_decision_report_may_use_figures_from_results_saved_beside_it(tmp_path):
    text, _ = decision_files(tmp_path / "run", CLEAR,
                             FIRST + CLEAR_TEXT + "Labour is $185,000 a year.\n")
    write(tmp_path / "run" / "engine.json", json.dumps({"labour": 185000}))
    assert selfcheck_cli(tmp_path, "decision", str(text)) == 0


# mutant SC147
def test_the_fact_check_beside_a_decision_report_is_read_without_being_named(tmp_path, capsys):
    text, _ = decision_files(tmp_path / "run", CLEAR, FIRST + CLEAR_TEXT)
    write(tmp_path / "run" / "factcheck.json", json.dumps(report(no_evidence("C1"))))
    assert selfcheck_cli(tmp_path, "decision", str(text)) == 2
    assert "[failed-claim-not-carried] claim C1" in capsys.readouterr().out


# mutants SC182, SC183
def test_the_decision_result_is_the_named_file_and_a_missing_one_is_an_error(tmp_path, capsys):
    text, result = decision_files(tmp_path / "run", CLEAR, FIRST + CLEAR_TEXT)
    moved = tmp_path / "other" / "result.json"
    moved.parent.mkdir()
    result.rename(moved)
    assert selfcheck_cli(tmp_path, "decision", str(text)) == 1
    assert capsys.readouterr().err == f"error: not found: {tmp_path / 'run' / 'decision.json'}\n"
    assert selfcheck_cli(tmp_path, "decision", str(text), "--result", str(moved)) == 0


# mutant SC179
def test_the_patch_named_on_the_command_line_is_checked(tmp_path, capsys):
    digest = write(tmp_path / "run" / "digest.md", DIGEST)
    none = feeds(tmp_path, [])
    assert selfcheck_cli(tmp_path, "digest", str(digest), "--feeds", str(none)) == 0
    capsys.readouterr()
    code = selfcheck_cli(tmp_path, "digest", str(digest), "--feeds", str(none),
                         "--patch", str(tmp_path / "absent.patch"))
    assert code == 2
    assert "[patch-missing]" in capsys.readouterr().out


# mutant SC180
def test_the_feed_list_named_on_the_command_line_is_read(tmp_path):
    digest = write(tmp_path / "run" / "digest.md", DIGEST.replace(
        "https://example.gov/a/0021", "https://feeds-only.example.org/item"))
    listed = feeds(tmp_path, ["feeds-only.example.org"])
    assert selfcheck_cli(tmp_path, "digest", str(digest), "--feeds", str(listed)) == 0


# ================================================================ scripts/learn.py
# ---------------------------------------------------------------- lessons


# mutant LN11
def test_a_proposed_tightening_lesson_is_listed_as_waiting_and_not_in_force():
    text = learn.brief("fact-check", book(lesson()))
    assert text.splitlines()[0] == "Lessons for fact-check: 0 in force, 1 waiting for the user."
    assert "IN FORCE. Apply" not in text and "L-001" in text.split("NOT IN FORCE")[1]
    signed = learn.brief("fact-check", book(
        lesson(status="approved", approved_by="Jane Doe", approved_on=TODAY)))
    assert signed.splitlines()[0] == "Lessons for fact-check: 1 in force, 0 waiting for the user."
    assert "NOT IN FORCE" not in signed


# mutant LN12
def test_the_brief_says_whether_each_lesson_is_approved_or_only_proposed():
    text = learn.brief("fact-check", book(
        lesson(),
        lesson(id="L-002", effect="change", status="approved", approved_by="Jane Doe",
               approved_on=TODAY, rule="Second rule.")))
    in_force, waiting = text.split("NOT IN FORCE")
    assert "- L-001 (tighten): Quote one unbroken passage from the saved text." in waiting
    assert "- L-002 (approved): Second rule." in in_force


# mutants LN14, LN14c, LN14d, LN14e, LN14f, LN14g
@pytest.mark.parametrize("name", [
    "Claude", "the assistant", "AI", "an agent", "the model", "a bot", "LLM",
    "the fact-check skill", "a script"])
def test_a_name_that_describes_the_assistant_or_a_tool_is_not_a_person(name):
    assert learn.is_person(name) is False


# mutant LN16
@pytest.mark.parametrize("name", ["Jane Doe", "Kai Nakamura", "Abbot", "Aidan Scriptor"])
def test_a_persons_name_that_contains_one_of_those_words_is_still_a_person(name):
    assert learn.is_person(name) is True


# mutant LN18
def test_a_blank_approver_is_refused_for_being_blank():
    with pytest.raises(ValueError, match="an approver name is required"):
        learn.set_status(book(lesson()), "L-001", "approved", "   ", TODAY)


# mutants LN20, LN92
def test_retiring_a_lesson_records_the_reason_and_the_trimmed_name():
    retired = learn.set_status(book(lesson()), "L-001", "retired", "  Jane Doe  ", TODAY,
                               reason="Superseded by L-002.")
    assert retired.status == "retired"
    assert retired.approved_by == "Jane Doe"
    assert retired.approved_on == TODAY
    assert retired.note == "Superseded by L-002."


# mutant LN85
def test_the_retire_command_retires_and_does_not_approve(tmp_path, monkeypatch):
    from scripts import approver
    monkeypatch.setattr(approver, "confirm_by_person", lambda action, target: f"{action} {target}")
    path = tmp_path / "lessons.yaml"
    save_lessons(book(lesson()), path)
    assert learn.main(["--lessons", str(path), "retire", "L-001", "--approved-by", "Jane Doe"]) == 0
    saved = load_lessons(path).lessons[0]
    assert saved.status == "retired"
    assert saved.in_force is False


# mutant LN108
def test_the_log_command_writes_to_the_event_log_it_is_given(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)          # so a default path could never reach the project
    log = tmp_path / "given" / "events.jsonl"
    code = learn.main(["--events", str(log), "log", "--skill", "fact-check", "--check", "fetch",
                       "--result", "fail", "--detail", "example.gov timed out"])
    assert code == 0
    assert [(e["check"], e["result"], e["detail"]) for e in learn.read_events(log)] == [
        ("fetch", "fail", "example.gov timed out")]
    assert not (tmp_path / "reports").exists()


# mutant LN100
def test_a_blank_line_in_the_event_log_is_skipped(tmp_path):
    log = tmp_path / "events.jsonl"
    learn.log_event("fact-check", "fetch", "fail", path=log)
    with log.open("a") as handle:
        handle.write("\n   \n")
    learn.log_event("fact-check", "recheck", "pass", path=log)
    assert [e["check"] for e in learn.read_events(log)] == ["fetch", "recheck"]


# ---------------------------------------------------------------- version and history


def fingerprint_after(root: Path, relative: str, text: str) -> str:
    write(root / relative, text)
    return learn.fingerprint(root)


# mutants LN22b, LN22c, LN22d, LN23, LN23b, LN23c, LN24
@pytest.mark.parametrize("relative", [
    "skills/x/SKILL.md", "agents/verifier.md", "commands/check.md", "references/method.md",
    "references/lessons.yaml", "scripts/engine.py", "scripts/rates.yaml", "schemas/model.py"])
def test_a_change_to_any_file_that_decides_behaviour_changes_the_version(tmp_path, relative):
    before = fingerprint_after(tmp_path, relative, "one")
    assert fingerprint_after(tmp_path, relative, "two") != before


# mutant LN25
def test_renaming_a_file_changes_the_version(tmp_path):
    first = fingerprint_after(tmp_path / "a", "agents/verifier.md", "same text")
    second = fingerprint_after(tmp_path / "b", "agents/checker.md", "same text")
    assert first != second


def run_entry(cases: dict[str, str], **changes) -> dict:
    """One line of eval history, written out by hand."""
    base = {"recorded_at": "2026-12-05T00:00:00Z", "run_date": "2026-12-05",
            "fingerprint": "aaaaaaaaaaaa", "lessons_in_force": 0,
            "traps": {"passed": 0, "counted": 0, "blocked": 0},
            "overall": {"passed": 0, "counted": len(cases), "blocked": 0},
            "targets_met": False, "cases": cases}
    base.update(changes)
    return base


# mutant LN28
def test_history_counts_only_the_lessons_in_force(tmp_path):
    lessons = book(
        lesson(status="approved", approved_by="Jane Doe", approved_on=TODAY),  # in force
        lesson(id="L-002", effect="change"),                                   # waits for the user
        lesson(id="L-004"),                                                    # a tightening waits too
        lesson(id="L-003", status="retired", approved_by="Jane Doe", approved_on=TODAY))
    result = {"run_date": "2026-12-05", "rows": [{"id": 1, "status": "pass"}],
              "traps": {"passed": 0, "counted": 0, "blocked": 0},
              "overall": {"passed": 1, "counted": 1, "blocked": 0}, "targets_met": True}
    assert learn.history_entry(result, root=tmp_path, book=lessons)["lessons_in_force"] == 1


# mutant LN30
def test_the_newest_run_is_compared_with_the_run_before_it_not_the_first(tmp_path):
    history = [run_entry({"1": "pass"}), run_entry({"1": "fail"}), run_entry({"1": "fail"})]
    found = learn.trend(history)
    assert found["regressions"] == []
    assert found["still_failing"] == ["1"]
    log = tmp_path / "history.jsonl"
    for item in history:
        learn.append_history(item, log)
    assert learn.main(["--history", str(log), "trend"]) == 0


# mutant LN31
def test_cases_are_listed_in_numeric_order():
    found = learn.trend([run_entry({"10": "fail", "2": "fail"}),
                         run_entry({"10": "fail", "2": "fail"})])
    assert found["still_failing"] == ["2", "10"]


# mutants LN32, LN38
def test_a_case_with_no_earlier_result_that_fails_is_listed_as_failing():
    first_run = learn.trend([run_entry({"1": "fail", "2": "pass"})])
    assert first_run["still_failing"] == ["1"]
    assert first_run["new_cases"] == []                  # nothing to be new against
    added = learn.trend([run_entry({"1": "pass"}), run_entry({"1": "pass", "5": "fail"})])
    assert added["new_cases"] == ["5"]
    assert added["still_failing"] == ["5"]


# mutant LN36
def test_a_case_that_passed_before_and_passes_now_is_not_called_fixed():
    found = learn.trend([run_entry({"1": "pass", "2": "fail"}),
                         run_entry({"1": "pass", "2": "pass"})])
    assert found["fixed"] == ["2"]


# mutant LN39
def test_the_trend_says_when_the_targets_were_not_met():
    missed = learn.render_trend(learn.trend([run_entry({"1": "fail"})]))
    assert "targets NOT met." in missed
    met = learn.render_trend(learn.trend([run_entry({"1": "pass"}, targets_met=True)]))
    assert "targets met." in met


# ---------------------------------------------------------------- calibration


def first_row(outcomes: list) -> dict:
    return learn.calibration(outcomes)["rows"][0]


# mutants LN45, LN48
def test_an_actual_exactly_on_the_p80_or_the_p50_counts_as_at_or_under_it():
    row = first_row([outcome(actual=130.0), outcome(actual=100.0), outcome(actual=131.0)])
    assert row["at_or_under_p80"] == 2
    assert row["at_or_under_p50"] == 1


# mutant LN06
def test_four_outcomes_are_too_few_to_judge_and_five_are_enough():
    assert first_row([outcome()] * 4)["enough"] is False
    assert first_row([outcome()] * 5)["enough"] is True


# mutant LN50
def test_enough_outcomes_is_judged_for_each_metric_on_its_own():
    rows = learn.calibration([outcome()] * 3 + [outcome(metric="npv")] * 3)["rows"]
    assert [(row["metric"], row["n"], row["enough"]) for row in rows] == [
        ("npv", 3, False), ("total_cost", 3, False)]


# mutant LN53
def test_six_of_eight_within_the_p80_is_reported_as_ranges_too_narrow():
    text = learn.render_calibration(learn.calibration(
        [outcome()] * 6 + [outcome(actual=150.0)] * 2))
    assert "6 of 8 came in at or under the P80" in text
    assert "Fewer than 80% landed within the P80" in text


# mutant LN54
def test_four_of_five_within_the_p80_is_not_reported_as_too_narrow():
    text = learn.render_calibration(learn.calibration(
        [outcome()] * 4 + [outcome(actual=150.0)]))
    assert "4 of 5 came in at or under the P80" in text
    assert "too narrow" not in text


# mutant LN96
def test_an_outcome_forecast_without_a_p80_is_left_out_of_the_p80_count():
    row = first_row([outcome(forecast_p80=None), outcome()])
    assert (row["n"], row["p80_n"], row["at_or_under_p80"]) == (2, 1, 1)


# mutant LN97
def test_a_forecast_of_zero_gives_no_percentage_error_instead_of_dividing_by_it():
    row = first_row([outcome(forecast_p50=0.0, forecast_p80=None)])
    assert row["mean_error"] is None
    assert row["mean_abs_error"] is None


# ---------------------------------------------------------------- review


def event(check: str, result: str = "fail", run: str = "run-a", day: int = 1, **extra) -> dict:
    base = {"ts": f"2026-12-0{day}T00:00:00Z", "skill": "fact-check", "check": check,
            "result": result, "count": 1, "run": run, "detail": "claim C1",
            "run_kind": "production"}     # review counts only production events
    base.update(extra)
    return base


def review(events: list[dict], lessons: LessonBook | None = None,
           history: list[dict] | None = None, root: Path | None = None) -> dict:
    return learn.review(events, lessons or book(), history or [], [],
                        **({"root": root} if root else {}))


# mutant LN64
def test_two_problems_logged_in_one_run_are_one_run_not_a_repeat():
    found = review([event("host-not-in-registry", day=1), event("host-not-in-registry", day=2)])
    assert found["candidates"] == []
    assert [(row["check"], row["runs"], row["times"]) for row in found["known"]] == [
        ("host-not-in-registry", 1, 2)]


# mutants LN63, LN68
def test_a_problem_counted_three_times_in_one_run_is_three_times_but_not_a_repeat():
    found = review([event("host-not-in-registry", count=3)])
    assert found["candidates"] == []
    assert [(row["times"], row["runs"]) for row in found["known"]] == [(3, 1)]


# mutant LN65
def test_the_detail_shown_for_a_problem_is_the_newest_one():
    found = review([event("tier-mismatch", run="run-a", day=1, detail="older"),
                    event("tier-mismatch", run="run-b", day=2, detail="newer")])
    assert [(row["last"], row["detail"]) for row in found["candidates"]] == [
        ("2026-12-02T00:00:00Z", "newer")]


# mutant LN98
def test_corrections_from_the_user_are_counted():
    found = review([event("correction:C1", result="corrected")])
    assert [(row["check"], row["corrected"]) for row in found["candidates"]] == [
        ("correction:C1", 1)]


# mutant LN60
def test_a_retired_lesson_no_longer_answers_the_problems_it_named():
    retired = lesson(status="retired", approved_by="Jane Doe", approved_on=TODAY,
                     guard={"kind": "none"}, checks=["tier-mismatch"])
    repeats = [event("tier-mismatch", run="run-a"), event("tier-mismatch", run="run-b", day=2)]
    assert [row["check"] for row in review(repeats, book(retired))["candidates"]] == [
        "tier-mismatch"]
    live = lesson(guard={"kind": "none"}, checks=["tier-mismatch"])
    assert review(repeats, book(live))["candidates"] == []


# mutants LN04, LN69, LN70
def test_a_source_is_called_unreliable_at_three_failed_fetches_not_before():
    def fetch(result: str, count: int = 1) -> dict:
        return event("fetch", result=result, count=count, detail="example.gov timed out")
    assert review([fetch("fail"), fetch("fail")])["unreliable_sources"] == {}            # LN04
    assert review([fetch("pass")] * 3)["unreliable_sources"] == {}                        # LN69
    assert review([fetch("fail", count=3)])["unreliable_sources"] == {"example.gov": 3}   # LN70


# mutants LN72, LN74
def test_the_review_lists_live_lessons_and_asks_the_user_only_about_the_proposed_ones():
    found = review([], book(
        lesson(status="retired", approved_by="Jane Doe", approved_on=TODAY),
        lesson(id="L-002", status="approved", approved_by="Jane Doe", approved_on=TODAY),
        lesson(id="L-003")))
    assert [item["id"] for item in found["lessons"]] == ["L-002", "L-003"]
    assert found["waiting_for_user"] == ["L-003"]


# mutant LN57
def test_a_lessons_guard_is_read_from_the_newest_eval_run():
    guarded = book(lesson(guard={"kind": "eval-case", "ref": "5"}))
    recovered = review([], guarded, [run_entry({"5": "fail"}), run_entry({"5": "pass"})])
    assert recovered["lessons"][0]["guard"] == "eval case 5: pass"
    assert recovered["broken_guards"] == []
    broke = review([], guarded, [run_entry({"5": "pass"}), run_entry({"5": "fail"})])
    assert broke["broken_guards"] == ["L-001"]


# mutants LN102, LN103
def test_a_guard_case_that_has_not_run_is_said_not_to_have_run():
    guarded = book(lesson(guard={"kind": "eval-case", "ref": "9"}))
    assert review([], guarded, [])["lessons"][0]["guard"] == "eval case 9: no run recorded"
    absent = review([], guarded, [run_entry({"1": "pass"})])
    assert absent["lessons"][0]["guard"] == "eval case 9: not in the newest run"


# mutant LN104
def test_a_guard_test_whose_file_is_gone_is_a_broken_guard(tmp_path):
    guarded = book(lesson(guard={"kind": "test", "ref": "tests/absent.py::test_x"}))
    found = review([], guarded, root=tmp_path)
    assert found["lessons"][0]["guard"] == "test tests/absent.py::test_x: FILE MISSING"
    assert found["broken_guards"] == ["L-001"]


# mutants LN78, LN79, LN80b
def test_the_review_puts_each_thing_the_user_must_act_on_in_its_last_section():
    found = review([], book(lesson(guard={"kind": "none"})),
                   [run_entry({"1": "pass"}), run_entry({"1": "fail"})])
    asks = learn.render_review(found, TODAY).split("## For the user\n\n")[1]
    assert asks == ("1. Approve or retire: L-001.\n"
                    "2. No guard yet (add an eval case or a test): L-001.\n"
                    "3. Eval regressions: cases 1.\n")


# mutant LN106
def test_review_as_json_prints_the_result_and_writes_no_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)          # so a default path could never reach the project
    code = learn.main(["--lessons", str(tmp_path / "lessons.yaml"),
                       "--events", str(tmp_path / "events.jsonl"),
                       "--history", str(tmp_path / "history.jsonl"),
                       "review", "--reports", str(tmp_path), "--json"])
    assert code == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["events"] == 0 and printed["candidates"] == []
    assert list(tmp_path.iterdir()) == []
