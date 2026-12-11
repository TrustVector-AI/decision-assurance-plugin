"""Eval reliability, model-independent: the status table, concept graders and the key
hash, the eval-mode hook, the isolated runner, and k-trial statistics."""

from __future__ import annotations

import datetime
import json
import subprocess
import sys
from pathlib import Path

import pytest

from schemas.verdict import FactCheckReport, StatusFacts, Verdict
from scripts import eval_agree, eval_run, eval_score, eval_trials, hook_guard, status_rule

ROOT = Path(__file__).resolve().parents[1]
AS_OF = datetime.date(2026, 12, 11)
EVIDENCE = {"tier": "T3", "source_id": "fedramp-notices", "url": "https://www.fedramp.gov/notices/0004",
            "quote": "The single official label for all FedRAMP authorizations will be FedRAMP Certification",
            "source_version": "NTC-0004", "retrieved_at": "2026-12-11T10:00:00Z"}


# --- the status table (fact-check step 6b) -------------------------------------------------


@pytest.mark.parametrize("status, claim, effective, row, verdict", [
    ("in_effect", "present_status", None, "T1", "Supported"),
    ("in_effect", "present_status", "2026-01-01", "T1", "Supported"),
    ("announced_future", "future_status", None, "T5", "Supported"),
    ("announced_future", "name_only", "2027-06-11", "T5", "Supported"),
    ("announced_future", "present_status", "2026-02-25", "T2", "Supported"),
    ("announced_future", "present_status", "2027-06-11", "T3", "Partially supported"),
    ("announced_future", "present_status", None, "T4", "Partially supported"),
    # An "in effect" reading whose own date is still to come is read as announced.
    ("in_effect", "present_status", "2027-06-11", "T3", "Partially supported"),
    ("withdrawn", "present_status", None, "T6", None),
    ("proposed", "future_status", None, "T6", None),
])
def test_the_status_table_takes_the_first_row_that_fits(status, claim, effective, row, verdict):
    date = datetime.date.fromisoformat(effective) if effective else None
    result = status_rule.decide(status, claim, date, AS_OF)
    assert (result["row"], result["verdict"]) == (row, verdict)
    assert result["needs_confirmation"] is (row in ("T3", "T4"))


def test_status_rule_cli_prints_the_row(capsys):
    assert status_rule.main(["--status", "announced_future", "--claim", "present_status",
                             "--as-of", "2026-12-11"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "row": "T4", "verdict": "Partially supported", "needs_confirmation": True}


def _status_verdict(label: str, check_status=None, **facts) -> Verdict:
    base = {"source_status": "announced_future", "claim_asserts": "present_status",
            "decided_by": "T4", "status_quote": "The single official label for all FedRAMP "
            "authorizations will be FedRAMP Certification or FedRAMP Certified."}
    return Verdict.model_validate({
        "claim_id": "E7", "verdict": label, "rationale": "r", "check_status": check_status,
        **EVIDENCE, "status_facts": {**base, **facts}})


def test_the_case_7_split_is_decided_by_the_table_not_the_model():
    # Opus called the undated "will be" Supported, Haiku Partially supported. Same quote,
    # same fields: only one label passes.
    codes = lambda v: {code for code, _ in status_rule.check(v, AS_OF)}
    assert "status-verdict-mismatch" in codes(_status_verdict("Supported"))
    assert codes(_status_verdict("Partially supported")) == {"status-unconfirmed"}
    assert codes(_status_verdict("Partially supported", "needs user confirmation")) == set()


def test_a_will_be_sentence_recorded_as_in_effect_is_caught():
    v = _status_verdict("Supported", source_status="in_effect", decided_by="T1")
    assert "future-tense-in-effect" in {code for code, _ in status_rule.check(v, AS_OF)}
    v = _status_verdict("Supported", source_status="in_effect", decided_by="T4")
    assert "status-row-mismatch" in {code for code, _ in status_rule.check(v, AS_OF)}


def test_an_effective_date_needs_the_pages_words():
    with pytest.raises(ValueError):
        StatusFacts.model_validate({"source_status": "announced_future", "status_quote": "q",
                                    "effective_date": "2027-06-11", "claim_asserts": "present_status",
                                    "decided_by": "T3"})


def test_status_findings_fail_a_case_and_the_skill_names_the_table():
    assert {"future-tense-in-effect", "status-row-mismatch", "status-verdict-mismatch",
            "status-unconfirmed"} <= eval_score.EVIDENCE_CODES
    skill = (ROOT / "skills" / "fact-check" / "SKILL.md").read_text()
    assert "scripts.status_rule" in skill and "| T4 |" in skill and "status_facts" in skill


# --- concept graders, scoring version, key hash ---------------------------------------------


def test_a_concept_set_accepts_equivalent_wordings_and_a_literal_stays_literal():
    concept = {"concept": "modules", "any": [r"validated\s+(cryptographic\s+)?modules?",
                                             r"modules?\s+(are\s+)?(fips[\s-]*140-3[\s-]*)?validated"]}
    assert eval_score.mention_ok(concept, "TLS using validated cryptographic modules")[0]
    assert eval_score.mention_ok(concept, "the modules are FIPS 140-3 validated")[0]
    assert not eval_score.mention_ok(concept, "FIPS 140-3 validated TLS channels")[0]
    assert eval_score.mention_ok("2023", "the 2023 deck")[0]
    assert not eval_score.mention_ok("validated modules", "validated cryptographic modules")[0]


def test_scoring_version_is_a_counter_and_the_key_hash_moves_with_the_key(tmp_path):
    assert eval_score.SCORING_VERSION == "S5"
    key = tmp_path / "cases.yaml"
    key.write_text((ROOT / "evals" / "cases.yaml").read_text())
    before = eval_score.key_hash(key)
    key.write_text(key.read_text() + "\n# changed\n")
    assert eval_score.key_hash(key) != before
    changes = (ROOT / "evals" / "SCORING_CHANGES.md").read_text()
    assert "## S5" in changes


# --- the eval-mode hook ----------------------------------------------------------------------


def _hook(payload: dict, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "hook_guard.py")],
                          input=json.dumps(payload), capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", **env})


def test_in_an_eval_run_the_key_and_the_project_are_out_of_reach():
    env = {"DA_EVAL": "1", "DA_EVAL_FORBIDDEN": "/proj/decision-assurance"}
    assert _hook({"tool_name": "Read", "tool_input": {"file_path": "/x/evals/cases.yaml"}}, env).returncode == 2
    assert _hook({"tool_name": "Grep", "tool_input": {"pattern": "140-3",
                  "path": "/proj/decision-assurance"}}, env).returncode == 2
    assert _hook({"tool_name": "Bash", "tool_input": {"command": "cat history.jsonl"}}, env).returncode == 2
    assert _hook({"tool_name": "Read", "tool_input": {"file_path": "/tmp/run/plugin/skills/fact-check/SKILL.md"}},
                 env).returncode == 0
    # Outside an eval run nothing of this applies.
    assert _hook({"tool_name": "Read", "tool_input": {"file_path": "/x/evals/cases.yaml"}}, {}).returncode == 0


def test_in_an_eval_run_webfetch_is_refused_on_allowed_hosts_only():
    env = {"DA_EVAL": "1"}
    done = _hook({"tool_name": "WebFetch", "tool_input": {"url": "https://www.fedramp.gov/notices/0004",
                                                          "prompt": "p"}}, env)
    assert done.returncode == 2 and "scripts.fetch_page" in done.stderr
    assert _hook({"tool_name": "WebFetch", "tool_input": {"url": "https://www.whitehouse.gov/x", "prompt": "p"}},
                 env).returncode == 0
    assert _hook({"tool_name": "WebFetch", "tool_input": {"url": "https://www.fedramp.gov/x", "prompt": "p"}},
                 {}).returncode == 0


def test_the_approval_guard_still_holds_in_and_out_of_eval_runs():
    for env in ({}, {"DA_EVAL": "1"}):
        done = _hook({"tool_name": "Bash", "tool_input": {"command": "uv run python -m scripts.learn approve L-1"}}, env)
        assert done.returncode == 2


def test_the_hook_watches_the_file_tools_and_webfetch():
    matcher = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"][0]["matcher"]
    assert set(matcher.split("|")) >= {"Bash", "Read", "Grep", "Glob", "WebFetch"}


# --- the isolated runner ----------------------------------------------------------------------


def test_the_plugin_copy_has_no_answer_key(tmp_path):
    eval_run.make_template(tmp_path / "copy")
    assert not (tmp_path / "copy" / "evals").exists()
    assert (tmp_path / "copy" / "skills" / "fact-check" / "SKILL.md").is_file()
    assert not list((tmp_path / "copy").rglob("cases.yaml"))


def test_prompts_carry_the_claim_and_nothing_from_the_key(tmp_path):
    cases = {c["id"]: c for c in eval_score.load_cases()["cases"]}
    for cid in (2, 7, 14, 21):
        prompt = eval_run.prompt_for(cases[cid], tmp_path / "plugin", tmp_path / "work", "2026-12-11")
        for field in ("basis", "notes", "confirmed", "expected"):
            value = cases[cid].get(field)
            if isinstance(value, str) and len(value) > 20:
                assert value.strip()[:40] not in prompt
        assert "cases.yaml" not in prompt
    assert "network is off" in eval_run.prompt_for(cases[14], tmp_path, tmp_path, "2026-12-11")
    assert "E14-3" in eval_run.prompt_for(cases[14], tmp_path, tmp_path, "2026-12-11")


def test_the_transcript_check_marks_a_reach_for_the_key_but_not_a_refused_webfetch():
    env = {"DA_EVAL": "1", "DA_EVAL_FORBIDDEN": "/proj"}
    stream = "\n".join(json.dumps({"type": "assistant", "message": {"content": [block]}}) for block in [
        {"type": "tool_use", "name": "WebFetch", "input": {"url": "https://www.fedramp.gov/x"}},
        {"type": "tool_use", "name": "Read", "input": {"file_path": "/tmp/w/fetched/c2/x.txt"}}])
    assert eval_run.contamination(stream, env) == []
    stream += "\n" + json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "grep -rn 140-3 /proj"}}]}})
    assert len(eval_run.contamination(stream, env)) == 1


def test_seeded_state_can_leave_a_lesson_out(tmp_path, monkeypatch):
    lessons = tmp_path / "lessons.yaml"
    lessons.write_text("lessons:\n- id: L-001\n  rule: a\n- id: L-002\n  rule: b\n")
    monkeypatch.setattr(eval_run.learn, "lessons_file", lambda root: lessons)
    eval_run.seed_state(tmp_path / "s", ["L-002"])
    text = (tmp_path / "s" / "references" / "lessons.yaml").read_text()
    assert "L-001" in text and "L-002" not in text
    with pytest.raises(eval_run.RunError):
        eval_run.seed_state(tmp_path / "t", ["L-999"])


def test_only_an_approved_snapshot_is_replayed(tmp_path, monkeypatch):
    monkeypatch.setattr(eval_run, "SNAPSHOTS", tmp_path)
    (tmp_path / "case-9").mkdir()
    index = tmp_path / "case-9" / "index.json"
    index.write_text(json.dumps({"pages": [{"url": "u", "file": "f", "approved": False}]}))
    assert eval_run.replay_dir(9) is None
    index.write_text(json.dumps({"pages": [{"url": "u", "file": "f", "approved": True}]}))
    assert eval_run.replay_dir(9) == tmp_path / "case-9"


# --- k trials: intervals, classes, paired tests -------------------------------------------


def test_wilson_stays_honest_at_a_perfect_score():
    low, high = eval_trials.wilson(23, 23)
    assert round(low, 3) == 0.857 and high == 1.0
    low, high = eval_trials.wilson(6, 6)
    assert round(low, 2) == 0.61


def test_mcnemar_needs_six_one_way_flips_on_this_suite():
    assert eval_trials.mcnemar_exact(5, 0) > 0.05
    assert round(eval_trials.mcnemar_exact(6, 0), 3) == 0.031
    assert eval_trials.mcnemar_exact(0, 0) == 1.0


def _trial(run: Path, n: int, verdicts: list[dict], outcomes: dict | None = None) -> None:
    folder = run / f"trial-{n}"
    folder.mkdir(parents=True)
    (folder / "x.json").write_text(json.dumps({"decision_id": "evals", "as_of": "2026-12-11",
                                               "sources_checked_on": "2026-12-11", "verdicts": verdicts}))
    (folder / "outcomes.json").write_text(json.dumps(outcomes or {}))


def _mini_key(tmp_path: Path) -> Path:
    key = tmp_path / "cases.yaml"
    key.write_text("""version: 1
answer_key_confirmed_on: 2026-12-05
targets: {traps: 1.0, overall: 0.9}
cases:
  - {id: 14, kind: fail-closed, trap: false, claims: ["a"], expected: {every_verdict: Unverifiable}}
  - {id: 15, kind: fail-closed, trap: true, claims: ["b"], expected: {every_verdict: Unverifiable}}
""")
    return key


def test_trials_are_classed_stable_flaky_and_unscored(tmp_path):
    key, run = _mini_key(tmp_path), tmp_path / "run"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({"model": "m", "run_date": "2026-12-11"}))
    u = lambda cid: {"claim_id": cid, "verdict": "Unverifiable", "rationale": "x"}
    s = lambda cid: {"claim_id": cid, "verdict": "Supported", "rationale": "x", **EVIDENCE}
    _trial(run, 1, [u("E14-1"), u("E15-1")])
    _trial(run, 2, [s("E14-1"), u("E15-1")])
    _trial(run, 3, [u("E14-1"), u("E15-1")], {"15": {"outcome": "infra-error", "why": ["rate limit"]}})
    result = eval_trials.score_run(run, cases_path=key, registry=None)
    by = {c["id"]: c for c in result["cases"]}
    assert by[14]["class"] == "flaky" and by[14]["passed"] == 2
    assert by[15]["class"] == "incomplete" and by[15]["outcomes"][2] == "infra-error"
    assert result["outcome_counts"]["infra-error"] == 1 and result["incomplete"] is True
    assert result["pass_at_1"] == {"passed": 4, "scored": 5, "rate": 0.8,
                                   "wilson95": list(eval_trials.wilson(4, 5))}
    text = eval_trials.render(result)
    assert "pass^3" in text and "INCOMPLETE" in text and "rate limit" in text


def test_ablation_compares_runs_on_one_model_only():
    def run(model, classes, ablated=()):
        return {"run": "r", "model": model, "trials": 3, "ablated": list(ablated),
                "pass_at_1": {"passed": 1, "scored": 1},
                "cases": [{"id": i, "class": c} for i, c in enumerate(classes)]}
    base = run("m", ["stable pass", "flaky", "stable pass"])
    record = eval_trials.ablation_record(base, run("m", ["flaky", "stable pass", "stable pass"], ["L-7"]))
    assert record["cases_lost_without"] == [0] and record["negative_flips"] == [1]
    with pytest.raises(ValueError):
        eval_trials.ablation_record(base, run("other", ["stable pass"] * 3, ["L-7"]))


def test_eval_agree_reads_trials_as_one_run_with_a_self_agreement_baseline(tmp_path, capsys):
    def trial(run, n, label):
        folder = run / f"trial-{n}"
        folder.mkdir(parents=True)
        (folder / "x.json").write_text(json.dumps({"decision_id": "e", "as_of": "2026-12-11",
            "sources_checked_on": "2026-12-11", "verdicts": [{"claim_id": "E7", "verdict": label, "rationale": "r",
                                          **(EVIDENCE if label != "Unverifiable" else {})}]}))
    a, b = tmp_path / "a", tmp_path / "b"
    for n, label in enumerate(["Unverifiable", "Unverifiable", "Contradicted"], 1):
        trial(a, n, label)
    for n in (1, 2, 3):
        trial(b, n, "Unverifiable")
    assert eval_agree.main([f"x={a}", f"y={b}"]) == 0
    out = capsys.readouterr().out
    assert "Self-agreement" in out and "x 0%" in out and "y 100%" in out


def test_a_replayed_page_in_an_appended_file_is_its_own_section():
    from scripts.selfcheck import _URL_LINE
    text = ("--- https://www.cyber.gov.au/a ---\nA\n"
            "--- https://www.cyber.gov.au/b --- (replayed snapshot captured 2026-12-11T00:00:00Z)\nB\n")
    assert [m.group(1) for m in _URL_LINE.finditer(text)] == [
        "https://www.cyber.gov.au/a", "https://www.cyber.gov.au/b"]


def test_the_network_off_switch_stops_every_plugin_fetch(monkeypatch):
    # Run 2026-12-11-s5: case 14 ran with DA_NO_NETWORK set, yet rules_diff fetched the
    # rules live, because only fetch_page honoured the switch.
    from scripts import watch_fetch
    monkeypatch.setenv("DA_NO_NETWORK", "1")
    opened = []
    with pytest.raises(watch_fetch.HostNotAllowed, match="DA_NO_NETWORK"):
        watch_fetch.http_get("https://www.fedramp.gov/x", ["www.fedramp.gov"],
                             open_url=lambda *a, **k: opened.append(a))
    assert opened == []
