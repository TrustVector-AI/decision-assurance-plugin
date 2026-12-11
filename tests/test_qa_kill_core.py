"""Tests that close gaps found by mutation testing (QA review, 2026-12-05).

Each test names what would go wrong if the line it guards were changed. The comment
above each test gives the id of the mutation it kills. Expected values are written by
hand, not computed by the code under test.

Covers schemas/verdict.py, registry.py, validate.py, common.py and
scripts/eval_score.py, registry_check.py.
"""

import datetime
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas import validate
from schemas.common import Assumption
from schemas.registry import SourceRegistry, load_registry
from schemas.verdict import Verdict, VerdictLabel
from scripts import eval_score
from scripts import registry_check as rc

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
RUN_DATE = datetime.date(2026, 12, 5)
UTC = datetime.timezone.utc
PAGE = "Consolidated Rules for 2026.\n\n  Providers must submit   by the stated date."
QUOTE = "Providers must submit by the stated date."


def evidence(**overrides) -> dict:
    data = {
        "claim_id": "C1", "verdict": "Supported", "tier": "T2", "source_id": "example-source",
        "url": "https://example.gov/page",
        "quote": "EXAMPLE governing text of fewer than twenty-five words.",
        "source_version": "EXAMPLE version label", "retrieved_at": "2026-12-05T10:00:00Z",
        "rationale": "EXAMPLE rationale.",
    }
    data.update(overrides)
    return data


def rejected(data: dict) -> str:
    with pytest.raises(ValidationError) as caught:
        Verdict.model_validate(data)
    return str(caught.value)


def entry(**overrides) -> dict:
    data = {
        "id": "src-a", "title": "EXAMPLE source", "tier": "T2", "url": "https://example.gov/a",
        "topics": ["example"], "doc_version": "EXAMPLE v1", "last_verified": "2026-12-05",
        "content_hash": rc.content_hash(PAGE), "pinned_quotes": [QUOTE],
    }
    data.update(overrides)
    return data


def registry(*entries: dict, **extra) -> SourceRegistry:
    return SourceRegistry.model_validate(
        {"generated": "2026-12-05", "entries": list(entries) or [entry()], **extra})


def unvalidated_verdict(**fields) -> Verdict:
    """A verdict built without the schema's checks, as the scorer's own checks must
    still catch what the schema would."""
    base = dict(
        claim_id="E1", verdict=VerdictLabel.CONTRADICTED, tier="T3", source_id="src-a",
        url="https://example.gov/a", quote="EXAMPLE quote", source_version="EXAMPLE v1",
        retrieved_at=datetime.datetime(2026, 12, 5, 15, 0, tzinfo=UTC),
        rationale="EXAMPLE rationale", rechecked=False, recheck_agrees=None)
    base.update(fields)
    return Verdict.model_construct(**base)


def eval_case(case_id: int) -> dict:
    return next(c for c in eval_score.load_cases()["cases"] if c["id"] == case_id)


def scored(tmp_path: Path, cases: list[dict], verdicts: list[dict]) -> dict:
    """Score a run folder against a small case file written for the test."""
    spec = {"version": 1, "answer_key_confirmed_on": "2026-12-05",
            "targets": {"traps": 1.0, "overall": 0.9}, "cases": cases}
    cases_path = tmp_path / "cases.yaml"
    cases_path.write_text(yaml.safe_dump(spec))
    run = tmp_path / "run"
    run.mkdir()
    (run / "factcheck.json").write_text(json.dumps(
        {"decision_id": "evals", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
         "verdicts": verdicts}))
    return eval_score.score(run, RUN_DATE, cases_path)


def fail_closed_case(case_id: int, trap: bool = False) -> dict:
    return {"id": case_id, "kind": "fail-closed", "trap": trap, "input": "EXAMPLE",
            "claims": ["EXAMPLE claim"], "expected": {"every_verdict": "Unverifiable"}}


def no_evidence(claim_id: str, label: str = "Unverifiable") -> dict:
    return {"claim_id": claim_id, "verdict": label, "rationale": "EXAMPLE rationale"}


# ---------------------------------------------------------------- schemas/verdict.py


# mutant V13
def test_a_verdict_cannot_rest_on_a_page_that_is_not_http():
    assert "url must be http(s)" in rejected(evidence(url="ftp://example.gov/page"))


# mutant V17
def test_a_recheck_that_does_not_say_whether_it_agreed_is_rejected():
    assert "rechecked is true but recheck_agrees is unset" in rejected(evidence(rechecked=True))


# mutant V19
def test_a_26_word_quote_split_over_lines_is_still_over_the_limit():
    assert "quote has 26 words, limit is 25" in rejected(
        evidence(quote="\n".join(["word"] * 26)))


# mutant VN07
def test_words_joined_by_a_full_width_slash_are_counted_separately():
    # U+FF0F is a slash to a reader; 26 words joined by it are 26 words.
    assert "quote has 26 words, limit is 25" in rejected(
        evidence(quote="\uff0f".join(["word"] * 26)))


# mutant VN09
def test_words_joined_by_a_table_pipe_are_counted_separately():
    assert "quote has 26 words, limit is 25" in rejected(
        evidence(quote="|".join(["word"] * 26)))


# ---------------------------------------------------------------- schemas/registry.py


# mutant R03
def test_a_pinned_quote_of_exactly_25_words_is_accepted():
    assert registry(entry(pinned_quotes=[" ".join(["word"] * 25)])).entries[0].id == "src-a"
    with pytest.raises(ValidationError, match="pinned quote has 26 words"):
        registry(entry(pinned_quotes=[" ".join(["word"] * 26)]))


# mutant R06
def test_a_readable_entry_with_no_verification_date_is_rejected():
    with pytest.raises(ValidationError, match="a readable entry needs last_verified"):
        registry(entry(last_verified=None))


# mutant R08
def test_two_registry_entries_with_one_id_are_rejected():
    with pytest.raises(ValidationError, match="duplicate registry entry id: src-a"):
        registry(entry(), entry(url="https://example.gov/b"))


# mutant RN01
def test_two_deadlines_with_one_id_are_rejected():
    deadline = {"id": "d-1", "date": "2027-01-01", "description": "EXAMPLE", "source": "src-a"}
    with pytest.raises(ValidationError, match="duplicate deadline id: d-1"):
        registry(entry(), deadlines=[deadline, dict(deadline, date="2027-02-01")])


# ---------------------------------------------------------------- schemas/validate.py


# mutant VA3
def test_a_file_that_is_missing_or_not_json_is_reported_invalid_not_valid(tmp_path, capsys):
    missing = tmp_path / "missing.json"
    found = validate.problems("factcheck", missing)
    assert len(found) == 1 and "No such file" in found[0]
    assert validate.main(["factcheck", str(missing)]) == 1
    damaged = tmp_path / "damaged.json"
    damaged.write_text("{not json")
    assert validate.main(["factcheck", str(damaged)]) == 1
    assert "valid factcheck" not in capsys.readouterr().out


# ---------------------------------------------------------------- schemas/common.py


# mutant CM2
def test_an_assumption_whose_range_is_upside_down_is_rejected():
    with pytest.raises(ValidationError, match="range low 5.0 > high 1.0"):
        Assumption.model_validate({"id": "A1", "text": "EXAMPLE", "owner": "Jane Doe",
                                   "basis": "EXAMPLE", "range": [5, 1],
                                   "who_can_confirm": "Jane Doe"})


# ---------------------------------------------------------------- scripts/eval_score.py


# mutant S01
def test_the_scorer_itself_holds_a_quote_to_25_words():
    assert eval_score.quote_ok(unvalidated_verdict(quote=" ".join(["word"] * 25))) is True
    assert eval_score.quote_ok(unvalidated_verdict(quote=" ".join(["word"] * 26))) is False


# mutant S04
def test_a_verdict_with_no_retrieval_time_was_not_fetched_in_this_run():
    assert eval_score.retrieved_on(unvalidated_verdict(retrieved_at=None), RUN_DATE) is False


# mutant S16
def test_an_over_long_quote_fails_the_case_even_when_the_label_is_right():
    case = {"id": 1, "kind": "fact-check", "claim_type": "process",
            "expected": {"verdict": "Contradicted"}}
    long_quote = unvalidated_verdict(quote=" ".join(["word"] * 26))
    row = eval_score.score_fact_check(case, {"E1": long_quote}, RUN_DATE, None)
    assert row["verdict_match"] is True
    assert row["status"] == "fail"
    assert row["detail"] == ["quote missing or over 25 words"]


# mutant S08
def test_a_run_in_which_every_case_was_blocked_does_not_meet_the_targets(tmp_path):
    blocked = {"id": 1, "kind": "fact-check", "trap": True, "claim": "EXAMPLE claim",
               "claim_type": "process", "if_source_unreachable": "blocked",
               "expected": {"verdict": "Contradicted"}}
    unreachable = {**no_evidence("E1"), "fetch_failures": [
        {"url": "https://example.gov/EXAMPLE", "failure": "refused"}]}
    result = scored(tmp_path, [blocked], [unreachable])
    assert result["overall"] == {"passed": 0, "counted": 0, "blocked": 1, "rate": 0.0}
    assert result["traps"] == {"passed": 0, "counted": 0, "blocked": 1, "rate": 0.0}
    assert result["targets_met"] is False


# mutant S12
def test_nine_of_ten_with_every_trap_passed_meets_the_90_percent_target(tmp_path):
    cases = [fail_closed_case(n, trap=(n == 1)) for n in range(1, 11)]
    verdicts = [no_evidence(f"E{n}-1") for n in range(1, 11) if n != 7]
    verdicts.append(no_evidence("E7-1", "Assumption-owned"))     # the one miss, not a trap
    result = scored(tmp_path, cases, verdicts)
    assert result["traps"] == {"passed": 1, "counted": 1, "blocked": 0, "rate": 1.0}
    assert result["overall"] == {"passed": 9, "counted": 10, "blocked": 0, "rate": 0.9}
    assert result["targets_met"] is True


# mutant S27
def test_a_validation_case_fails_when_the_run_stops_for_some_other_reason():
    case = {**eval_case(13), "expected": {"stops": True, "message": "some other reason"}}
    row = eval_score.score_validation(case, EVALS)
    assert row["got"] == "run stopped"
    assert row["status"] == "fail"
    assert row["detail"] == ["stopped, but not for 'some other reason'"]


# mutant S31
def test_an_ism_case_fails_when_the_irap_scope_flag_is_not_the_expected_one():
    case = eval_case(17)
    case = {**case, "expected": {**case["expected"], "irap_scope_flag": False}}
    row = eval_score.score_ism_diff(case, EVALS)
    assert row["status"] == "fail"
    assert row["detail"] == ["IRAP scope flag missing"]


# mutant S32
def test_a_rules_case_fails_when_the_diff_moved_the_pin(monkeypatch):
    from scripts import watch_common
    monkeypatch.setattr(watch_common, "pinned",
                        lambda kind, path=None: {"release": "CR99.v02"})
    row = eval_score.score_rules_diff(eval_case(16), EVALS)
    assert row["status"] == "fail"
    assert row["detail"] == ["the pin moved to CR99.v02"]


# mutant S38
def test_a_red_flag_case_fails_when_the_missing_cost_element_is_not_named():
    case = eval_case(12)
    case = {**case, "expected": {**case["expected"], "missing_wbs": "hosting_delta"}}
    row = eval_score.score_red_flag(case, EVALS, load_registry())
    assert row["got"] == "red flag raised"
    assert row["status"] == "fail"
    assert row["detail"] == ["hosting_delta not reported as a missing cost element"]


# ---------------------------------------------------------------- scripts/registry_check.py


# mutant G02
def test_a_ligature_or_full_width_character_does_not_move_the_hash():
    assert rc.normalize("\ufb01nal\u3000rule \uff11") == "final rule 1"
    assert rc.content_hash("\ufb01nal rule") == rc.content_hash("final rule")


# mutant G11
def test_text_for_an_entry_that_was_unreadable_is_sent_for_review(tmp_path):
    restricted = registry(entry(access="restricted", content_hash=None, pinned_quotes=[]))
    result = rc.check(restricted, {"src-a": PAGE})[0]
    assert result.status == "new-text"
    assert result.needs_review is True


# mutant G12
def test_text_for_an_id_the_registry_does_not_know_is_sent_for_review():
    results = rc.check(registry(), {"src-a": PAGE, "src-z": "EXAMPLE text"})
    assert [(r.id, r.status, r.needs_review) for r in results] == [
        ("src-a", "unchanged", False), ("src-z", "unknown-id", True)]


# mutant G14
def test_a_pinned_quote_is_found_whatever_its_own_line_breaks_and_spacing():
    assert rc.missing_quotes(["Providers must  submit\nby the stated date."], PAGE) == []
    assert rc.missing_quotes(["Providers may submit"], PAGE) == ["Providers may submit"]
