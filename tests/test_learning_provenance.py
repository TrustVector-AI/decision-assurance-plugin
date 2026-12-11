"""Provenance on learning events, attribution before proposing, and per-lesson ablation.

Every test works on files under tmp_path; nothing here reads or writes the real state folder.
"""

from __future__ import annotations

import datetime
import json

import pytest

from schemas.learning import LessonBook, Lesson, load_lessons, save_lessons
from scripts import learn

TODAY = datetime.date(2026, 12, 11)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("DA_RUN_KIND", "DA_MODEL", "DA_CASE_ID", "DA_CLI_VERSION"):
        monkeypatch.delenv(name, raising=False)


def ev(check="schema", result="fail", run="run-a", day=1, detail="claim C1", **extra) -> dict:
    base = {"ts": f"2026-12-{day:02d}T00:00:00Z", "skill": "fact-check", "check": check,
            "result": result, "count": 1, "run": run, "detail": detail}
    base.update(extra)
    return base


def prod(*args, **kwargs) -> dict:
    return ev(*args, run_kind="production", **kwargs)


def lesson(**fields) -> Lesson:
    data = {"id": "L-007", "recorded_on": TODAY, "skills": ["fact-check"], "observed": "o",
            "evidence": "e", "cause": "c", "rule": "r", "effect": "tighten",
            "guard": {"kind": "none"}}
    data.update(fields)
    return Lesson.model_validate(data)


# ---------------------------------------------------------------- 1. provenance on write


def test_an_event_carries_its_provenance(tmp_path):
    path = tmp_path / "events.jsonl"
    event = learn.log_event("fact-check", "fetch", "fail", "example.gov timed out", "r1", path,
                            cause="timeout", run_kind="eval", model_id="claude-opus-5-5",
                            cli_version="2.3.4", case_id="14", skill_hash="abc123")
    stored = learn.read_events(path, infer=False)[0]
    assert stored == event
    assert {k: stored[k] for k in ("cause", "run_kind", "model_id", "cli_version",
                                   "skill_hash", "case_id")} == {
        "cause": "timeout", "run_kind": "eval", "model_id": "claude-opus-5-5",
        "cli_version": "2.3.4", "skill_hash": "abc123", "case_id": "14"}


def test_provenance_defaults_come_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DA_RUN_KIND", "bench")
    monkeypatch.setenv("DA_MODEL", "claude-sonnet-x")
    monkeypatch.setenv("DA_CASE_ID", "9")
    monkeypatch.setenv("DA_CLI_VERSION", "9.9.9")
    event = learn.log_event("fact-check", "schema", "fail", path=tmp_path / "e.jsonl")
    assert (event["run_kind"], event["model_id"], event["case_id"], event["cli_version"]) == (
        "bench", "claude-sonnet-x", "9", "9.9.9")


def test_a_flag_beats_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DA_RUN_KIND", "bench")
    event = learn.log_event("fact-check", "schema", "fail", path=tmp_path / "e.jsonl",
                            run_kind="eval")
    assert event["run_kind"] == "eval"


def test_with_nothing_given_the_run_is_production_and_the_skill_hash_is_the_fingerprint(tmp_path):
    event = learn.log_event("fact-check", "schema", "fail", path=tmp_path / "e.jsonl")
    assert event["run_kind"] == "production"
    assert event["model_id"] is None and event["cli_version"] is None and event["case_id"] is None
    assert event["cause"] is None
    assert event["skill_hash"] == learn.fingerprint()


def test_log_event_does_not_run_any_program(tmp_path, monkeypatch):
    import subprocess

    def refuse(*args, **kwargs):
        raise AssertionError("log_event must not shell out")
    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    learn.log_event("fact-check", "schema", "fail", path=tmp_path / "e.jsonl")


# ---------------------------------------------------------------- 2. the closed cause list


@pytest.mark.parametrize("cause", ["refused", "not-found", "timeout", "empty", "not-allowed",
                                   "error", "network-disabled", "extractor-bug", "other"])
def test_each_known_cause_is_accepted(tmp_path, cause):
    assert learn.log_event("fact-check", "fetch", "fail", path=tmp_path / "e.jsonl",
                           cause=cause)["cause"] == cause


def test_the_fetch_causes_are_the_fetch_page_kinds_plus_two():
    assert set(learn.FETCH_CAUSES) == {"refused", "not-found", "timeout", "empty", "not-allowed",
                                       "error", "network-disabled", "extractor-bug"}


def test_an_unknown_cause_or_run_kind_is_refused_and_nothing_is_written(tmp_path, monkeypatch):
    path = tmp_path / "e.jsonl"
    with pytest.raises(ValueError, match="cause"):
        learn.log_event("fact-check", "fetch", "fail", path=path, cause="flaky")
    with pytest.raises(ValueError, match="run kind"):
        learn.log_event("fact-check", "fetch", "fail", path=path, run_kind="staging")
    monkeypatch.setenv("DA_RUN_KIND", "nightly")
    with pytest.raises(ValueError, match="run kind"):
        learn.log_event("fact-check", "fetch", "fail", path=path)
    assert not path.exists()


def test_the_log_command_takes_the_provenance_flags(tmp_path):
    path = tmp_path / "e.jsonl"
    assert learn.main(["--events", str(path), "log", "--skill", "fact-check", "--check", "fetch",
                       "--result", "fail", "--detail", "example.gov HTTP 403", "--cause",
                       "refused", "--run-kind", "eval", "--model", "m-1", "--cli-version",
                       "1.0", "--case-id", "14"]) == 0
    stored = learn.read_events(path)[0]
    assert (stored["cause"], stored["run_kind"], stored["model_id"], stored["cli_version"],
            stored["case_id"]) == ("refused", "eval", "m-1", "1.0", "14")
    assert "run_kind_inferred" not in stored and "cause_inferred" not in stored


def test_the_log_command_refuses_an_unknown_cause(tmp_path, capsys):
    with pytest.raises(SystemExit):
        learn.main(["--events", str(tmp_path / "e.jsonl"), "log", "--skill", "fact-check",
                    "--check", "fetch", "--result", "fail", "--cause", "flaky"])
    assert not (tmp_path / "e.jsonl").exists()


# ---------------------------------------------------------------- 3. legacy events at read time


@pytest.mark.parametrize("run, detail, kind", [
    ("/repo/reports/evals/2026-12-11-r2/l.json", "verdicts.0", "eval"),
    ("", "www.fedramp.gov network blocked in eval run 2026-12-11-r2 checker g", "eval"),
    ("evals-2026-12-05-r2", "E5 Outdated against Contradicted", "eval"),
    ("/var/x/scratchpad/liverun/cost.md", "P50", "test"),
    ("/tmp/run/factcheck.json", "claim C1", "test"),
    ("pytest-of-ba/run/x.json", "claim C1", "test"),
    ("/srv/someone/reports/acme/factcheck.json", "claim C1", "unknown"),
    ("", "www.cyber.gov.au /irap timeout", "unknown"),
])
def test_a_legacy_events_run_kind_is_inferred_and_marked(run, detail, kind):
    out = learn.with_provenance(ev(run=run, detail=detail))
    assert out["run_kind"] == kind and out["run_kind_inferred"] is True


def test_a_recorded_run_kind_is_kept_and_not_marked():
    out = learn.with_provenance(ev(run="/tmp/x", run_kind="production"))
    assert out["run_kind"] == "production" and "run_kind_inferred" not in out


@pytest.mark.parametrize("detail, cause", [
    ("www.cyber.gov.au HTTP 403 on /irap", "refused"),
    ("example.gov forbidden", "refused"),
    ("www.cyber.gov.au ISM OSCAL catalog read timed out", "timeout"),
    ("www.cyber.gov.au /irap timeout (two attempts)", "timeout"),
    ("www.cyber.gov.au no data for 30s (WebFetch)", "timeout"),
    ("www.fedramp.gov HTTP 404 on two URLs", "not-found"),
    ("www.fedramp.gov network blocked in eval run r2 checker g; no fetch attempted", "network-disabled"),
    ("fedramp.gov network blocked (E14-1); no request sent", "network-disabled"),
    ("x.gov /irap timed out; PDF 403, fetch_page saved binary PDF as text", "extractor-bug"),
    ("marketplace.fedramp.gov returned an empty body", "empty"),
    ("marketplace.fedramp.gov returned an empty JavaScript shell", "empty"),
    ("csrc.nist.gov not in allowed_hosts; read by WebFetch instead", "not-allowed"),
    ("csrc.nist.gov WebFetch returned a summary only", None),
    ("www.cyber.gov.au HTTP 403 on /irap; irap-resources page no data for 30s", None),
])
def test_a_legacy_fetch_cause_is_inferred_only_when_unambiguous(detail, cause):
    out = learn.with_provenance(ev("fetch", detail=detail))
    assert out["cause"] == cause and out["cause_inferred"] is True


def test_an_ambiguous_cause_keeps_its_candidates():
    out = learn.with_provenance(ev("fetch", detail="x.gov HTTP 403; y page timed out"))
    assert out["cause"] is None and out["cause_candidates"] == ["refused", "timeout"]


def test_a_recorded_cause_and_non_fetch_events_are_left_alone():
    assert "cause_inferred" not in learn.with_provenance(
        ev("fetch", detail="x.gov timed out", cause="refused"))
    assert learn.with_provenance(ev("fetch", detail="x.gov timed out", cause="refused"))[
        "cause"] == "refused"
    assert "cause" not in learn.with_provenance(ev("schema", detail="timed out"))
    assert "cause" not in learn.with_provenance(ev("fetch", result="pass", detail="timed out"))


def test_reading_infers_but_never_rewrites_the_file(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text(json.dumps(ev("fetch", run="", detail="x.gov HTTP 403")) + "\n")
    before = path.read_bytes()
    read = learn.read_events(path)[0]
    assert read["run_kind"] == "unknown" and read["cause"] == "refused"
    assert path.read_bytes() == before
    assert "run_kind" not in learn.read_events(path, infer=False)[0]


# ---------------------------------------------------------------- 4. attribution before proposing


def test_only_production_events_count_unless_eval_is_included():
    events = [ev(run="reports/evals/r1/a.json"), ev(run="reports/evals/r2/a.json"),
              ev(run="/tmp/x/a.json"), ev(run="/tmp/y/a.json"),
              ev(run="r1", run_kind="bench"), ev(run="r2", run_kind="synthetic"),
              ev(run="/srv/r1"), ev(run="/srv/r2")]
    found = learn.review(events, LessonBook(), [], [])
    assert found["candidates"] == [] and found["counted_events"] == 0
    assert found["set_aside"] == {"bench": 1, "eval": 2, "synthetic": 1, "test": 2, "unknown": 2}
    with_eval = learn.review(events, LessonBook(), [], [], include_eval=True)
    assert [(row["check"], row["runs"]) for row in with_eval["candidates"]] == [("schema", 2)]
    assert with_eval["set_aside"] == {"bench": 1, "synthetic": 1, "test": 2, "unknown": 2}
    assert with_eval["candidates"][0]["attribution"] == "agent"


def test_production_repeats_are_candidates_attributed_to_the_agent():
    found = learn.review([prod(run="r1"), prod(run="r2", day=2)], LessonBook(), [], [])
    assert [(row["check"], row["attribution"]) for row in found["candidates"]] == [
        ("schema", "agent")]


def test_fetch_problems_are_grouped_by_host_and_cause_not_one_bucket():
    events = [prod("fetch", run=f"r{n}", detail=detail) for n, detail in enumerate([
        "a.gov HTTP 403", "a.gov HTTP 403", "a.gov timed out", "b.gov timed out",
        "b.gov timed out", "b.gov timed out"])]
    found = learn.review(events, LessonBook(), [], [])
    assert found["candidates"] == []
    assert [(row["host"], row["cause"], row["runs"]) for row in found["source_availability"]] == [
        ("b.gov", "timeout", 3), ("a.gov", "refused", 2), ("a.gov", "timeout", 1)]
    assert {row["attribution"] for row in found["source_availability"]} == {"environment"}
    # a host's availability counts every site-side failure, whatever its cause
    assert found["unreliable_sources"] == {"a.gov": 3, "b.gov": 3}


def test_a_deliberately_offline_run_is_never_a_lesson_nor_an_unreliable_source():
    events = [prod("fetch", run=f"r{n}", detail="www.fedramp.gov network blocked; no fetch attempted")
              for n in range(4)]
    found = learn.review(events, LessonBook(), [], [])
    assert found["candidates"] == [] and found["unreliable_sources"] == {}
    assert [(row["cause"], row["attribution"]) for row in found["source_availability"]] == [
        ("network-disabled", "environment")]


def test_an_extractor_bug_is_a_bug_ticket_from_any_run_kind_and_at_once():
    found = learn.review([ev("fetch", run="", detail="x.gov fetch_page saved binary PDF as text")],
                         LessonBook(), [], [])
    assert found["candidates"] == [] and found["counted_events"] == 0
    assert [(row["cause"], row["attribution"], row["run_kinds"]) for row in found["bug_tickets"]] == [
        ("extractor-bug", "instrumentation", ["unknown"])]


def test_an_event_naming_a_plugin_script_failing_is_instrumentation():
    events = [prod("schema", run=f"r{n}", detail="scripts.selfcheck crashed with a traceback")
              for n in range(2)]
    found = learn.review(events, LessonBook(), [], [])
    assert found["candidates"] == [] and found["bug_tickets"][0]["check"] == "schema"
    # naming a script that did its job is not a failure of the script
    assert learn.attribute_event(ev(detail="ism_diff used GitHub mirror v2026.09.4")) == "agent"


def test_a_host_outside_allowed_hosts_is_a_spec_candidate():
    events = [prod("fetch", run=f"r{n}", detail="csrc.nist.gov not in allowed_hosts")
              for n in range(2)]
    found = learn.review(events, LessonBook(), [], [])
    assert [(row["host"], row["cause"], row["attribution"]) for row in found["candidates"]] == [
        ("csrc.nist.gov", "not-allowed", "spec")]


def test_a_problem_seen_on_one_model_only_is_a_model_change_not_a_lesson():
    events = [prod("schema", run="r1", model_id="haiku-x"), prod("schema", run="r2", model_id="haiku-x"),
              prod("selfcheck:factcheck", result="pass", run="r3", model_id="opus-x"),
              prod("recheck", result="pass", run="r4", model_id="opus-x")]
    found = learn.review(events, LessonBook(), [], [])
    assert found["candidates"] == []
    assert [(row["check"], row["attribution"], row["models"]) for row in found["model_specific"]] == [
        ("schema", "model_change", ["haiku-x"])]


def test_a_problem_on_every_model_stays_a_candidate():
    events = [prod("schema", run="r1", model_id="haiku-x"), prod("schema", run="r2", model_id="opus-x")]
    found = learn.review(events, LessonBook(), [], [])
    assert [row["attribution"] for row in found["candidates"]] == ["agent"]


def test_the_review_page_has_the_new_sections_and_says_what_was_set_aside():
    events = [prod("fetch", run="r1", detail="a.gov timed out"),
              ev("fetch", run="", detail="x.gov fetch_page saved binary PDF as text"),
              prod(run="r1"), prod(run="r2", day=2),
              ev(run="reports/evals/r1/a.json"), ev(run="/tmp/a")]
    text = learn.render_review(learn.review(events, LessonBook(), [], []), TODAY)
    assert "Set aside: eval 1, test 1, unknown 1." in text
    assert "Eval events count only with --include-eval." in text
    for heading in ("## Candidate lessons", "## Bug tickets, not lessons",
                    "## Source availability, not lessons"):
        assert heading in text
    candidates = text.split("## Candidate lessons")[1].split("## Bug tickets")[0]
    assert "| fact-check | schema | agent |" in candidates and "fetch" not in candidates
    bugs = text.split("## Bug tickets, not lessons")[1].split("## Source availability")[0]
    assert "fetch (x.gov, extractor-bug)" in bugs
    sources = text.split("## Source availability, not lessons")[1].split("## Lessons on file")[0]
    assert "fetch (a.gov, timeout)" in sources


def test_the_review_command_takes_include_eval(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    events = tmp_path / "events.jsonl"
    events.write_text("".join(json.dumps(ev(run=f"reports/evals/r{n}/a.json")) + "\n"
                              for n in range(2)))
    base = ["--lessons", str(tmp_path / "lessons.yaml"), "--events", str(events),
            "--history", str(tmp_path / "h.jsonl"), "--ablation", str(tmp_path / "a.jsonl")]
    assert learn.main([*base, "review", "--reports", str(tmp_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["candidates"] == []
    assert learn.main([*base, "review", "--reports", str(tmp_path), "--json",
                       "--include-eval"]) == 0
    assert [row["check"] for row in json.loads(capsys.readouterr().out)["candidates"]] == ["schema"]


# ---------------------------------------------------------------- 5. ablation


def test_record_and_show_an_ablation_per_lesson_and_model(tmp_path):
    path = tmp_path / "evals" / "ablation.jsonl"
    learn.record_ablation("L-007", "claude-opus-5-5", 3, {"passed": 20, "counted": 22},
                          {"passed": 19, "counted": 22}, [], path=path, when="2026-12-11T00:00:00Z")
    learn.record_ablation("L-007", "claude-haiku-x", 2, {"passed": 18, "counted": 22},
                          {"passed": 19, "counted": 22}, ["5"], path=path)
    entries = learn.read_ablation(path)
    assert entries[0] == {"lesson": "L-007", "model": "claude-opus-5-5", "trials": 3,
                          "with": {"passed": 20, "counted": 22},
                          "without": {"passed": 19, "counted": 22},
                          "negative_flips": [], "recorded_at": "2026-12-11T00:00:00Z"}
    book = LessonBook(lessons=[lesson(), lesson(id="L-008")])
    found = learn.review([], book, [], [], ablation=entries)
    assert found["lessons"][0]["validated_on"] == [
        "L-007 on claude-haiku-x: 2 trials, with 18/22, without 19/22, negative flips: 5",
        "L-007 on claude-opus-5-5: 3 trials, with 20/22, without 19/22, negative flips: none"]
    assert found["lessons"][1]["validated_on"] == ["not measured"]
    text = learn.render_review(found, TODAY)
    assert "- L-007 on claude-opus-5-5: 3 trials, with 20/22, without 19/22, negative flips: none" in text
    assert "- L-008: not measured" in text


def test_the_newest_ablation_for_a_model_wins(tmp_path):
    path = tmp_path / "a.jsonl"
    learn.record_ablation("L-007", "m", 1, {"passed": 1, "counted": 2}, {"passed": 1, "counted": 2}, path=path)
    learn.record_ablation("L-007", "m", 3, {"passed": 2, "counted": 2}, {"passed": 1, "counted": 2}, path=path)
    assert learn.validated_on("L-007", learn.read_ablation(path)) == [
        "L-007 on m: 3 trials, with 2/2, without 1/2, negative flips: none"]


@pytest.mark.parametrize("args", [
    ("L-7", "m", 1, {"passed": 1, "counted": 1}, {"passed": 1, "counted": 1}),
    ("L-007", "", 1, {"passed": 1, "counted": 1}, {"passed": 1, "counted": 1}),
    ("L-007", "m", 0, {"passed": 1, "counted": 1}, {"passed": 1, "counted": 1}),
    ("L-007", "m", 1, {"passed": 2, "counted": 1}, {"passed": 1, "counted": 1}),
    ("L-007", "m", 1, {"passed": 1}, {"passed": 1, "counted": 1}),
    ("L-007", "m", 1, {"passed": 1, "counted": 1}, {"passed": -1, "counted": 1}),
])
def test_a_malformed_ablation_is_refused_and_not_written(tmp_path, args):
    path = tmp_path / "a.jsonl"
    with pytest.raises(ValueError):
        learn.record_ablation(*args, path=path)
    assert not path.exists()


def test_ablation_is_kept_out_of_the_lessons_file(tmp_path):
    lessons = tmp_path / "lessons.yaml"
    save_lessons(LessonBook(lessons=[lesson()]), lessons)
    before = lessons.read_bytes()
    learn.record_ablation("L-007", "m", 1, {"passed": 1, "counted": 1},
                          {"passed": 1, "counted": 1}, path=tmp_path / "a.jsonl")
    assert lessons.read_bytes() == before
    assert load_lessons(lessons).lessons[0].id == "L-007"
    assert learn.ABLATION.name == "ablation.jsonl" and learn.ABLATION.parent.name == "evals"


def test_the_review_command_reads_the_ablation_file_it_is_given(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    lessons = tmp_path / "lessons.yaml"
    save_lessons(LessonBook(lessons=[lesson()]), lessons)
    ablation = tmp_path / "ablation.jsonl"
    learn.record_ablation("L-007", "m", 2, {"passed": 3, "counted": 4},
                          {"passed": 2, "counted": 4}, ["12"], path=ablation)
    out = tmp_path / "review.md"
    assert learn.main(["--lessons", str(lessons), "--events", str(tmp_path / "e.jsonl"),
                       "--history", str(tmp_path / "h.jsonl"), "--ablation", str(ablation),
                       "review", "--reports", str(tmp_path), "--out", str(out)]) == 0
    assert "- L-007 on m: 2 trials, with 3/4, without 2/4, negative flips: 12" in out.read_text()


# ---------------------------------------------------------------- the real lessons still load


def test_the_lesson_shape_is_unchanged_so_existing_files_load():
    from schemas.learning import DEFAULT_LESSONS
    from scripts import state
    for path in (DEFAULT_LESSONS, state.PLUGIN_ROOT / "references" / "lessons.yaml"):
        load_lessons(path)                    # read only; raises if the shape had changed
