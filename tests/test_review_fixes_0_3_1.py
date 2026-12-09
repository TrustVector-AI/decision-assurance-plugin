"""Regression tests for the six code-review findings fixed in 0.3.1."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

from schemas import CostModel, DecisionRecord
from scripts import approver, decision_tree, learn, watch_common, watch_fetch, xlsx_export
from test_cost_engine import base_model

ROOT = Path(__file__).resolve().parents[1]


# 1. a null p linked to an assumption no longer crashes the engine

def _null_p_record() -> dict:
    return {
        "decision_id": "nullp", "as_of": "2026-12-08", "question": "q", "owner": "O",
        "options": [{"id": "A", "name": "a"}, {"id": "B", "name": "b"}],
        "uncertainties": [{"id": "U1", "name": "u", "p": None, "basis": "assumption",
                           "owner": "O", "who_can_confirm": "X", "evidence_needed": "e",
                           "assumption": "A1"}],
        "tree": [
            {"id": "D1", "type": "decision", "children": ["A", "B"]},
            {"id": "A", "type": "chance", "uncertainty": "U1", "children": ["Ay", "An"]},
            {"id": "Ay", "type": "terminal", "payoff_ref": "c.yaml#x"},
            {"id": "An", "type": "terminal", "payoff_ref": "c.yaml#y"},
            {"id": "B", "type": "terminal", "payoff_ref": "c.yaml#z"},
        ],
        "claims": [],
        "assumptions": [{"id": "A1", "text": "t", "owner": "O", "basis": "b",
                         "range": [0.3, 0.7], "who_can_confirm": "X"}],
    }


def test_null_p_with_linked_assumption_is_not_a_conflict():
    record = DecisionRecord.model_validate(_null_p_record())
    assert decision_tree.probability_conflicts(record) == []
    decision_tree.record_problems(record)   # must not raise


def test_null_p_run_stops_and_retires_the_previous_report(tmp_path):
    import yaml
    rec = tmp_path / "rec.yaml"
    rec.write_text(yaml.safe_dump(_null_p_record()))
    out = tmp_path / "out"
    out.mkdir()
    (out / "decision.md").write_text("old")
    done = subprocess.run([sys.executable, "-m", "scripts.decision_tree", str(rec), "--out", str(out)],
                          cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 1
    assert "Traceback" not in done.stderr
    assert not (out / "decision.md").exists()
    assert (out / "stopped.md").exists()


# 2. a sourced probability counts only when the quote states it

def _sourced(tmp_path, quote, rationale):
    data = _null_p_record()
    data["uncertainties"][0].update(p=0.4, basis="source:nist-800-53")
    del data["uncertainties"][0]["assumption"]
    record = DecisionRecord.model_validate(data)
    report = {"decision_id": "nullp", "as_of": "2026-12-08", "sources_checked_on": "2026-12-08",
              "verdicts": [{"claim_id": "U1", "verdict": "Supported", "source_id": "nist-800-53",
                            "tier": "T2", "url": "https://csrc.nist.gov/pubs/sp/800/53/r5/upd1/final",
                            "quote": quote, "source_version": "v", "rationale": rationale,
                            "retrieved_at": "2026-12-08T00:00:00Z",
                            "check_status": "machine-checked"}]}
    path = tmp_path / "factcheck.json"
    path.write_text(json.dumps(report))
    return decision_tree.supported_probabilities(record, path)


def test_probability_restated_only_in_rationale_is_not_evidence(tmp_path):
    ids, warnings = _sourced(tmp_path, "The rate is not given here.", "The source says 40%.")
    assert ids == set()
    assert not any("could not be read" in w for w in warnings)
    assert any("quote does not state p = 0.4" in w for w in warnings)


def test_probability_in_the_quote_is_evidence(tmp_path):
    ids, warnings = _sourced(tmp_path, "About 40% of programs are affected.", "Read in full.")
    assert not any("could not be read" in w for w in warnings)
    assert ids == {"U1"}


# 3. every page of GitHub issues is read

class _Done:
    def __init__(self, payload):
        self.returncode = 0
        self.stdout = json.dumps(payload).encode()


def _issue(n):
    return {"html_url": f"https://github.com/EXAMPLE/rules/issues/{n}",
            "updated_at": "2026-12-04T10:00:00Z", "title": f"t{n}", "body": "b"}


def test_poll_gh_reads_past_the_first_page():
    pages = {1: [_issue(n) for n in range(30)], 2: [_issue(n) for n in range(30, 45)]}
    seen_paths = []

    def run(command, **kwargs):
        path = command[-1]
        seen_paths.append(path)
        page = int(path.split("&page=")[1]) if "&page=" in path else 1
        return _Done(pages.get(page, []))

    state = {"gh": {}}
    new = watch_fetch.poll_gh([{"repo": "EXAMPLE/rules", "kinds": ["issues"]}], state,
                              "2026-12-05T11:47:00Z", run=run)
    assert len(new) == 45
    assert len(seen_paths) == 2
    assert state["gh"]["EXAMPLE/rules"]["since"] == "2026-12-05T11:47:00Z"


def test_poll_gh_keeps_since_when_a_later_page_fails():
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if len(calls) == 1:
            return _Done([_issue(n) for n in range(30)])
        failed = _Done([])
        failed.returncode = 1
        return failed

    state = {"gh": {"EXAMPLE/rules": {"seen": [], "since": "2026-12-01T00:00:00Z"}}}
    new = watch_fetch.poll_gh([{"repo": "EXAMPLE/rules", "kinds": ["issues"]}], state,
                              "2026-12-05T11:47:00Z", run=run)
    assert len(new) == 30
    assert state["gh"]["EXAMPLE/rules"]["since"] == "2026-12-01T00:00:00Z"


def test_gh_page_is_checked():
    assert watch_fetch.gh_issues_command("FedRAMP/rules", page=2)[-1].endswith("&page=2")
    with pytest.raises(watch_fetch.WatchError):
        watch_fetch.gh_issues_command("FedRAMP/rules", page=0)
    with pytest.raises(watch_fetch.WatchError):
        watch_fetch.gh_issues_command("FedRAMP/rules", page="2&x=1")


# 4. the commands tell the agent to give absolute report paths

@pytest.mark.parametrize("doc", ["commands/assure.md", "skills/decision-tree/SKILL.md",
                                 "commands/registry-refresh.md"])
def test_report_paths_are_absolute_in_the_instructions(doc):
    text = (ROOT / doc).read_text(encoding="utf-8")
    assert "absolute path" in text
    assert "under the current working directory" not in text


# 5. one approver test everywhere

@pytest.mark.parametrize("name", ["Ai", "Ai Tanaka", "Kai", "Jane Doe", "Jane Doe", "Aidan"])
def test_real_names_are_people_everywhere(name):
    assert approver.not_a_person(name) is None
    assert learn.is_person(name)
    assert watch_common.check_approver(name) == name


@pytest.mark.parametrize("name", ["Claude", "AI", "the AI", "AI assistant", "Claude AI", "an agent",
                                  "ChatGPT", "bot", "  ", "my model"])
def test_assistants_are_refused_everywhere(name):
    assert approver.not_a_person(name) is not None
    assert not learn.is_person(name)
    with pytest.raises(ValueError):
        watch_common.check_approver(name)


# 6. text from the YAML stays text in the spreadsheet

def test_yaml_text_starting_with_equals_is_not_a_formula(tmp_path):
    data = base_model()
    data["revenue"][0]["customer"] = '=HYPERLINK("http://example.invalid","x")'
    for scenario in data.get("scenarios", []):
        scenario["description"] = "=2+2"
    path = xlsx_export.export(CostModel.model_validate(data), tmp_path / "m.xlsx")
    book = load_workbook(path)
    lines, revenue = book["Lines"], book["Revenue"]
    assert revenue["B2"].value.startswith("=HYPERLINK") and revenue["B2"].data_type == "s"
    descriptions = [c for row in book["Inputs"].iter_rows() for c in row if c.value == "=2+2"]
    assert descriptions and all(c.data_type == "s" for c in descriptions)
    assert lines["I2"].data_type == "f"            # the module's own formulas stay formulas
    for row in book["Inputs"].iter_rows():
        for cell in row:
            assert cell.data_type != "f"
