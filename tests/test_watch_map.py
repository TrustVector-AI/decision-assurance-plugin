"""watch_map: what rests on a registry entry, and first guesses for inbox items."""

import json
from pathlib import Path

from schemas.registry import load_registry
from scripts import watch_fetch as wf
from scripts import watch_map as wm

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = load_registry()
FEEDS = wm.feed_registry_ids(wf.load_config())


def test_rev5_closeout_notice_is_guessed_as_fedramp_deadlines():
    item = {"feed": "fedramp-notices", "title": "Announcing FedRAMP Rev5 Program Closeout Initiatives",
            "summary": "This notice describes initiatives for closing out all outstanding FedRAMP Rev5 Certifications."}
    guess = wm.suggest(item, FEEDS, REGISTRY)
    assert guess[0] == "fedramp-deadlines" and "fedramp-notices" in guess


def test_release_feeds_map_to_their_registry_entries():
    rules = wm.suggest({"feed": "fedramp-rules-releases", "title": "CR26.v33", "summary": ""}, FEEDS, REGISTRY)
    assert rules == ["fedramp-cr26", "fedramp-rules-repo"]
    ism = wm.suggest({"feed": "asd-ism-oscal-releases", "title": "v2026.09.4", "summary": ""}, FEEDS, REGISTRY)
    assert ism == ["asd-ism-oscal", "asd-ism", "asd-irap", "asd-ism-oscal-mirror"]
    assert wm.suggest({"feed": "unknown", "title": "Published a new blog post", "summary": ""}, FEEDS, REGISTRY) == []


def test_impact_lists_deadlines_and_eval_cases_for_fedramp_deadlines():
    result = wm.impact(["fedramp-deadlines", "no-such-entry"], REGISTRY)
    assert result["unknown_ids"] == ["no-such-entry"] and result["registry_ids"] == ["fedramp-deadlines"]
    assert "rev5-new-applications-close" in [d["id"] for d in result["deadlines"]]
    assert all(d["source"] == "fedramp-deadlines" for d in result["deadlines"])
    assert 1 in [case["case"] for case in result["eval_cases"]]


def test_impact_finds_cost_lines_verdicts_and_records_in_a_folder(tmp_path):
    (tmp_path / "costs").mkdir()
    (tmp_path / "decision.yaml").write_text("decision_id: example-one\noptions: []\n")
    (tmp_path / "costs" / "A.yaml").write_text(
        "lines:\n  - id: L01\n    anchor: bls-oews\n  - id: L02\n    anchor: gsa-calc\n  - id: L03\n    assumption: A1\n")
    (tmp_path / "reports" / "example-one").mkdir(parents=True)
    (tmp_path / "reports" / "example-one" / "factcheck.json").write_text(json.dumps({
        "decision_id": "example-one",
        "verdicts": [{"claim_id": "C1", "verdict": "Contradicted", "source_id": "fedramp-deadlines"},
                     {"claim_id": "C2", "verdict": "Supported", "source_id": "omb-m-24-15"}]}))
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "fixtures" / "ignored.yaml").write_text("decision_id: ignored\noptions: []\n")
    result = wm.impact(["bls-oews", "fedramp-deadlines"], REGISTRY, folder=tmp_path)
    assert result["cost_lines"] == [{"path": "costs/A.yaml", "line": "L01", "anchor": "bls-oews"}]
    assert [(v["claim_id"], v["verdict"]) for v in result["verdicts"]] == [("C1", "Contradicted")]
    assert result["decision_records_in_folder"] == [{"decision_id": "example-one", "path": "decision.yaml"}]
    text = wm.render(result)
    assert "costs/A.yaml line L01  [bls-oews]" in text and "example-one C1: Contradicted" in text


def test_the_skill_names_this_script_and_never_applies_the_patch():
    skill = (ROOT / "skills" / "regulatory-watch" / "SKILL.md").read_text()
    assert "scripts.watch_map" in skill
    for needle in ("Never apply the patch", "Never run `pin`", "comment close date",
                   "Program change (paths, classes, closeouts)", "IRAP scope", "MIRROR COPY"):
        assert needle in skill, needle


# --- item 18 and the two later items ----------------------------------------------------------

import pytest  # noqa: E402

CASES_TEXT = """\
cases:
  - id: 1
    kind: fact-check
    claim: one
    registry_ids: ["Fedramp-Deadlines "]
    expected: {verdict: Contradicted}
  - id: 2
    kind: fact-check
    claim: two
    registry_ids: [omb-m-24-15]
    must_cite_registry_id: fedramp-deadlines
    expected: {verdict: Supported}
  - id: 3
    kind: watch-classify
    input: three
    expected: {type: Program change, registry_id: fedramp-deadlines}
  - id: 4
    kind: fail-closed
    input: four
    expected: {every_verdict: Unverifiable}
    basis: "The skill maps this notice to fedramp-deadlines."
  - id: 5
    kind: fact-check
    claim: five
    registry_ids: [asd-ism-oscal]
    expected: {verdict: Unverifiable}
    notes: "See https://example.gov/fedramp-deadlines-archive and fedramp-deadlines-old."
"""


def cases_file(tmp_path, text=CASES_TEXT):
    path = tmp_path / "cases.yaml"
    path.write_text(text)
    return path


def test_an_eval_case_is_found_wherever_it_names_the_id(tmp_path):
    result = wm.impact(["fedramp-deadlines"], REGISTRY, cases_path=cases_file(tmp_path))
    assert [(c["case"], c["found_in"]) for c in result["eval_cases"]] == [
        (1, ["registry_ids"]), (2, ["must_cite_registry_id"]), (3, ["expected.registry_id"]), (4, ["basis"])]
    assert result["eval_cases"][2] == {
        "case": 3, "kind": "watch-classify", "input": "three",
        "expected": {"type": "Program change", "registry_id": "fedramp-deadlines"},
        "registry_ids": ["fedramp-deadlines"], "found_in": ["expected.registry_id"]}
    # a longer id that starts the same way is another entry
    assert wm.impact(["asd-ism"], REGISTRY, cases_path=cases_file(tmp_path))["eval_cases"] == []
    assert [c["case"] for c in wm.impact(["asd-ism-oscal"], REGISTRY,
                                         cases_path=cases_file(tmp_path))["eval_cases"]] == [5]


def test_the_real_eval_cases_15_and_8_are_found():
    found = {c["case"]: c for c in wm.impact(["fedramp-deadlines", "omb-m-24-15"], REGISTRY)["eval_cases"]}
    assert "expected.registry_id" in found[15]["found_in"]
    assert "must_cite_registry_id" in found[8]["found_in"]


def test_ids_are_matched_whatever_their_case_or_spacing():
    result = wm.impact([" Fedramp-Deadlines ", "BLS-OEWS", "No-Such Entry "], REGISTRY)
    assert result["registry_ids"] == ["bls-oews", "fedramp-deadlines"]
    assert result["unknown_ids"] == ["No-Such Entry"]


def test_a_rules_release_lists_the_deadlines_read_from_the_deadlines_page():
    from_page = [d.id for d in REGISTRY.deadlines if d.source == "fedramp-deadlines"]
    assert "rev5-new-applications-close" in from_page
    for asked in (["fedramp-cr26"], ["fedramp-rules-repo"]):
        rows = wm.impact(asked, REGISTRY)["deadlines"]
        assert [d["id"] for d in rows] == from_page
        assert all(d["source"] == "fedramp-deadlines" and d["listed_because_of"] == asked for d in rows)
        assert f"[fedramp-deadlines, whose dates come from {asked[0]}]" in wm.render(wm.impact(asked, REGISTRY))
    assert all("listed_because_of" not in d for d in wm.impact(["fedramp-deadlines"], REGISTRY)["deadlines"])
    assert all(d["source"] == "fedramp-notices" for d in wm.impact(["fedramp-notices"], REGISTRY)["deadlines"])


def folder_with_everything(tmp_path):
    (tmp_path / "costs").mkdir()
    (tmp_path / "decision.yaml").write_text(
        "decision_id: d1\noptions:\n  - id: A\n    cost_ref: costs/A.yml\n"
        "uncertainties:\n  - id: U1\n    basis: source:fedramp-deadlines\n  - id: U2\n    basis: assumption\n")
    (tmp_path / "unrelated.yaml").write_text(
        "decision_id: d-unrelated\noptions: []\nuncertainties:\n  - id: U1\n    basis: source:omb-m-24-15\n")
    (tmp_path / "costs" / "A.yml").write_text("lines:\n  - id: L01\n    anchor: bls-oews\n")
    (tmp_path / "costs" / "B.yaml").write_text(
        "lines:\n  - id: L01\n    anchor: BLS-OEWS\n  - id: L02\n    anchor: 'bls-oews '\n  - id: L03\n    anchor: gsa-calc\n")
    deep = tmp_path / "reports" / "acme" / "2026-12-05"
    deep.mkdir(parents=True)
    page = REGISTRY.entry("fedramp-deadlines").url
    (deep / "factcheck.json").write_text(json.dumps({"decision_id": "d1", "verdicts": [
        {"claim_id": "C1", "verdict": "Supported", "source_id": "fedramp-deadlines", "url": page}]}))
    (deep / "factcheck-g2.json").write_text(json.dumps({"decision_id": "d2", "verdicts": [
        {"claim_id": "C2", "verdict": "Outdated", "source_id": None, "url": page + "rev5/?x=1#top"},
        {"claim_id": "C3", "verdict": "Supported", "source_id": None, "url": "https://example.gov/elsewhere"},
        {"claim_id": "C4", "verdict": "Supported", "source_id": "omb-m-24-15", "url": page},
        {"claim_id": "C5", "verdict": "Unverifiable", "source_id": None, "url": None}]}))
    (deep / "verification-log.json").write_text(json.dumps({"decision_id": "d1", "verdicts": [
        {"claim_id": "C9", "verdict": "Supported", "source_id": "fedramp-deadlines"}]}))
    return tmp_path


def test_the_folder_scan_reads_yml_nested_reports_and_verdicts_without_a_source_id(tmp_path):
    result = wm.impact(["fedramp-deadlines", "bls-oews"], REGISTRY, folder=folder_with_everything(tmp_path))
    assert result["cost_lines"] == [
        {"path": "costs/A.yml", "line": "L01", "anchor": "bls-oews"},
        {"path": "costs/B.yaml", "line": "L01", "anchor": "bls-oews"},
        {"path": "costs/B.yaml", "line": "L02", "anchor": "bls-oews"}]
    assert [(v["claim_id"], v["matched_by"], v["registry_id"], v["path"]) for v in result["verdicts"]] == [
        ("C2", "url", "fedramp-deadlines", "reports/acme/2026-12-05/factcheck-g2.json"),
        ("C1", "source_id", "fedramp-deadlines", "reports/acme/2026-12-05/factcheck.json")]
    assert result["verdicts"][0]["source_id"] is None
    assert "d2 C2: Outdated  [fedramp-deadlines, matched by the address it quotes]" in wm.render(result)


def test_only_the_decision_records_that_cite_the_ids_are_listed(tmp_path):
    result = wm.impact(["fedramp-deadlines", "bls-oews"], REGISTRY, folder=folder_with_everything(tmp_path))
    assert result["decision_records_in_folder"] == [
        {"decision_id": "d1", "path": "decision.yaml"}, {"decision_id": "d-unrelated", "path": "unrelated.yaml"}]
    assert result["decision_records_citing"] == [{
        "decision_id": "d1", "path": "decision.yaml", "registry_ids": ["bls-oews", "fedramp-deadlines"],
        "cited_in": ["uncertainties.U1.basis: source:fedramp-deadlines",
                     "cost model costs/A.yml line L01: anchor bls-oews",
                     "verdict C1 in reports/acme/2026-12-05/factcheck.json: fedramp-deadlines"]}]
    text = wm.render(result)
    assert "Decision records in this folder that cite them (1 of 2 found):\n  d1  decision.yaml\n" in text
    assert "d-unrelated" not in text

    nothing = wm.impact(["gao-schedule"], REGISTRY, folder=tmp_path)
    assert nothing["decision_records_citing"] == []
    assert ("Decision records in this folder that cite them (0 of 2 found):\n"
            "  none cite these (2 decision record(s) found in this folder)") in wm.render(nothing)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert "none cite these (no decision record was found in this folder)" in wm.render(
        wm.impact(["gao-schedule"], REGISTRY, folder=empty))


def test_a_file_with_a_repeated_key_is_listed_as_not_read(tmp_path):
    (tmp_path / "costs").mkdir()
    (tmp_path / "costs" / "A.yaml").write_text("lines:\n  - id: L01\n    anchor: gsa-calc\n    anchor: bls-oews\n")
    (tmp_path / "broken.yml").write_text("a: [1, 2\nb: 3\n")
    (tmp_path / "factcheck.json").write_text("<html>")
    (tmp_path / "good.yaml").write_text("lines:\n  - id: L07\n    anchor: bls-oews\n")
    result = wm.impact(["bls-oews"], REGISTRY, folder=tmp_path)
    assert result["cost_lines"] == [{"path": "good.yaml", "line": "L07", "anchor": "bls-oews"}]
    assert [entry["path"] for entry in result["not_read"]] == ["broken.yml", "costs/A.yaml", "factcheck.json"]
    reasons = {entry["path"]: entry["reason"] for entry in result["not_read"]}
    assert reasons["costs/A.yaml"].startswith(
        "a key is named twice (duplicate key 'anchor' at line 4 (first used at line 3)")
    assert reasons["broken.yml"].startswith("not YAML that can be parsed (")
    assert reasons["factcheck.json"].startswith("not JSON that can be parsed (")
    text = wm.render(result)
    assert "NOT READ (3): these files could not be read" in text
    assert "  costs/A.yaml: a key is named twice (duplicate key 'anchor' at line 4" in text


def test_an_eval_cases_file_with_a_repeated_key_is_an_error(tmp_path, monkeypatch, capsys):
    bad = cases_file(tmp_path, CASES_TEXT + "cases: []\n")
    with pytest.raises(ValueError, match="was not read: a key is named twice .duplicate key 'cases'"):
        wm.impact(["fedramp-deadlines"], REGISTRY, cases_path=bad)
    real = wm.impact
    monkeypatch.setattr(wm, "impact", lambda ids, registry, folder=None: real(ids, registry, bad, folder))
    assert wm.main(["--registry-ids", "fedramp-deadlines", "--folder", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "watch_map: the eval cases file" in captured.err
    assert "duplicate key 'cases'" in captured.err and "Traceback" not in captured.err


def test_registry_ids_needs_a_folder_and_the_folder_must_exist(tmp_path, capsys):
    with pytest.raises(SystemExit) as stopped:
        wm.main(["--registry-ids", "bls-oews"])
    assert stopped.value.code == 2
    assert "--registry-ids needs --folder" in capsys.readouterr().err
    assert wm.main(["--registry-ids", "bls-oews", "--folder", str(tmp_path / "missing")]) == 1
    assert "is not a folder" in capsys.readouterr().err
    assert wm.main(["--registry-ids", "bls-oews", "--folder", str(tmp_path), "--json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["folder"] == str(tmp_path) and printed["registry_ids"] == ["bls-oews"]


@pytest.mark.parametrize(
    "title, first",
    [
        ("FedRAMP moves two deadlines for Rev5 providers", ["fedramp-deadlines"]),
        ("Grace periods extended to 2029", ["fedramp-deadlines"]),
        ("New effective dates for Class B", ["fedramp-deadlines", "fedramp-cr26", "fedramp-rules-repo"]),
        ("FedRAMP is no longer accepting Rev5 packages", ["fedramp-deadlines"]),
        ("RFC 0033 opens for comment", ["fedramp-notices"]),
        ("Added RFCs 0026-0030 related to Rev5 updates", ["fedramp-notices"]),
        ("Outcomes of RFC-0031", ["fedramp-notices"]),
        ("Request For Comments on agency use", ["fedramp-notices"]),
        ("Published NTC-0017 and the VDR/VER Migration Resources page.", ["fedramp-notices"]),
        ("Emergency Directive 27-01", ["cisa-bod"]),
        ("ISM baseline for PROTECTED updated", ["asd-ism"]),
        ("FedRAMP Moderate baseline updated", ["nist-800-53"]),
        ("SP 800-53 Release 5.2.0", ["nist-800-53"]),
        ("Published a new blog post", []),
    ],
)
def test_suggest_reads_plurals_and_other_endings(title, first):
    guess = wm.suggest({"feed": "fedramp-changelog", "title": title, "summary": ""}, FEEDS, REGISTRY)
    assert guess == first + ["fedramp-changelog-rss"]


def test_suggest_for_issues_of_a_repository_and_for_an_item_with_missing_fields():
    assert wm.suggest({"feed": "gh-issues:FedRAMP/rules", "title": "Typos", "summary": None},
                      FEEDS, REGISTRY) == ["fedramp-rules-repo"]
    assert wm.suggest({"feed": "gh-issues:FedRAMP/2026", "title": "Typos"}, FEEDS, REGISTRY) == []
    assert wm.suggest({"title": None, "feed": None}, FEEDS, REGISTRY) == []
    assert wm.suggest({}, FEEDS, REGISTRY) == []


ITEM = {"feed": "fedramp-notices", "published": "2026-12-01", "title": "Grace periods extended",
        "guid": "g1", "summary": ""}
GUESS = [{"feed": "fedramp-notices", "published": "2026-12-01", "title": "Grace periods extended", "guid": "g1",
          "suggested_registry_ids": ["fedramp-deadlines", "fedramp-notices", "fedramp-notices-rss"]}]


@pytest.mark.parametrize("content", [ITEM, [ITEM], {"items": [ITEM]}])
def test_suggest_accepts_one_item_a_list_or_an_inbox_object(tmp_path, capsys, content):
    path = tmp_path / "inbox.json"
    path.write_text(json.dumps(content))
    assert wm.main(["--suggest", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == GUESS


def test_suggest_prints_an_item_that_lacks_fields(tmp_path, capsys):
    path = tmp_path / "inbox.json"
    path.write_text(json.dumps({"title": "RFC 0040"}))
    assert wm.main(["--suggest", str(path)]) == 0
    assert capsys.readouterr().out == "[None] RFC 0040\n    guess: fedramp-notices\n"


@pytest.mark.parametrize(
    "text, message",
    [
        ('"just text"', "it holds a str, not an item, a list of items or an object with an `items` list"),
        ("5", "it holds a int, not an item"),
        ('{"items": 3}', "its `items` is not a list"),
        ("[1]", "item 1 is a int, not an object"),
        ('[{"title": "x"}, "y"]', "item 2 is a str, not an object"),
        ('{"etag": "abc"}', "it holds one object that has no title, guid or feed"),
        ("<html>", "is not an inbox file"),
    ],
)
def test_suggest_says_plainly_when_the_file_is_not_an_inbox(tmp_path, capsys, text, message):
    path = tmp_path / "inbox.json"
    path.write_text(text)
    assert wm.main(["--suggest", str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and message in captured.err and "Traceback" not in captured.err
    assert captured.err.startswith(f"watch_map: {path} is not an inbox file: ")


def test_suggest_with_a_missing_file_is_exit_1(tmp_path, capsys):
    assert wm.main(["--suggest", str(tmp_path / "none.json")]) == 1
    assert "could not be opened (FileNotFoundError" in capsys.readouterr().err
