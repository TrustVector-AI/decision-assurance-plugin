"""ism_diff: what a fetch keeps, pin gates, whole-control comparison, group text,
catalog-level changes, duplicates, late differences, newest release. No network.

Every release here is a copy of the two-release EXAMPLE fixture in a temporary folder,
edited by the test. The command line is run only through `sandbox`, which points every
path at the temporary folder and makes any real network call fail.
"""

import json
import shutil
from pathlib import Path

import pytest

from scripts import approver
from scripts import ism_diff as im
from scripts import watch_common as wc
from scripts import watch_fetch as wf
from test_ism_diff import FIXTURES, HOSTS, NEW, OLD, net, official
from test_watch_fetch import Reply, Web, no_sleep

FETCH = im.fetch          # the real one: `sandbox` replaces im.fetch while a command-line test runs
HTML = b"<html><body>Access denied</body></html>"
TOPIC = "Guidelines for examples > Example section > Example topic"


def topic(doc: dict) -> dict:
    return doc["catalog"]["groups"][0]["groups"][0]["groups"][0]


def control(doc: dict, identifier: str) -> dict:
    return next(item for item in topic(doc)["controls"] if item["id"] == identifier)


def statement(doc: dict, identifier: str) -> dict:
    return control(doc, identifier)["parts"][0]


def place(releases: Path, version: str, edit=None, source: str | None = None) -> Path:
    """Put one fixture release in `releases` as a user would place it by hand (edited by
    `edit`), and let `fetch` record it. Nothing is requested: every file is on disk."""
    shutil.rmtree(releases / version, ignore_errors=True)
    shutil.copytree(FIXTURES / (source or version), releases / version)
    if edit:
        path = releases / version / im.CATALOG
        doc = json.loads(path.read_text())
        edit(doc)
        path.write_text(json.dumps(doc, indent=1))
    FETCH(version, HOSTS, releases, open_url=Web({}), sleep=no_sleep)
    return releases


def copies(tmp_path, edit_old=None, edit_new=None) -> Path:
    releases = tmp_path / "ism"
    place(releases, OLD, edit_old)
    return place(releases, NEW, edit_new)


def changed(result: dict) -> dict:
    return {row["ism_id"]: row for row in result["diff"]["changed"]}


# --- finding 4 (P7): a reply that is not a catalog -------------------------------------------


@pytest.mark.parametrize("body, why", [(HTML, "not JSON"), (b'{"error": "not found"}', "not an OSCAL catalog"),
                                       (b"", "not JSON")])
def test_a_reply_that_is_not_a_catalog_is_a_failed_fetch_and_is_not_kept(tmp_path, body, why):
    web = net()
    web.pages[official(NEW, im.CATALOG)] = Reply(body)                 # status 200, wrong content
    manifest = im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=web, sleep=no_sleep)
    entry = manifest["files"][im.CATALOG]["authoritative"]
    assert "sha256" not in entry and why in entry["error"]
    assert "kept as ISM_catalog.json.rejected, not as ISM_catalog.json" in entry["error"]
    assert manifest["authoritative_files"] == [] and len(manifest["mirror_files"]) == 9
    assert not (tmp_path / NEW / im.CATALOG).exists() and not (tmp_path / NEW / (im.CATALOG + ".part")).exists()
    assert (tmp_path / NEW / (im.CATALOG + ".rejected")).read_bytes() == body
    assert "not attempted" in manifest["files"][im.resolved_name("PROTECTED")]["authoritative"]["error"]
    assert im.load_release(NEW, tmp_path)["source"] == "mirror"
    with pytest.raises(im.IsmError, match="use --from-mirror"):
        im.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")

    # It is not "already on disk": the next fetch asks cyber.gov.au again, and this time gets it.
    again = net()
    manifest = im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=again, sleep=no_sleep)
    assert official(NEW, im.CATALOG) in [request.full_url for request in again.requests]
    assert manifest["authoritative_files"] == sorted(im.artifact_names()) and manifest["mismatches"] == []
    assert (tmp_path / NEW / (im.CATALOG + ".rejected")).read_bytes() == body      # the evidence stays


def test_a_mirror_reply_that_is_not_a_catalog_is_not_kept_either(tmp_path):
    web = net()
    web.pages[im.MIRROR.format(version=NEW, name=im.CATALOG)] = Reply(HTML)
    manifest = im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=web, sleep=no_sleep)
    assert im.CATALOG not in manifest["mirror_files"] and len(manifest["mirror_files"]) == 8
    assert manifest["files"][im.CATALOG]["hashes_match"] is None
    assert not (tmp_path / NEW / "mirror" / im.CATALOG).exists()


def test_a_file_placed_by_hand_that_is_not_a_catalog_is_set_aside(tmp_path):
    shutil.copytree(FIXTURES / NEW, tmp_path / NEW)
    name = im.resolved_name("PROTECTED")
    (tmp_path / NEW / name).write_bytes(HTML)                           # a saved error page
    manifest = im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=net(official_ok=False), sleep=no_sleep)
    assert manifest["rejected"] == [name]
    assert name not in manifest["authoritative_files"] and len(manifest["authoritative_files"]) == 8
    assert "note" not in manifest["files"][name]["authoritative"]      # not "already on disk"
    assert not (tmp_path / NEW / name).exists()
    assert (tmp_path / NEW / (name + ".rejected")).read_bytes() == HTML


# --- findings 4, 24: what a pin needs --------------------------------------------------------


def test_a_recorded_cyber_gov_au_copy_is_pinned_with_a_record_of_the_checks(tmp_path):
    releases = place(tmp_path / "ism", NEW)
    pin = im.pin_release(NEW, "Jane Doe", releases, tmp_path / "pins.json")
    assert pin["release"] == NEW and pin["overrides"] == []
    assert pin["checks"] == {"catalog_parses": True, "metadata_version": "2099.06.2",
                             "authoritative_copy": "placed by hand, recorded as already on disk",
                             "bytes_match_manifest": True, "diffs_matched": [], "copy": "cyber.gov.au"}
    im.fetch(OLD, HOSTS, releases, open_url=net(OLD), sleep=no_sleep)
    pin = im.pin_release(OLD, "Jane Doe", releases, tmp_path / "pins.json")
    assert pin["checks"]["authoritative_copy"] == "downloaded from cyber.gov.au by this script"
    assert pin["previous_release"] == NEW and [entry["release"] for entry in pin["history"]] == [NEW]


def test_pin_is_refused_without_a_manifest(tmp_path):
    shutil.copytree(FIXTURES / NEW, tmp_path / NEW)                     # placed, never recorded
    with pytest.raises(im.IsmError, match="there is no manifest.json for v2099.06.2"):
        im.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_pin_is_refused_when_the_catalog_changed_after_it_was_recorded(tmp_path):
    releases = place(tmp_path / "ism", NEW)
    path = releases / NEW / im.CATALOG
    path.write_bytes(path.read_bytes() + b" ")                          # still a valid catalog
    with pytest.raises(im.IsmError, match="ISM_catalog.json on disk .* is not the file manifest.json recorded"):
        im.pin_release(NEW, "Jane Doe", releases, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_fetching_again_does_not_turn_a_changed_file_into_a_recorded_one(tmp_path):
    releases = place(tmp_path / "ism", NEW)
    path = releases / NEW / im.CATALOG
    doc = json.loads(path.read_text())
    statement(doc, "ism-9001")["prose"] = "EXAMPLE: quietly reworded on disk."
    path.write_text(json.dumps(doc))
    for _ in range(2):                                                  # however often it is run
        manifest = im.fetch(NEW, HOSTS, releases, open_url=Web({}), sleep=no_sleep)
        assert manifest["changed_on_disk"] == [im.CATALOG]
    with pytest.raises(im.IsmError, match="replaced on disk after they were first recorded"):
        im.pin_release(NEW, "Jane Doe", releases, tmp_path / "pins.json")


def test_pin_is_refused_when_the_catalog_is_a_saved_web_page(tmp_path):
    releases = place(tmp_path / "ism", NEW)
    (releases / NEW / im.CATALOG).write_bytes(HTML)
    with pytest.raises(im.IsmError, match="is not an ISM catalog"):
        im.pin_release(NEW, "Jane Doe", releases, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_pin_is_refused_when_the_catalog_is_for_another_version(tmp_path):
    releases = place(tmp_path / "ism", OLD, source=NEW)                 # v2099.06.2's files in v2099.03.1's folder
    with pytest.raises(im.IsmError, match="says it is version 2099.06.2, not 2099.03.1"):
        im.pin_release(OLD, "Jane Doe", releases, tmp_path / "pins.json")


def test_pin_is_refused_when_the_manifest_records_only_the_mirror_copy(tmp_path):
    im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=net(official_ok=False), sleep=no_sleep)
    shutil.copy(tmp_path / NEW / "mirror" / im.CATALOG, tmp_path / NEW / im.CATALOG)     # no fetch after this
    with pytest.raises(im.IsmError, match="records no cyber.gov.au copy of ISM_catalog.json"):
        im.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")


def test_pin_is_refused_when_the_diff_on_disk_was_made_from_other_bytes(tmp_path):
    releases, pins = copies(tmp_path), tmp_path / "pins.json"
    diffs = tmp_path / "ism-diff"                                        # the default: beside the releases
    im.write(im.compare(OLD, NEW, releases), diffs)

    def reword(doc):
        statement(doc, "ism-9001")["prose"] = "EXAMPLE: a different catalog under the same version."

    place(releases, NEW, reword)                                         # the folder is replaced and recorded
    with pytest.raises(im.IsmError, match="v2099.03.1__v2099.06.2.json was made from other bytes"):
        im.pin_release(NEW, "Jane Doe", releases, pins)
    assert not pins.exists()
    im.write(im.compare(OLD, NEW, releases), diffs)
    assert im.pin_release(NEW, "Jane Doe", releases, pins)["checks"]["diffs_matched"] == ["v2099.03.1__v2099.06.2.json"]


@pytest.mark.parametrize("name", ["Claude", "an AI agent", "assistant", " "])
def test_pin_is_refused_for_an_approver_that_is_not_a_person(tmp_path, name):
    releases = place(tmp_path / "ism", NEW)
    with pytest.raises(ValueError, match="approved by a person|person who approved"):
        im.pin_release(NEW, name, releases, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


# --- finding 14: the whole control, and the groups ---------------------------------------------


def test_everything_else_in_a_control_is_compared(tmp_path):
    def edit(doc):
        item = control(doc, "ism-9001")
        item["class"] = "ISM-principle"
        item["params"] = [{"id": "ism-9001_prm_1", "label": "days"}]
        item["props"].append({"name": "label", "value": "ISM-9001"})
        item["parts"].append({"id": "ism-9001_gdn", "name": "guidance", "prose": "EXAMPLE guidance."})

    result = im.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    assert sorted(changed(result)) == ["ISM-9001", "ISM-9002", "ISM-9003"]       # 9001 was unchanged before
    row = changed(result)["ISM-9001"]
    assert row["kinds"] == ["other"] and row["irap_scope_flag"] is True
    assert [change["field"] for change in row["changes"]] == ["class", "other"]
    ns = {"ns": im.ISM_NS}
    known = [{"name": "revision", **ns}, {"name": "updated", **ns}, {"name": "applicability", **ns}]
    assert row["changes"][1]["old"] == {"props": known, "parts": [{"id": "ism-9001_smt", "name": "statement"}]}
    assert row["changes"][1]["new"] == {
        "params": [{"id": "ism-9001_prm_1", "label": "days"}],
        "props": known + [{"name": "label", "value": "ISM-9001"}],
        "parts": [{"id": "ism-9001_smt", "name": "statement"},
                  {"id": "ism-9001_gdn", "name": "guidance", "prose": "EXAMPLE guidance."}]}
    text = im.render(result)
    assert "| ISM-9001 | class | ISM-control | ISM-principle | NC, OS, P, S, TS |" in text
    assert "- Changed anything else in the control (class, other parts, parameters, links, other props): 1" in text


def test_text_nested_inside_the_statement_part_is_compared(tmp_path):
    def edit(doc):
        statement(doc, "ism-9001")["parts"] = [{"name": "item", "prose": "EXAMPLE: a nested item."}]

    row = changed(im.compare(OLD, NEW, copies(tmp_path, edit_new=edit)))["ISM-9001"]
    assert row["kinds"] == ["other"] and [change["field"] for change in row["changes"]] == ["other"]
    assert row["changes"][0]["new"]["parts"] == [
        {"id": "ism-9001_smt", "name": "statement", "parts": [{"name": "item", "prose": "EXAMPLE: a nested item."}]}]


def test_a_sort_id_alone_is_not_a_change(tmp_path):
    def edit(doc):
        control(doc, "ism-9001")["props"][0]["value"] = "catalog[1].group[09].group[9].group[09].control[1]"
        doc["catalog"]["groups"][0]["props"][0]["value"] = "catalog[1].group[09]"
        assert control(doc, "ism-9001")["props"][0]["name"] == "sort-id"

    result = im.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    assert sorted(changed(result)) == ["ISM-9002", "ISM-9003"] and result["diff"]["unchanged"] == 1
    assert result["groups"]["changed"] == [] and sorted(result["not_compared"]) == ["sort-id"]


def test_a_control_under_a_fourth_level_group_or_inside_another_control_has_moved(tmp_path):
    def edit(doc):
        controls = topic(doc)["controls"]
        first = controls.pop(0)
        assert first["id"] == "ism-9001"
        nested = next(item for item in controls if item["id"] == "ism-9005")
        controls.remove(nested)
        first["controls"] = [nested]
        topic(doc)["groups"] = [{"title": "Example sub-topic", "controls": [first]}]

    result = im.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    row = changed(result)["ISM-9001"]
    assert row["kinds"] == ["moved"] and row["irap_scope_flag"] is False
    assert row["changes"] == [{"field": "deeper_groups", "old": None, "new": ["Example sub-topic"]}]
    assert [added["ism_id"] for added in result["diff"]["added"]] == ["ISM-9005"]     # still found, one level down
    assert result["groups"]["added"] == [TOPIC + " > Example sub-topic"]
    assert "| ISM-9001 | deeper_groups | (none) | [\"Example sub-topic\"] | (position only) |" in im.render(result)
    assert im.flatten(wc.load_json(tmp_path / "ism" / NEW / im.CATALOG))["ism-9005"]["parent"] == "ism-9001"


def test_group_text_that_changed_is_listed(tmp_path):
    def edit_old(doc):
        doc["catalog"]["groups"][0]["groups"][0]["parts"] = [
            {"name": "overview", "prose": "EXAMPLE: the old framing words."}]

    def edit_new(doc):
        doc["catalog"]["groups"][0]["groups"][0]["parts"] = [
            {"name": "overview", "prose": "EXAMPLE: the new framing words.",
             "parts": [{"name": "item", "prose": "EXAMPLE: and a nested paragraph."}]}]

    result = im.compare(OLD, NEW, copies(tmp_path, edit_old, edit_new))
    assert result["groups"] == {
        "counts": {"old": 3, "new": 3}, "added": [], "removed": [],
        "changed": [
            {"group": "Guidelines for examples > Example section",
             "titles": ["Guidelines for examples", "Example section"], "field": "text",
             "old": "EXAMPLE: the old framing words.",
             "new": "EXAMPLE: the new framing words. EXAMPLE: and a nested paragraph."},
            {"group": "Guidelines for examples > Example section",
             "titles": ["Guidelines for examples", "Example section"], "field": "other",
             "old": [{"parts": [{"name": "overview"}]}],
             "new": [{"parts": [{"name": "overview", "parts": [{"name": "item"}]}]}]},
        ]}
    assert sorted(changed(result)) == ["ISM-9002", "ISM-9003"]            # no control is touched by it
    text = im.render(result)
    assert "## Group text changed (2)" in text
    assert ("| Guidelines for examples > Example section | text | EXAMPLE: the old framing words. "
            "| EXAMPLE: the new framing words. EXAMPLE: and a nested paragraph. |") in text
    assert "- Groups: 3 in v2099.03.1, 3 in v2099.06.2; text changed: 2; added: 0; removed: 0" in text


def test_a_group_given_a_new_title_is_listed_as_removed_and_added(tmp_path):
    def edit(doc):
        topic(doc)["title"] = "Renamed topic"

    result = im.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    assert result["groups"]["added"] == ["Guidelines for examples > Example section > Renamed topic"]
    assert result["groups"]["removed"] == [TOPIC]
    assert changed(result)["ISM-9001"]["kinds"] == ["moved"]
    text = im.render(result)
    assert "## Groups added (1)" in text and "## Groups removed (1)" in text
    assert "- Guidelines for examples > Example section > Renamed topic" in text


def test_catalog_level_changes_are_listed(tmp_path):
    plain = im.compare(OLD, NEW, FIXTURES)
    assert plain["catalog_changes"] == [
        {"path": ".catalog.metadata.version", "change": "changed", "old": "2099.03.1", "new": "2099.06.2"},
        {"path": ".catalog.uuid", "change": "changed", "old": "00000000-0000-4000-8000-000002099031",
         "new": "00000000-0000-4000-8000-000002099062"},
    ]
    assert "| `.catalog.metadata.version` | changed | 2099.03.1 | 2099.06.2 |" in im.render(plain)

    def edit(doc):
        doc["catalog"]["back-matter"] = {"resources": [{"uuid": "EXAMPLE", "title": "EXAMPLE resource"}]}
        doc["catalog"]["metadata"]["title"] = "Information security manual (EXAMPLE, retitled)"

    result = im.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    assert [(row["path"], row["change"]) for row in result["catalog_changes"]] == [
        (".catalog.back-matter", "added"), (".catalog.metadata.title", "changed"),
        (".catalog.metadata.version", "changed"), (".catalog.uuid", "changed")]
    assert "## Catalog-level changes (4)" in im.render(result)


def test_identical_releases_have_nothing_to_report():
    result = im.compare(OLD, OLD, FIXTURES)
    assert result["errors"] == [] and result["catalog_changes"] == [] and not im.is_different(result)
    assert result["groups"] == {"counts": {"old": 3, "new": 3}, "added": [], "removed": [], "changed": []}
    assert "No differences by control id." in im.render(result)


# --- finding 13: duplicates ------------------------------------------------------------------------


def twin_control(doc):
    twin = json.loads(json.dumps(control(doc, "ism-9001")))
    twin["parts"][0]["prose"] = "EXAMPLE: a second control under the same id."
    doc["catalog"]["groups"].append({"title": "Guidelines for twins", "controls": [twin]})


def test_a_control_id_that_appears_twice_is_an_error_on_the_first_lines(tmp_path):
    releases = copies(tmp_path, edit_new=twin_control)
    result = im.compare(OLD, NEW, releases)
    assert result["errors"] == ["release v2099.06.2: the control id `ism-9001` appears more than once; "
                                "only the last one was compared"]
    lines = im.render(result).splitlines()
    assert lines[0] == "# ASD ISM OSCAL: v2099.03.1 to v2099.06.2"
    assert lines[2] == "**ERROR: " + result["errors"][0] + ".**"
    assert lines[4].startswith("**Do not rely on this comparison")
    with pytest.raises(im.IsmError, match="the control id `ism-9001` appears more than once"):
        im.pin_release(NEW, "Jane Doe", releases, tmp_path / "pins.json")


def test_a_json_key_that_appears_twice_is_an_error(tmp_path):
    releases = copies(tmp_path)
    path = releases / NEW / im.CATALOG
    text = path.read_text()
    marker = '"metadata": {'
    assert text.count(marker) == 1
    path.write_text(text.replace(marker, '"metadata": {"version": "0000.00.0"}, ' + marker))
    result = im.compare(OLD, NEW, releases)
    assert result["errors"] == ["release v2099.06.2: the key `metadata` appears 2 times inside one JSON object; "
                                "only the last one was read, so the others were not compared"]


def test_a_control_without_an_id_is_reported_not_a_crash(tmp_path):
    def edit(doc):
        topic(doc)["controls"].append({"title": "EXAMPLE: no id", "parts": []})

    result = im.compare(OLD, NEW, copies(tmp_path, edit_new=edit))
    assert result["errors"] == [f"release v2099.06.2: a control without an id under {TOPIC}; it was not compared"]


# --- findings 12, 23, 26: what the table says --------------------------------------------------------


def test_a_difference_after_300_characters_is_shown(tmp_path):
    shared = "EXAMPLE: " + "the same long opening words " * 14            # 401 characters

    def edit_old(doc):
        statement(doc, "ism-9001")["prose"] = shared + "and the OLD ending."

    def edit_new(doc):
        statement(doc, "ism-9001")["prose"] = shared + "and the NEW ending."

    text = im.render(im.compare(OLD, NEW, copies(tmp_path, edit_old, edit_new)))
    row = [line for line in text.splitlines() if line.startswith("| ISM-9001 | statement |")]
    cells = [cell.strip() for cell in row[0].split("|")]
    # the statements part at character 409, so the window starts at 349
    assert cells[3] == "[first 349 characters are the same] …" + shared[349:] + "and the OLD ending."
    assert cells[4] == "[first 349 characters are the same] …" + shared[349:] + "and the NEW ending."


def test_a_statement_change_on_a_control_with_no_classification_is_not_called_position_only(tmp_path):
    def strip(doc):
        item = control(doc, "ism-9001")
        item["props"] = [prop for prop in item["props"] if prop["name"] != "applicability"]

    def strip_and_reword(doc):
        strip(doc)
        statement(doc, "ism-9001")["prose"] = "EXAMPLE: the register is reworded."

    result = im.compare(OLD, NEW, copies(tmp_path, strip, strip_and_reword))
    row = changed(result)["ISM-9001"]
    assert row["kinds"] == ["statement"] and row["irap_scope"] == [] and row["irap_scope_flag"] is False
    line = [line for line in im.render(result).splitlines() if line.startswith("| ISM-9001 | statement |")][0]
    assert line.endswith("| (no classification is listed for this control) |")
    assert "(position only)" not in line


def test_a_list_in_another_order_is_reported_as_order_only(tmp_path):
    def edit_old(doc):
        control(doc, "ism-9001")["links"] = [{"href": "#a", "rel": "related"}, {"href": "#b", "rel": "related"}]

    def edit_new(doc):
        control(doc, "ism-9001")["links"] = [{"href": "#b", "rel": "related"}, {"href": "#a", "rel": "related"}]

    result = im.compare(OLD, NEW, copies(tmp_path, edit_old, edit_new))
    row = changed(result)["ISM-9001"]
    assert row["kinds"] == ["order"] and row["irap_scope_flag"] is False
    assert row["changes"][0]["field"] == "other" and row["changes"][0]["order_only"] is True
    text = im.render(result)
    assert "| ISM-9001 | other (order only) |" in text and "| (order or position only) |" in text
    assert "- Changed only the order of a list: 1" in text


# --- finding 15: which release is the newest -----------------------------------------------------------


def atom(*entries) -> bytes:
    body = "".join(
        f"<entry><id>tag:github.com,2008:Repository/1/{guid}</id><updated>{updated}</updated>"
        f'<link href="https://github.com/AustralianCyberSecurityCentre/ism-oscal/releases/tag/{link}"/>'
        f"<title>{title}</title></entry>" for title, link, guid, updated in entries)
    return ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">' + body + "</feed>").encode()


def newest(*entries) -> dict:
    return im.latest_version(HOSTS, open_url=Web({im.FEED: Reply(atom(*entries))}), sleep=no_sleep)


def test_the_newest_release_is_the_highest_version_not_the_latest_timestamp():
    found = newest(("v2026.06.18", "v2026.06.18", "v2026.06.18", "2026-10-01T00:00:00Z"),     # re-published later
                   ("v2026.09.4", "v2026.09.4", "v2026.09.4", "2026-09-03T23:51:36Z"))
    assert (found["version"], found["updated"]) == ("v2026.09.4", "2026-09-03T23:51:36Z")
    assert newest(("a", "v2026.09.4", "v2026.09.4", "2026-09-05T00:00:00Z"),
                  ("b", "v2026.09.12", "v2026.09.12", "2026-09-04T00:00:00Z"))["version"] == "v2026.09.12"


def test_the_version_comes_from_the_link_and_id_not_from_the_title():
    found = newest(("v2099.01.1", "latest", "latest", "2099-01-01T00:00:00Z"),               # the title lies
                   ("ISM September 2026", "v2026.09.4", "v2026.09.4", "2026-09-03T23:51:36Z"),
                   ("v2026.12.1", "v2026.12.1", "v2026.12.2", "2026-12-01T00:00:00Z"))       # link and id disagree
    assert found["version"] == "v2026.09.4" and found["ignored"] == 1
    with pytest.raises(im.IsmError, match="lists no release"):
        newest(("v2026.09.4", "latest", "latest", "2026-09-03T23:51:36Z"))


def test_version_order():
    versions = ["v2026.09.4", "v2026.06.18", "v2026.09.12", "v2025.12.31", "v2026.10.1"]
    assert sorted(versions, key=im.version_order) == ["v2025.12.31", "v2026.06.18", "v2026.09.4",
                                                      "v2026.09.12", "v2026.10.1"]


# --- findings 22, 25: versions and the pinned release name -----------------------------------------------


@pytest.mark.parametrize("version", ["v٢٠٢٦.09.4", "v2026.09.４", "v2026.09.4/../x", "v2026.09.4\nx", "v2026.09.4?x"])
def test_a_version_is_ascii_and_nothing_follows_it(version):
    with pytest.raises(im.IsmError):
        im.normal_version(version)
    assert im.VERSION.match(version) is None
    assert im.VERSION.match("v2026.09.4\n") is None and im.VERSION.match("v2026.09.4")


@pytest.mark.parametrize("release", ["v2099.03.1/../../../evil", "v2099.03.1\n", "2099.03.1", "", None, 7])
def test_show_does_not_put_a_hand_edited_release_name_into_a_url(tmp_path, release):
    pins = tmp_path / "pins.json"
    pins.write_text(json.dumps({"ism": {"release": release, "pinned_on": "2026-12-05", "approved_by": "Jane Doe",
                                        "files": {im.CATALOG: "sha256:00"}}}))
    web = Web({})
    found = im.show("ISM-9003", HOSTS, FIXTURES, pins, open_url=web, sleep=no_sleep)
    assert found["usable"] is False and "is not an ISM release version" in found["reason"]
    assert "Unverifiable" in found["reason"] and web.requests == []


# --- exit codes, through the command line -------------------------------------------------------------------


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Run `im.main` with every path inside tmp_path and no way to reach the network."""
    releases, diffs, pins = tmp_path / "ism", tmp_path / "ism-diff", tmp_path / "pins.json"
    config = tmp_path / "feeds.yaml"
    config.write_text("allowed_hosts:\n  - www.cyber.gov.au\n  - raw.githubusercontent.com\n  - github.com\n")
    real = {name: getattr(im, name) for name in ("fetch", "compare", "write", "pin_release")}

    def no_network(*args, **kwargs):
        raise AssertionError("the test tried to use the network")

    monkeypatch.setattr(wf, "http_get", no_network)
    monkeypatch.setattr(im, "latest_version", no_network)
    monkeypatch.setattr(im, "fetch", lambda version, hosts, **kw: real["fetch"](version, hosts, releases, open_url=no_network))
    monkeypatch.setattr(im, "compare", lambda old, new: real["compare"](old, new, releases))
    monkeypatch.setattr(im, "write", lambda result: real["write"](result, diffs))
    monkeypatch.setattr(im, "pin_release", lambda version, who, **kw: real["pin_release"](version, who, releases, pins, **kw))
    monkeypatch.setattr(wc, "pinned", lambda kind, path=pins: wc.load_pins(pins).get(kind))
    # The person at the terminal who types `pin <version>` (tests/test_approval_gate.py tests the real one).
    monkeypatch.setattr(approver, "confirm_by_person", lambda action, target: f"{action} {target}")

    def run(*argv):
        return im.main(["--config", str(config), *argv])

    run.releases, run.diffs, run.pins = releases, diffs, pins
    return run


def test_diff_exit_codes(sandbox, tmp_path, capsys):
    copies(tmp_path)
    assert sandbox("diff", OLD, NEW) == im.EXIT_DIFFERENT
    assert "groups: text changed 0, added 0, removed 0; catalog-level changes: 2" in capsys.readouterr().out
    assert sandbox("diff", OLD, OLD) == im.EXIT_SAME


def test_diff_returns_1_when_a_control_id_appears_twice(sandbox, tmp_path, capsys):
    copies(tmp_path, edit_new=twin_control)
    assert sandbox("diff", OLD, NEW) == im.EXIT_ERROR
    assert "error: release v2099.06.2: the control id `ism-9001` appears more than once" in capsys.readouterr().err
    assert (sandbox.diffs / "v2099.03.1__v2099.06.2.md").read_text().splitlines()[2].startswith("**ERROR: ")


def test_pin_command_names_what_failed(sandbox, tmp_path, capsys):
    releases = copies(tmp_path)
    (releases / NEW / im.CATALOG).write_bytes(HTML)
    assert sandbox("pin", NEW, "--approved-by", "Jane Doe") == im.EXIT_ERROR
    assert "v2099.06.2 was not pinned. (1) ISM_catalog.json for v2099.06.2 is not an ISM catalog" in capsys.readouterr().err
    assert sandbox("pin", OLD, "--approved-by", "Claude") == im.EXIT_ERROR
    assert "a pin is approved by a person" in capsys.readouterr().err
    assert not sandbox.pins.exists()
    assert sandbox("pin", OLD, "--approved-by", "Jane Doe") == im.EXIT_SAME
    assert json.loads(sandbox.pins.read_text())["ism"]["release"] == OLD
