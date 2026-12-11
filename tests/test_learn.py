"""The learning loop: lessons, events, eval history, calibration, review."""

import datetime
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas.learning import (
    DEFAULT_LESSONS,
    Guard,
    Lesson,
    LessonBook,
    Outcome,
    load_lessons,
    save_lessons,
)
from scripts import learn

TODAY = datetime.date(2026, 12, 5)


def lesson(**changes) -> dict:
    base = dict(
        id="L-001", recorded_on=TODAY, skills=["fact-check"],
        observed="A quote was copied across a column break.",
        evidence="evals/results/2026-12-05.md, case 3",
        cause="PDF text extraction interleaves two columns.",
        rule="Quote one unbroken passage from the saved text.",
        effect="tighten", guard={"kind": "selfcheck", "ref": "quote-not-in-saved-page"},
    )
    base.update(changes)
    return base


def book(*items: dict) -> LessonBook:
    return LessonBook.model_validate({"lessons": list(items)})


# ---------------------------------------------------------------- lessons


def test_a_proposed_tightening_lesson_waits_for_approval_like_any_other():
    assert Lesson.model_validate(lesson()).in_force is False
    approved = Lesson.model_validate(lesson(status="approved", approved_by="Jane Doe", approved_on=TODAY))
    assert approved.in_force is True


def test_a_proposed_change_to_the_method_waits_for_approval():
    proposed = Lesson.model_validate(lesson(effect="change"))
    assert proposed.in_force is False
    approved = Lesson.model_validate(
        lesson(effect="change", status="approved", approved_by="Jane Doe", approved_on=TODAY))
    assert approved.in_force is True


def test_a_retired_lesson_is_never_in_force():
    retired = Lesson.model_validate(
        lesson(status="retired", approved_by="Jane Doe", approved_on=TODAY))
    assert retired.in_force is False


def test_approved_needs_a_name_and_a_date():
    with pytest.raises(ValidationError, match="approved needs"):
        Lesson.model_validate(lesson(status="approved"))


def test_a_proposed_lesson_cannot_carry_an_approval():
    with pytest.raises(ValidationError, match="carries no approval"):
        Lesson.model_validate(lesson(approved_by="Jane Doe", approved_on=TODAY))


def test_guard_needs_a_reference_unless_there_is_none():
    with pytest.raises(ValidationError, match="needs a ref"):
        Guard(kind="eval-case")
    with pytest.raises(ValidationError, match="takes no ref"):
        Guard(kind="none", ref="5")
    assert Guard(kind="none").ref is None


def test_lesson_ids_are_unique_and_sequential():
    with pytest.raises(ValidationError, match="duplicate lesson"):
        book(lesson(), lesson())
    assert book().next_id() == "L-001"
    assert book(lesson(id="L-007")).next_id() == "L-008"


def test_brief_separates_what_is_in_force_from_what_waits():
    signed = dict(status="approved", approved_by="Jane Doe", approved_on=TODAY)
    text = learn.brief("fact-check", book(
        lesson(**signed),
        lesson(id="L-002", effect="change", rule="Treat Outdated and Contradicted as agreeing."),
        lesson(id="L-003", skills=["cost-roi-verify"], rule="Not for this skill."),
        lesson(id="L-004", skills=["all"], rule="Applies everywhere.", **signed),
        lesson(id="L-005", rule="A proposed tightening waits too."),
    ))
    in_force, waiting = text.split("NOT IN FORCE")
    assert "L-001" in in_force and "L-004" in in_force
    assert "L-002" in waiting and "L-002" not in in_force
    assert "L-005" in waiting and "L-005" not in in_force
    assert "L-003" not in text
    assert "never relaxes a guardrail" in text


def test_brief_with_no_lessons_says_so():
    assert "None recorded yet." in learn.brief("decision-tree", book())


@pytest.fixture
def person_confirms(monkeypatch):
    """Stand in for the person at the terminal who types the confirmation phrase."""
    from scripts import approver
    monkeypatch.setattr(approver, "confirm_by_person", lambda action, target: f"{action} {target}")


def test_propose_then_approve_round_trip(tmp_path, person_confirms):
    path = tmp_path / "lessons.yaml"
    args = ["--lessons", str(path), "propose", "--skill", "fact-check", "--observed", "o",
            "--evidence", "e", "--cause", "c", "--rule", "r", "--effect", "change",
            "--guard-kind", "eval-case", "--guard-ref", "5"]
    assert learn.main(args) == 0
    saved = load_lessons(path)
    assert saved.lessons[0].id == "L-001" and saved.lessons[0].status == "proposed"
    assert saved.lessons[0].in_force is False

    assert learn.main(["--lessons", str(path), "approve", "L-001", "--approved-by", "Jane Doe"]) == 0
    approved = load_lessons(path).lessons[0]
    assert approved.status == "approved" and approved.approved_by == "Jane Doe"
    assert approved.in_force is True


def test_approve_refuses_a_blank_name_and_an_unknown_lesson(tmp_path, person_confirms):
    path = tmp_path / "lessons.yaml"
    save_lessons(book(lesson()), path)
    assert learn.main(["--lessons", str(path), "approve", "L-001", "--approved-by", " "]) == 1
    assert learn.main(["--lessons", str(path), "approve", "L-009", "--approved-by", "Jane Doe"]) == 1
    assert load_lessons(path).lessons[0].status == "proposed"


def test_no_command_approves_without_being_told_who():
    with pytest.raises(SystemExit):
        learn.main(["approve", "L-001"])


def test_the_shipped_lessons_file_is_valid_and_empty():
    saved = load_lessons(DEFAULT_LESSONS)
    assert saved.lessons == [], "the plugin ships with no lessons; each user builds their own"
    for item in saved.lessons:
        if item.status == "approved":
            assert item.approved_by and item.approved_on
    text = Path(DEFAULT_LESSONS).read_text(encoding="utf-8")
    assert "General terms only" in text


# ---------------------------------------------------------------- events


def test_log_and_read_events(tmp_path):
    path = tmp_path / "log" / "events.jsonl"
    learn.log_event("fact-check", "quote-not-in-saved-page", "fail", "claim C1", "run-a", path)
    learn.log_event("fact-check", "selfcheck:factcheck", "pass", path=path)
    events = learn.read_events(path)
    assert [e["result"] for e in events] == ["fail", "pass"]
    assert events[0]["count"] == 1 and events[0]["run"] == "run-a"


def test_log_rejects_an_unknown_result(tmp_path):
    with pytest.raises(ValueError):
        learn.log_event("fact-check", "x", "maybe", path=tmp_path / "e.jsonl")


def test_a_damaged_log_line_is_an_error_not_skipped(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text('{"skill": "fact-check"}\nnot json\n')
    with pytest.raises(ValueError, match=":2:"):
        learn.read_events(path)


def test_correct_logs_the_correction_and_does_not_touch_the_cases(tmp_path):
    events = tmp_path / "events.jsonl"
    before = Path("evals/cases.yaml").read_bytes()
    code = learn.main(["--events", str(events), "correct", "--skill", "fact-check", "--ref", "C7",
                       "--was", "Partially supported", "--should-be", "Supported",
                       "--because", "the page renames every authorization",
                       "--confirmed-by", "Jane Doe"])
    assert code == 0
    event = learn.read_events(events)[0]
    assert event["check"] == "correction:C7" and event["result"] == "corrected"
    assert "confirmed by Jane Doe" in event["detail"]
    assert Path("evals/cases.yaml").read_bytes() == before


# ---------------------------------------------------------------- history and trend


def result(statuses: dict[int, str], run_date: str = "2026-12-05") -> dict:
    rows = [{"id": case, "status": status, "trap": case in (1, 2)}
            for case, status in statuses.items()]

    def rate(selected):
        counted = [r for r in selected if r["status"] != "blocked"]
        return {"passed": sum(r["status"] == "pass" for r in counted), "counted": len(counted),
                "blocked": len(selected) - len(counted), "rate": 0.0}

    return {"run_date": run_date, "rows": rows, "traps": rate([r for r in rows if r["trap"]]),
            "overall": rate(rows), "targets_met": False}


def test_history_entry_records_every_case_and_a_version():
    entry = learn.history_entry(result({1: "pass", 2: "fail", 3: "blocked"}), book=book(
        lesson(status="approved", approved_by="Jane Doe", approved_on=TODAY), lesson(id="L-002")))
    assert entry["cases"] == {"1": "pass", "2": "fail", "3": "blocked"}
    assert entry["overall"] == {"passed": 1, "counted": 2, "blocked": 1}
    assert entry["lessons_in_force"] == 1
    assert len(entry["fingerprint"]) == 12


def test_fingerprint_changes_when_a_skill_changes(tmp_path):
    (tmp_path / "skills" / "x").mkdir(parents=True)
    (tmp_path / "skills" / "x" / "SKILL.md").write_text("one")
    first = learn.fingerprint(tmp_path)
    assert learn.fingerprint(tmp_path) == first
    (tmp_path / "skills" / "x" / "SKILL.md").write_text("two")
    assert learn.fingerprint(tmp_path) != first


def test_trend_names_regressions_fixes_and_new_cases():
    history = [
        learn.history_entry(result({1: "pass", 2: "fail", 3: "pass", 4: "fail"}), book=book()),
        learn.history_entry(result({1: "fail", 2: "pass", 3: "blocked", 4: "fail", 5: "pass"}),
                            book=book()),
    ]
    found = learn.trend(history)
    assert found["regressions"] == ["1"]
    assert found["fixed"] == ["2"]
    assert found["newly_blocked"] == ["3"]
    assert found["still_failing"] == ["4"]
    assert found["new_cases"] == ["5"]
    text = learn.render_trend(found)
    assert "REGRESSIONS (passed before, fail now): 1" in text
    assert "not kept" in text


def test_trend_exit_code_is_3_on_a_regression(tmp_path):
    path = tmp_path / "history.jsonl"
    learn.append_history(learn.history_entry(result({1: "pass"}), book=book()), path)
    assert learn.main(["--history", str(path), "trend"]) == 0
    learn.append_history(learn.history_entry(result({1: "fail"}), book=book()), path)
    assert learn.main(["--history", str(path), "trend"]) == 3


def test_trend_with_no_history_says_so():
    assert "No eval run is recorded yet" in learn.render_trend(learn.trend([]))


def test_same_version_twice_is_called_variation_not_improvement():
    entry = learn.history_entry(result({1: "pass"}), book=book())
    text = learn.render_trend(learn.trend([entry, dict(entry)]))
    assert "run-to-run variation" in text


def test_eval_score_appends_to_history(tmp_path):
    from scripts import eval_score

    run = tmp_path / "run"
    run.mkdir()
    (run / "factcheck.json").write_text(json.dumps(
        {"decision_id": "evals", "as_of": "2026-12-05", "sources_checked_on": "2026-12-05",
         "verdicts": []}))
    history = tmp_path / "history.jsonl"
    code = eval_score.main([str(run), "--date", "2026-12-05", "--out",
                            str(tmp_path / "out.md"), "--history", str(history)])
    assert code == 2
    saved = learn.read_history(history)
    assert len(saved) == 1
    assert set(saved[0]["cases"]) == {str(n) for n in range(1, len(saved[0]["cases"]) + 1)}
    assert saved[0]["targets_met"] is False


# ---------------------------------------------------------------- calibration


def outcome(**changes) -> Outcome:
    base = dict(decision_id="d1", metric="total_cost", forecast_on="2026-01-01",
                forecast_p50=100.0, forecast_p80=130.0, actual=120.0, actual_on="2026-12-01",
                source="Final invoice register")
    base.update(changes)
    return Outcome.model_validate(base)


def test_calibration_with_nothing_recorded_says_unmeasured():
    text = learn.render_calibration(learn.calibration([]))
    assert "no actual outcomes are recorded yet" in text


def test_calibration_reports_error_and_p80_coverage():
    found = learn.calibration([outcome(), outcome(actual=150.0), outcome(actual=90.0)])
    row = found["rows"][0]
    assert row["n"] == 3
    assert row["mean_error"] == pytest.approx((0.20 + 0.50 - 0.10) / 3)
    assert row["mean_abs_error"] == pytest.approx((0.20 + 0.50 + 0.10) / 3)
    assert row["at_or_under_p80"] == 2 and row["p80_n"] == 3
    assert row["enough"] is False
    assert "too few to judge" in learn.render_calibration(found)


def test_calibration_says_ranges_are_too_narrow_only_with_enough_outcomes():
    many = [outcome(actual=150.0)] * 3 + [outcome(actual=100.0)] * 2
    text = learn.render_calibration(learn.calibration(many))
    assert "ranges have been too narrow" in text
    assert "never applied to a new estimate automatically" in text


def test_an_actual_dated_before_its_forecast_is_rejected():
    with pytest.raises(ValidationError, match="dated before the forecast"):
        outcome(actual_on="2025-12-31")


def test_outcomes_are_read_from_each_report_folder(tmp_path):
    folder = tmp_path / "d1"
    folder.mkdir()
    (folder / "outcomes.yaml").write_text(yaml.safe_dump(
        {"outcomes": [outcome().model_dump(mode="json")]}))
    assert len(learn.load_outcomes(tmp_path)) == 1


# ---------------------------------------------------------------- review


def events(*items: tuple) -> list[dict]:
    return [{"ts": f"2026-12-0{n}T00:00:00Z", "skill": skill, "check": check, "result": outcome_,
             "count": 1, "run": run, "detail": "claim C1",
             # review counts only production events; events without a run kind are inferred
             "run_kind": "production"}
            for n, (skill, check, outcome_, run) in enumerate(items, 1)]


def test_a_problem_seen_in_two_runs_with_no_lesson_is_a_candidate():
    found = learn.review(events(
        ("fact-check", "host-not-in-registry", "fail", "run-a"),
        ("fact-check", "host-not-in-registry", "fail", "run-b"),
        ("fact-check", "retrieved-not-this-run", "fail", "run-a"),
    ), book(), [], [])
    assert [c["check"] for c in found["candidates"]] == ["host-not-in-registry"]
    assert found["candidates"][0]["runs"] == 2


def test_a_problem_a_lesson_already_answers_is_not_a_candidate():
    found = learn.review(events(
        ("fact-check", "quote-not-in-saved-page", "fail", "run-a"),
        ("fact-check", "quote-not-in-saved-page", "fail", "run-b"),
    ), book(lesson()), [], [])
    assert found["candidates"] == []


def test_one_correction_from_the_user_is_a_candidate_on_its_own():
    found = learn.review(events(("cost-roi-verify", "correction:L4", "corrected", "run-a")),
                         book(), [], [])
    assert [c["check"] for c in found["candidates"]] == ["correction:L4"]


def test_passes_are_never_candidates():
    found = learn.review(events(
        ("fact-check", "selfcheck:factcheck", "pass", "run-a"),
        ("fact-check", "selfcheck:factcheck", "pass", "run-b"),
    ), book(), [], [])
    assert found["candidates"] == [] and found["known"] == []


def test_review_flags_unguarded_lessons_and_failing_guards(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_present():\n    pass\n")
    lessons = book(
        lesson(id="L-001", guard={"kind": "none"}),
        lesson(id="L-002", guard={"kind": "eval-case", "ref": "5"}),
        lesson(id="L-003", guard={"kind": "test", "ref": "tests/test_x.py::test_present"}),
        lesson(id="L-004", guard={"kind": "test", "ref": "tests/test_x.py::test_gone"}),
    )
    history = [learn.history_entry(result({5: "fail"}), book=book())]
    found = learn.review([], lessons, history, [], root=tmp_path)
    assert found["unguarded"] == ["L-001"]
    assert found["broken_guards"] == ["L-002", "L-004"]
    assert found["waiting_for_user"] == ["L-001", "L-002", "L-003", "L-004"]
    text = learn.render_review(found, TODAY)
    assert "Nothing below has been applied" in text
    assert "Guard failing or missing: L-002, L-004." in text


def test_review_counts_recheck_disagreements_and_failing_sources():
    log = events(*[("fact-check", "fetch", "fail", f"run-{n}") for n in range(3)],
                 ("fact-check", "recheck", "fail", "run-a"),
                 ("fact-check", "recheck", "pass", "run-a"))
    for event in log[:3]:
        event["detail"] = "cyber.gov.au timed out"
    found = learn.review(log, book(), [], [])
    assert found["unreliable_sources"] == {"cyber.gov.au": 3}
    assert found["rechecks"] == {"total": 2, "disagreed": 1}


def test_review_command_writes_a_file_and_changes_no_lesson(tmp_path):
    lessons = tmp_path / "lessons.yaml"
    save_lessons(book(lesson()), lessons)
    before = lessons.read_bytes()
    out = tmp_path / "review.md"
    code = learn.main(["--lessons", str(lessons), "--events", str(tmp_path / "none.jsonl"),
                       "--history", str(tmp_path / "none-history.jsonl"), "review",
                       "--reports", str(tmp_path), "--out", str(out)])
    assert code == 0
    assert out.read_text().startswith("# Learning review, ")
    assert lessons.read_bytes() == before


def test_a_history_entry_can_name_the_plugin_copy_that_produced_the_run(tmp_path):
    """Scoring an old run with today's scorer must not credit it to today's skills."""
    older = tmp_path / "older"
    (older / "skills" / "x").mkdir(parents=True)
    (older / "skills" / "x" / "SKILL.md").write_text("an earlier version of the skill\n")
    result = {"run_date": "2026-12-05", "targets_met": False,
              "traps": {"passed": 1, "counted": 2, "blocked": 0},
              "overall": {"passed": 3, "counted": 4, "blocked": 0},
              "rows": [{"id": 1, "status": "pass"}, {"id": 2, "status": "fail"}]}
    from schemas.learning import LessonBook

    entry = learn.history_entry(result, older, LessonBook(lessons=[]), note="before the change")
    assert entry["fingerprint"] == learn.fingerprint(older) != learn.fingerprint()
    assert entry["lessons_in_force"] == 0 and entry["note"] == "before the change"
    assert entry["cases"] == {"1": "pass", "2": "fail"}
