"""rules_diff: pin gates, whole-record comparison, moves, document-level changes,
duplicates, late differences, newest release, tag checks. No network.

Every release here is a copy of the two-release EXAMPLE fixture in a temporary folder,
edited by the test. The command line is run only through `sandbox`, which points every
path at the temporary folder and makes any network call fail.
"""

import json
import shutil
from pathlib import Path

import pytest

from scripts import approver
from scripts import rules_diff as rd
from scripts import watch_common as wc
from scripts import watch_fetch as wf
from test_watch_fetch import Reply, Web, no_sleep

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "watch" / "rules"
OLD, NEW = "CR99.v01", "CR99.v02"
HOSTS = ["github.com", "raw.githubusercontent.com"]
KEP = "EXA-CSO-KEP"
FETCH = rd.fetch          # the real one: `sandbox` replaces rd.fetch while a command-line test runs


def raw(tag: str, name: str) -> str:
    return f"https://raw.githubusercontent.com/FedRAMP/rules/{tag}/{rd.SOURCES[name]}"


def copies(tmp_path, edit_old=None, edit_new=None) -> Path:
    """tmp/fedramp-rules with both fixture releases, each edited by the given function."""
    releases = tmp_path / "fedramp-rules"
    for tag, edit in ((OLD, edit_old), (NEW, edit_new)):
        shutil.copytree(FIXTURES / tag, releases / tag)
        if edit:
            doc = json.loads((releases / tag / rd.DATA_FILE).read_text())
            edit(doc)
            (releases / tag / rd.DATA_FILE).write_text(json.dumps(doc, indent=2))
    return releases


def downloaded(releases: Path, tag: str) -> dict:
    """Record the files now in the folder as a download: what `fetch` writes when the
    tag serves exactly these bytes."""
    served = {raw(tag, name): Reply((releases / tag / name).read_bytes()) for name in rd.SOURCES}
    (releases / tag / "manifest.json").unlink(missing_ok=True)
    for name in rd.SOURCES:
        (releases / tag / name).unlink()
    return FETCH(tag, HOSTS, releases, open_url=Web(served), sleep=no_sleep)


def rules(doc: dict) -> dict:
    return doc["FRR"]["EXA"]["data"]["all"]["CSO"]


# --- findings 2, 3, 10, 24: what a pin needs ------------------------------------------------


def test_a_downloaded_release_that_passes_every_check_is_pinned_with_a_record_of_the_checks(tmp_path):
    releases = copies(tmp_path)
    pin = rd.pin_release(OLD, "Jane Doe", releases, tmp_path / "pins.json")
    assert pin["release"] == OLD and pin["approved_by"] == "Jane Doe" and pin["overrides"] == []
    assert pin["checks"] == {"schema": {"checked": True, "problems": 0, "keywords_not_enforced": ["format"]},
                             "bytes_match_manifest": True, "diffs_matched": []}


def test_the_eval_scorer_can_still_pin_the_fixture_release(tmp_path):
    pin = rd.pin_release(OLD, "eval fixture", FIXTURES, tmp_path / "pins.json")
    assert pin["release"] == OLD and pin["approved_by"] == "eval fixture"


def test_pin_is_refused_when_the_schema_was_not_checked(tmp_path):
    releases, pins = copies(tmp_path), tmp_path / "pins.json"
    (releases / OLD / rd.SCHEMA_FILE).unlink()
    assert rd.check_schema(OLD, releases)["checked"] is False
    with pytest.raises(rd.RulesError, match="was not checked against its schema"):
        rd.pin_release(OLD, "Jane Doe", releases, pins)
    assert not pins.exists()
    # the override is explicit and is written into the pin
    pin = rd.pin_release(OLD, "Jane Doe", releases, pins, accept_unchecked_schema=True)
    assert pin["overrides"] == ["accept-unchecked-schema: pinned without a schema check"]
    assert pin["checks"]["schema"] == {"checked": False, "problems": 0, "keywords_not_enforced": []}


def test_the_override_does_not_let_a_schema_failure_through(tmp_path):
    releases = copies(tmp_path, edit_old=lambda doc: doc.pop("KSI"))
    downloaded(releases, OLD)
    with pytest.raises(rd.RulesError, match="fails its own schema"):
        rd.pin_release(OLD, "Jane Doe", releases, tmp_path / "pins.json", accept_unchecked_schema=True)
    assert not (tmp_path / "pins.json").exists()


def test_pin_is_refused_without_a_manifest(tmp_path):
    releases = copies(tmp_path)
    (releases / OLD / "manifest.json").unlink()
    with pytest.raises(rd.RulesError, match="has no manifest.json"):
        rd.pin_release(OLD, "Jane Doe", releases, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_pin_is_refused_when_the_file_on_disk_is_not_the_file_that_was_downloaded(tmp_path):
    releases = copies(tmp_path)
    path = releases / OLD / rd.DATA_FILE
    path.write_bytes(path.read_bytes() + b"\n")          # still valid, still passes its schema
    assert rd.check_schema(OLD, releases)["problems"] == []
    with pytest.raises(rd.RulesError, match="is not the file that was downloaded"):
        rd.pin_release(OLD, "Jane Doe", releases, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_pin_is_refused_when_the_tag_served_other_bytes_later(tmp_path):
    releases = copies(tmp_path)
    moved = Web({raw(NEW, rd.DATA_FILE): Reply((FIXTURES / OLD / rd.DATA_FILE).read_bytes()),
                 raw(NEW, rd.SCHEMA_FILE): Reply((FIXTURES / NEW / rd.SCHEMA_FILE).read_bytes())})
    manifest = rd.fetch(NEW, HOSTS, releases, refresh=True, open_url=moved, sleep=no_sleep)
    assert [change["file"] for change in manifest["bytes_changed_at_tag"]] == [rd.DATA_FILE]
    with pytest.raises(rd.RulesError, match="changed after the first download"):
        rd.pin_release(NEW, "Jane Doe", releases, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_pin_is_refused_when_the_diff_on_disk_was_made_from_other_bytes(tmp_path):
    releases, pins = copies(tmp_path), tmp_path / "pins.json"
    diffs = tmp_path / "fedramp-rules-diff"               # the default: the folder beside the releases
    rd.write(rd.compare(OLD, NEW, releases), diffs)
    # the release is downloaded again and this time the tag serves a different file
    doc = json.loads((releases / NEW / rd.DATA_FILE).read_text())
    rules(doc)[KEP]["statement"] = "EXAMPLE: Providers MAY ignore this rule."
    (releases / NEW / rd.DATA_FILE).write_text(json.dumps(doc))
    downloaded(releases, NEW)
    with pytest.raises(rd.RulesError, match="CR99.v01__CR99.v02.json was made from other bytes"):
        rd.pin_release(NEW, "Jane Doe", releases, pins)
    assert not pins.exists()
    # after the diff is run again on the bytes now on disk, the pin goes through and says so
    rd.write(rd.compare(OLD, NEW, releases), diffs)
    assert rd.pin_release(NEW, "Jane Doe", releases, pins)["checks"]["diffs_matched"] == ["CR99.v01__CR99.v02.json"]


def test_every_failed_check_is_named_in_one_message(tmp_path):
    releases = copies(tmp_path)
    (releases / OLD / rd.SCHEMA_FILE).unlink()
    (releases / OLD / "manifest.json").unlink()
    with pytest.raises(rd.RulesError) as caught:
        rd.pin_release(OLD, "Jane Doe", releases, tmp_path / "pins.json")
    message = str(caught.value)
    assert message.startswith("CR99.v01 was not pinned. (1) release CR99.v01 was not checked against its schema")
    assert "(2) release CR99.v01 has no manifest.json" in message


@pytest.mark.parametrize("name", ["Claude", "the AI assistant", "agent", ""])
def test_pin_is_refused_for_an_approver_that_is_not_a_person(tmp_path, name):
    with pytest.raises(ValueError, match="approved by a person|person who approved"):
        rd.pin_release(OLD, name, copies(tmp_path), tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_fetch_sets_aside_a_download_that_is_not_json(tmp_path):
    page = Web({raw(NEW, rd.DATA_FILE): Reply(b"<html>Service unavailable</html>"),
                raw(NEW, rd.SCHEMA_FILE): Reply((FIXTURES / NEW / rd.SCHEMA_FILE).read_bytes())})
    with pytest.raises(rd.RulesError, match="is not the rules JSON"):
        rd.fetch(NEW, HOSTS, tmp_path, open_url=page, sleep=no_sleep)
    assert not (tmp_path / NEW / rd.DATA_FILE).exists() and not (tmp_path / NEW / "manifest.json").exists()
    assert (tmp_path / NEW / (rd.DATA_FILE + ".not-json")).read_bytes() == b"<html>Service unavailable</html>"
    with pytest.raises(rd.RulesError, match="is not downloaded"):
        rd.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")


# --- finding 5: the whole record is compared -------------------------------------------------


def test_fields_without_a_heading_are_compared_and_listed_under_other(tmp_path):
    def edit(doc):
        rules(doc)[KEP]["terms"] = ["Example Term"]
        rules(doc)[KEP]["zz_field_added_later"] = {"a": 1}

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    changed = {row["id"]: row for row in result["sections"]["rules"]["changed"]}
    assert sorted(changed) == ["EXA-CSO-CHG", KEP]                    # KEP was unchanged before
    assert changed[KEP]["categories"] == ["other"]
    assert changed[KEP]["changes"] == [
        {"field": "terms", "old": None, "new": ["Example Term"]},
        {"field": "zz_field_added_later", "old": None, "new": {"a": 1}},
    ]
    text = rd.render(result)
    assert "### Other changed fields (2)" in text                     # CHG (timeframe) and KEP
    assert '| `EXA-CSO-KEP` | terms | (none) | ["Example Term"] | (none) |' in text
    assert '| `EXA-CSO-KEP` | zz_field_added_later | (none) | {"a": 1} | (none) |' in text


def test_only_the_named_derived_fields_are_left_out(tmp_path):
    assert sorted(rd.IGNORED) == ["definition", "path", "timeframe_num", "timeframe_num_max",
                                  "timeframe_num_min", "timeframe_type"]
    # each of them is still compared under another name
    def edit(doc):
        doc["FRD"]["data"]["all"]["FRD-EXA"]["definition"] = "EXAMPLE definition, reworded."
        rules(doc)[KEP]["timeframe_num_max"] = 9

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    definition = result["sections"]["definitions"]["changed"][0]
    assert [(c["field"], c["new"]) for c in definition["changes"]] == [("statement", "EXAMPLE definition, reworded.")]
    kept = {row["id"]: row for row in result["sections"]["rules"]["changed"]}[KEP]
    assert kept["changes"] == [{"field": "timeframe", "old": None, "new": {"timeframe_num_max": 9}}]


def test_every_field_of_a_subset_is_compared(tmp_path):
    def edit(doc):
        doc["FRR"]["EXA"]["info"]["subsets"]["CSO"]["zz_new"] = True

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    row = {r["id"]: r for r in result["sections"]["scopes"]["changed"]}["FRR.EXA.subsets.CSO"]
    assert [c["field"] for c in row["changes"]] == ["applicability", "zz_new"]
    assert row["categories"] == ["applicability", "other"]


# --- finding 6: a record that moves ----------------------------------------------------------


def test_a_record_that_moves_is_reported_as_moved(tmp_path):
    def edit(doc):
        doc["FRR"]["EXA"]["data"]["20x"] = {"CSO": {KEP: rules(doc).pop(KEP)}}           # another bucket
        doc["KSI"]["NEW"] = {"id": "KSI-NEW", "name": "EXAMPLE new theme",
                             "indicators": doc["KSI"]["EXA"].pop("indicators")}          # another theme
        doc["CTL"]["AU"] = {"AC-02": doc["CTL"]["AC"].pop("AC-02")}                      # another family

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    moved = {row["id"]: row for row in result["sections"]["rules"]["changed"]}[KEP]
    assert moved["categories"] == ["moved"]
    assert moved["changes"] == [{"field": "bucket", "old": "all", "new": "20x"}]
    assert moved["old_path"] == '.FRR.EXA.data.all.CSO["EXA-CSO-KEP"]'
    assert moved["path"] == '.FRR.EXA.data.20x.CSO["EXA-CSO-KEP"]'
    indicator = result["sections"]["indicators"]["changed"][0]
    assert (indicator["id"], indicator["categories"]) == ("KSI-EXA-ONE", ["moved"])
    assert indicator["changes"] == [{"field": "theme", "old": "EXA", "new": "NEW"}]
    control = result["sections"]["controls"]["changed"][0]
    assert control["changes"] == [{"field": "family", "old": "AC", "new": "AU"}]
    text = rd.render(result)
    assert "### Moved to another process, bucket, subset, theme or family (1)" in text
    assert "| `EXA-CSO-KEP` | bucket | all | 20x | (none) |" in text
    assert "| `KSI-EXA-ONE` | theme | EXA | NEW |" in text and "| `AC-02` | family | AC | AU |" in text
    # the containers that appeared are document-level changes
    boxes = [(row["path"], row["change"], row["new"]) for row in result["document_changes"] if row.get("container")]
    assert boxes == [(".CTL.AU", "added", "1 record(s)"), (".FRR.EXA.data.20x", "added", "1 record(s)"),
                     (".KSI.NEW", "added", "1 record(s)")]


def test_a_change_and_a_move_together_list_the_change_first(tmp_path):
    def edit(doc):
        record = rules(doc).pop(KEP)
        record["force"] = "SHOULD"
        doc["FRR"]["EXA"]["data"]["all"]["TRC"] = {KEP: record}                          # another subset

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    row = {r["id"]: r for r in result["sections"]["rules"]["changed"]}[KEP]
    assert row["categories"] == ["class", "moved"]
    assert [c["field"] for c in row["changes"]] == ["force", "subset"]


# --- finding 5: what lies outside the records --------------------------------------------------


def test_document_level_changes_of_the_plain_fixture_pair():
    result = rd.compare(OLD, NEW, FIXTURES)
    assert result["document_changes"] == [
        {"path": ".info.last_updated", "change": "changed", "old": "2099-01-05", "new": "2099-02-01"},
        {"path": ".info.version", "change": "changed", "old": "01", "new": "02"},
    ]
    text = rd.render(result)
    assert "Document-level changes (outside the records): 2" in text
    assert "## Document-level changes (2)" in text
    assert "| `.info.version` | changed | 01 | 02 |" in text


def test_document_level_changes_cover_info_process_info_and_whole_sections(tmp_path):
    def edit_old(doc):
        doc["info"]["default_artifacts"] = {"FRR": ["EXAMPLE artifact"]}
        doc["OLD_SECTION"] = {"gone": True}
        doc["FRR"]["GON"] = {"info": {"name": "EXAMPLE removed process"},
                             "data": {"all": {"CSO": {"GON-CSO-ONE": {"name": "x", "statement": "EXAMPLE"}}}}}

    def edit_new(doc):
        doc["info"]["meta"]["generated"] = False
        doc["FRR"]["EXA"]["info"]["tag"] = "core"
        doc["FRR"]["EXA"]["info"]["name"] = "EXAMPLE Process, renamed"
        doc["KSI"]["EXA"]["name"] = "EXAMPLE theme, renamed"
        doc["NEW_SECTION"] = {"hello": [1, 2]}

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_old, edit_new))
    got = [(row["path"], row["change"], row["old"], row["new"]) for row in result["document_changes"]]
    assert got == [
        (".FRR.GON", "removed", "1 record(s)", None),
        (".FRR.EXA.info.name", "changed", "EXAMPLE Process", "EXAMPLE Process, renamed"),
        (".FRR.EXA.info.tag", "added", None, "core"),
        (".KSI.EXA.name", "changed", "EXAMPLE theme", "EXAMPLE theme, renamed"),
        (".NEW_SECTION", "added", None, {"hello": [1, 2]}),
        (".OLD_SECTION", "removed", {"gone": True}, None),
        (".info.default_artifacts", "removed", {"FRR": ["EXAMPLE artifact"]}, None),
        (".info.last_updated", "changed", "2099-01-05", "2099-02-01"),
        (".info.meta.generated", "added", None, False),
        (".info.version", "changed", "01", "02"),
    ]
    # the removed process's one rule is still listed where rules are listed
    assert [row["id"] for row in result["sections"]["rules"]["removed"]] == ["EXA-CSO-REM", "GON-CSO-ONE"]
    # effective dates and subsets stay in their own section and are not repeated here
    assert not [path for path, *_ in got if "effective" in path or "subsets" in path]


def test_records_and_outline_together_cover_the_whole_file():
    doc = wc.load_json(FIXTURES / NEW / rd.DATA_FILE)
    assert rd.outline(doc) == {
        "info": doc["info"],
        "FRD": {"info": {"name": "EXAMPLE Definitions"}},
        "FRR": {"EXA": {"info": {"name": "EXAMPLE Process", "short_name": "EXA"}}},
        "KSI": {"EXA": {"id": "KSI-EXA", "name": "EXAMPLE theme"}},
        "CTL": {"AC": {}},
    }
    assert rd.containers(doc) == {".FRD.data.all": 1, ".FRR.EXA.data.all.CSO": 3, ".FRR.EXA.data.all": 3,
                                  ".FRR.EXA": 3, ".KSI.EXA": 1, ".CTL.AC": 1}


def test_identical_releases_have_no_document_level_changes():
    result = rd.compare(OLD, OLD, FIXTURES)
    assert result["document_changes"] == [] and result["errors"] == [] and not rd.is_different(result)
    assert "Document-level changes (outside the records): 0" in rd.render(result)


def test_only_document_level_changes_still_count_as_a_difference(tmp_path):
    def edit(doc):
        doc["info"]["title"] = "EXAMPLE, retitled"

    releases = copies(tmp_path, edit_new=edit)
    shutil.rmtree(releases / OLD)
    shutil.copytree(FIXTURES / NEW, releases / OLD)                  # old and new differ only in info.title
    (releases / OLD / "manifest.json").unlink()
    result = rd.compare(OLD, NEW, releases)
    assert rd.is_empty(result["sections"]) and rd.is_different(result)
    text = rd.render(result)
    assert "No differences by identifier." in text and "## Document-level changes (1)" in text


# --- finding 13: duplicates ---------------------------------------------------------------------


def test_an_identifier_that_appears_twice_is_an_error_on_the_first_lines(tmp_path):
    def edit(doc):
        twin = dict(rules(doc)[KEP], statement="EXAMPLE: a second rule under the same identifier.")
        doc["FRR"]["EXA"]["data"]["20x"] = {"CSO": {KEP: twin}}

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    assert result["errors"] == [
        'release CR99.v02: the identifier `EXA-CSO-KEP` appears twice, at .FRR.EXA.data.all.CSO["EXA-CSO-KEP"] '
        'and at .FRR.EXA.data.20x.CSO["EXA-CSO-KEP"]; only the second was compared']
    lines = rd.render(result).splitlines()
    assert lines[0] == "# FedRAMP Consolidated Rules: CR99.v01 to CR99.v02"
    assert lines[2] == "**ERROR: " + result["errors"][0] + ".**"
    assert lines[4].startswith("**Do not rely on this comparison")


def test_a_json_key_that_appears_twice_is_an_error(tmp_path):
    releases = copies(tmp_path)
    path = releases / NEW / rd.DATA_FILE
    text = path.read_text()
    marker = '"EXA-CSO-ADD": {'
    assert text.count(marker) == 1
    twin = '"EXA-CSO-KEP": {"name": "Twin", "statement": "EXAMPLE: the same key again, with other words."}, '
    path.write_text(text.replace(marker, twin + marker))
    result = rd.compare(OLD, NEW, releases)
    assert result["errors"] == ["release CR99.v02: the key `EXA-CSO-KEP` appears 2 times inside one JSON "
                                "object; only the last one was read, so the others were not compared"]
    assert rd.render(result).splitlines()[2].startswith("**ERROR: release CR99.v02: the key `EXA-CSO-KEP`")
    with pytest.raises(rd.RulesError, match="appears 2 times"):
        rd.pin_release(NEW, "Jane Doe", releases, tmp_path / "pins.json")


# --- finding 12: differences beyond the first 300 characters --------------------------------------


def test_a_difference_after_300_characters_is_shown(tmp_path):
    shared = "EXAMPLE: " + "the same long opening words " * 14            # 9 + 28 * 14 = 401 characters

    def edit_old(doc):
        rules(doc)[KEP]["statement"] = shared + "and the OLD ending."

    def edit_new(doc):
        rules(doc)[KEP]["statement"] = shared + "and the NEW ending."

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_old, edit_new))
    row = [line for line in rd.render(result).splitlines() if line.startswith("| `EXA-CSO-KEP` | statement |")]
    assert len(row) == 1
    cells = [cell.strip() for cell in row[0].split("|")]
    # the texts part at character 409 ("OLD" / "NEW"), so the window starts at 349
    assert cells[3] == "[first 349 characters are the same] …" + shared[349:] + "and the OLD ending."
    assert cells[4] == "[first 349 characters are the same] …" + shared[349:] + "and the NEW ending."
    assert len(shared) == 401 and cells[3] != cells[4]


# --- finding 26: a list in another order ------------------------------------------------------------


def test_a_reordered_list_is_reported_as_order_only(tmp_path):
    def edit_old(doc):
        rules(doc)[KEP]["affects"] = ["Providers", "Agencies"]

    def edit_new(doc):
        rules(doc)[KEP]["affects"] = ["Agencies", "Providers"]

    result = rd.compare(OLD, NEW, copies(tmp_path, edit_old, edit_new))
    row = {r["id"]: r for r in result["sections"]["rules"]["changed"]}[KEP]
    assert row["categories"] == ["order"]                             # not "applicability"
    assert row["changes"] == [{"field": "affects", "old": ["Providers", "Agencies"],
                               "new": ["Agencies", "Providers"], "order_only": True}]
    text = rd.render(result)
    assert "### Same entries in a different order (1)" in text
    assert "### Changed applicability (1)" in text                    # only the subset's, as in the plain pair


# --- finding 15: which release is the newest ----------------------------------------------------------


def atom(*entries) -> bytes:
    body = "".join(
        f"<entry><id>tag:github.com,2008:Repository/1/{guid}</id><updated>{updated}</updated>"
        f'<link href="https://github.com/FedRAMP/rules/releases/tag/{link}"/><title>{title}</title></entry>'
        for title, link, guid, updated in entries)
    return ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">' + body + "</feed>").encode()


def newest(*entries) -> dict:
    return rd.latest_tag(HOSTS, open_url=Web({rd.FEED: Reply(atom(*entries))}), sleep=no_sleep)


def test_the_newest_release_is_the_highest_version_not_the_latest_timestamp():
    found = newest(("CR26.v32", "CR26.v32", "CR26.v32", "2026-12-04T09:00:00Z"),      # re-published later
                   ("CR26.v33", "CR26.v33", "CR26.v33", "2026-12-03T13:25:43Z"))
    assert (found["tag"], found["updated"]) == ("CR26.v33", "2026-12-03T13:25:43Z")
    assert newest(("a", "CR26.v9", "CR26.v9", "2026-01-02T00:00:00Z"),
                  ("b", "CR26.v10", "CR26.v10", "2026-01-01T00:00:00Z"))["tag"] == "CR26.v10"
    assert newest(("a", "2026.11.02.01", "2026.11.02.01", "2027-01-01T00:00:00Z"),
                  ("b", "CR26.v01", "CR26.v01", "2026-01-01T00:00:00Z"))["tag"] == "CR26.v01"


def test_the_tag_comes_from_the_link_and_id_not_from_the_title():
    found = newest(("CR99.v99", "2026", "2026", "2099-01-01T00:00:00Z"),                # title lies; tag is the moving one
                   ("Consolidated Rules, release 33", "CR26.v33", "CR26.v33", "2026-12-03T13:25:43Z"),
                   ("CR26.v40", "CR26.v40", "CR26.v41", "2026-12-05T00:00:00Z"))        # link and id disagree
    assert found["tag"] == "CR26.v33" and found["ignored"] == 1
    assert found["link"] == "https://github.com/FedRAMP/rules/releases/tag/CR26.v33"
    with pytest.raises(rd.RulesError, match="lists no dated release"):
        newest(("CR26.v33", "2026", "2026", "2026-12-03T13:25:43Z"))


def test_tag_order():
    tags = ["CR26.v33", "2026.11.02.01", "CR27.v01", "CR26.v9", "2026.11.02.02", "2025.12.31.99", "CR26.v100"]
    assert sorted(tags, key=rd.tag_order) == ["2025.12.31.99", "2026.11.02.01", "2026.11.02.02",
                                              "CR26.v9", "CR26.v33", "CR26.v100", "CR27.v01"]


# --- findings 22, 25: tags and the pinned release name ---------------------------------------------------


@pytest.mark.parametrize("tag", ["CR26.v33\n", "CR26.v33 ", "CR٢٦.v33", "CR26.v３３", "２０２６.11.02.01",
                                 "CR26.v33/../x", "CR26.v33?x", "2026.11.02.01\n"])
def test_a_tag_is_ascii_and_nothing_follows_it(tag):
    with pytest.raises(rd.RulesError, match="not a dated release tag"):
        rd.folder(tag)


@pytest.mark.parametrize("release", ["CR99.v01/../../../EVIL/repo/main", "CR99.v01\n", "main", "", None, 7])
def test_show_does_not_put_a_hand_edited_release_name_into_a_url(tmp_path, release):
    pins = tmp_path / "pins.json"
    pins.write_text(json.dumps({"fedramp_rules": {"release": release, "pinned_on": "2026-12-05",
                                                  "approved_by": "Jane Doe", "files": {rd.DATA_FILE: "sha256:00"}}}))
    web = Web({})
    found = rd.show("EXA-CSO-CHG", HOSTS, FIXTURES, pins, open_url=web, sleep=no_sleep)
    assert found["usable"] is False and "is not a release tag" in found["reason"]
    assert web.requests == []


# --- finding 11 and the exit codes, through the command line -------------------------------------------------


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Run `rd.main` with every path inside tmp_path and no way to reach the network."""
    releases, diffs, pins = tmp_path / "fedramp-rules", tmp_path / "fedramp-rules-diff", tmp_path / "pins.json"
    config = tmp_path / "feeds.yaml"
    config.write_text("allowed_hosts:\n  - github.com\n  - raw.githubusercontent.com\n")
    real = {name: getattr(rd, name) for name in ("fetch", "compare", "write", "pin_release", "show")}

    def no_network(*args, **kwargs):
        raise AssertionError("the test tried to use the network")

    real_get = wf.http_get

    def fake_web_only(url, hosts, **kwargs):
        if kwargs.get("open_url") is None:                 # the real opener: never in a test
            no_network()
        return real_get(url, hosts, **kwargs)

    monkeypatch.setattr(wf, "http_get", fake_web_only)
    monkeypatch.setattr(rd, "latest_tag", no_network)
    monkeypatch.setattr(rd, "fetch", lambda tag, hosts, **kw: real["fetch"](tag, hosts, releases, open_url=no_network))
    monkeypatch.setattr(rd, "compare", lambda old, new: real["compare"](old, new, releases))
    monkeypatch.setattr(rd, "write", lambda result: real["write"](result, diffs))
    monkeypatch.setattr(rd, "pin_release", lambda tag, who, **kw: real["pin_release"](tag, who, releases, pins, **kw))
    monkeypatch.setattr(wc, "pinned", lambda kind, path=pins: wc.load_pins(pins).get(kind))
    # The person at the terminal who types `pin <tag>` (tests/test_approval_gate.py tests the real one).
    monkeypatch.setattr(approver, "confirm_by_person", lambda action, target: f"{action} {target}")

    def run(*argv):
        return rd.main(["--config", str(config), *argv])

    run.releases, run.diffs, run.pins = releases, diffs, pins
    return run


def test_run_prints_the_schema_result_for_both_releases(sandbox, tmp_path, capsys):
    copies(tmp_path)
    assert sandbox("run", "--old", OLD, "--new", NEW) == rd.EXIT_DIFFERENT
    out = capsys.readouterr().out
    line = "passed the enforced keywords only; schema keywords not enforced by this checker: format"
    assert f"schema check, CR99.v01: {line}" in out and f"schema check, CR99.v02: {line}" in out
    assert "Document-level changes: 2" in out and "The pin was not moved." in out
    assert not sandbox.pins.exists()


def test_run_returns_1_and_prints_the_problems_when_a_release_fails_its_schema(sandbox, tmp_path, capsys):
    releases = copies(tmp_path, edit_new=lambda doc: doc.pop("KSI"))
    downloaded(releases, NEW)
    assert sandbox("run", "--old", OLD, "--new", NEW) == rd.EXIT_ERROR
    captured = capsys.readouterr()
    assert "schema check, CR99.v02: 1 problem(s)" in captured.out
    assert "  $: missing required property 'KSI'" in captured.out
    assert "fails its own schema" in captured.err
    assert (sandbox.diffs / "CR99.v01__CR99.v02.md").is_file()          # the diff is still written
    assert sandbox("diff", OLD, NEW) == rd.EXIT_ERROR


def test_diff_returns_1_when_an_identifier_appears_twice(sandbox, tmp_path, capsys):
    def edit(doc):
        doc["FRR"]["EXA"]["data"]["20x"] = {"CSO": {KEP: dict(rules(doc)[KEP])}}

    copies(tmp_path, edit_new=edit)
    assert sandbox("diff", OLD, NEW) == rd.EXIT_ERROR
    assert "error: release CR99.v02: the identifier `EXA-CSO-KEP` appears twice" in capsys.readouterr().err
    assert (sandbox.diffs / "CR99.v01__CR99.v02.md").read_text().splitlines()[2].startswith("**ERROR: ")


def test_diff_exit_codes_for_same_and_different(sandbox, tmp_path):
    copies(tmp_path)
    assert sandbox("diff", OLD, NEW) == rd.EXIT_DIFFERENT
    assert sandbox("diff", OLD, OLD) == rd.EXIT_SAME


def test_pin_command_refuses_and_names_the_reason_then_pins_with_the_recorded_override(sandbox, tmp_path, capsys):
    releases = copies(tmp_path)
    (releases / OLD / rd.SCHEMA_FILE).unlink()
    assert sandbox("pin", OLD, "--approved-by", "Jane Doe") == rd.EXIT_ERROR
    assert "was not checked against its schema" in capsys.readouterr().err
    assert sandbox("pin", OLD, "--approved-by", "Claude", "--accept-unchecked-schema") == rd.EXIT_ERROR
    assert "a pin is approved by a person" in capsys.readouterr().err
    assert not sandbox.pins.exists()
    assert sandbox("pin", OLD, "--approved-by", "Jane Doe", "--accept-unchecked-schema") == rd.EXIT_SAME
    assert "override recorded in the pin: accept-unchecked-schema" in capsys.readouterr().out
    assert json.loads(sandbox.pins.read_text())["fedramp_rules"]["overrides"] == [
        "accept-unchecked-schema: pinned without a schema check"]
