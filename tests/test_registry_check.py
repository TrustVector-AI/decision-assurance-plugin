"""registry_check: hashing, quote checks and the status of each entry."""

import hashlib
import json

import pytest
from pydantic import ValidationError

from schemas.registry import SourceRegistry
from scripts import registry_check as rc

PAGE = "Consolidated Rules for 2026.\n\n  Providers must submit   by the stated date."
QUOTE = "Providers must submit by the stated date."


def make_registry(**entry_overrides) -> SourceRegistry:
    entry = {
        "id": "src-a",
        "title": "EXAMPLE source",
        "tier": "T2",
        "url": "https://example.gov/a",
        "topics": ["example"],
        "doc_version": "EXAMPLE v1",
        "last_verified": "2026-12-05",
        "content_hash": rc.content_hash(PAGE),
        "pinned_quotes": [QUOTE],
    }
    entry.update(entry_overrides)
    return SourceRegistry.model_validate({"generated": "2026-12-05", "entries": [entry]})


def status(registry, fetched) -> str:
    return rc.check(registry, fetched)[0].status


def test_normalize_collapses_whitespace():
    assert rc.normalize("a \n\t b c") == "a b c"


def test_content_hash_is_sha256_of_normalised_text():
    expected = hashlib.sha256(b"a b c").hexdigest()
    assert rc.content_hash("a \n b   c") == f"sha256:{expected}"


def test_unchanged_when_only_whitespace_differs():
    assert status(make_registry(), {"src-a": PAGE.replace("\n\n", " ")}) == rc.UNCHANGED


def test_hash_changed_but_quotes_intact():
    result = rc.check(make_registry(), {"src-a": PAGE + " Footer updated."})[0]
    assert result.status == rc.HASH_CHANGED
    assert result.missing_quotes == []
    assert result.needs_review


def test_quote_missing_is_a_real_change():
    changed = PAGE.replace("must submit", "should submit")
    result = rc.check(make_registry(), {"src-a": changed})[0]
    assert result.status == rc.QUOTE_MISSING
    assert result.missing_quotes == [QUOTE]


def test_not_fetched_when_text_is_absent_or_blank():
    assert status(make_registry(), {}) == rc.NOT_FETCHED
    assert status(make_registry(), {"src-a": "   "}) == rc.NOT_FETCHED


def test_restricted_entry_has_no_baseline():
    registry = make_registry(access="restricted", content_hash=None, pinned_quotes=[])
    assert status(registry, {}) == rc.NO_BASELINE
    assert not rc.check(registry, {})[0].needs_review


def test_restricted_entry_that_becomes_readable_is_flagged():
    registry = make_registry(access="restricted", content_hash=None, pinned_quotes=[])
    assert status(registry, {"src-a": PAGE}) == rc.NEW_TEXT


def test_restricted_entry_with_intact_quotes_from_a_public_excerpt_is_unchanged():
    registry = make_registry(access="restricted", content_hash=None, doc_version=None)
    assert status(registry, {"src-a": PAGE}) == rc.UNCHANGED
    assert status(registry, {"src-a": "different text"}) == rc.QUOTE_MISSING


def test_unknown_id_is_reported():
    results = rc.check(make_registry(), {"src-a": PAGE, "src-z": "text"})
    assert [(r.id, r.status) for r in results] == [
        ("src-a", rc.UNCHANGED),
        ("src-z", rc.UNKNOWN_ID),
    ]


def test_load_fetched_from_json_and_directory(tmp_path):
    as_json = tmp_path / "fetched.json"
    as_json.write_text(json.dumps({"src-a": PAGE}))
    assert rc.load_fetched(as_json) == {"src-a": PAGE}

    folder = tmp_path / "fetched"
    folder.mkdir()
    (folder / "src-a.txt").write_text(PAGE)
    assert rc.load_fetched(folder) == {"src-a": PAGE}


def test_load_fetched_rejects_non_mapping(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2]")
    with pytest.raises(ValueError):
        rc.load_fetched(bad)


def test_cli_exit_codes(tmp_path, capsys):
    registry_path = tmp_path / "registry.yaml"
    registry_path.write_text(make_registry().model_dump_json())  # JSON is valid YAML
    fetched = tmp_path / "fetched.json"

    fetched.write_text(json.dumps({"src-a": PAGE}))
    assert rc.main([str(fetched), "--registry", str(registry_path)]) == 0
    assert "unchanged" in capsys.readouterr().out

    fetched.write_text(json.dumps({"src-a": PAGE + " changed"}))
    assert rc.main([str(fetched), "--registry", str(registry_path)]) == 10
    assert "need review: src-a" in capsys.readouterr().out

    assert rc.main([str(tmp_path / "missing.json"), "--registry", str(registry_path)]) == 1


def test_cli_json_output(tmp_path, capsys):
    registry_path = tmp_path / "registry.yaml"
    registry_path.write_text(make_registry().model_dump_json())
    fetched = tmp_path / "fetched.json"
    fetched.write_text(json.dumps({"src-a": PAGE}))
    rc.main([str(fetched), "--registry", str(registry_path), "--json"])
    assert json.loads(capsys.readouterr().out)[0]["status"] == rc.UNCHANGED


def test_script_makes_no_network_imports():
    source = open(rc.__file__, encoding="utf-8").read()
    for banned in ("urllib", "requests", "http.client", "socket", "httpx"):
        assert banned not in source


# --- registry schema ---------------------------------------------------------


def test_restricted_entry_must_not_carry_a_hash():
    with pytest.raises(ValidationError, match="content_hash must be null"):
        make_registry(access="restricted")


def test_pinned_quote_over_25_words_is_rejected():
    with pytest.raises(ValidationError, match="limit is 25"):
        make_registry(pinned_quotes=[" ".join(["word"] * 26)])


def test_deadline_must_point_at_a_registry_entry():
    data = make_registry().model_dump(mode="json")
    data["deadlines"] = [
        {"id": "d1", "date": "2027-01-01", "description": "EXAMPLE", "source": "nope"}
    ]
    with pytest.raises(ValidationError, match="is not a registry id"):
        SourceRegistry.model_validate(data)


def test_malformed_hash_is_rejected():
    with pytest.raises(ValidationError):
        make_registry(content_hash="md5:abc")


# --- behaviour fixed after the QA review ------------------------------------------


def test_a_readable_entry_with_no_stored_hash_that_returns_nothing_is_a_failed_fetch():
    # It used to be reported as "restricted or unreachable; nothing to compare".
    registry = make_registry(content_hash=None)
    assert registry.entries[0].access == "ok"
    assert status(registry, {}) == rc.NOT_FETCHED
    assert rc.check(registry, {})[0].needs_review is True
    restricted = make_registry(content_hash=None, access="restricted")
    assert status(restricted, {}) == rc.NO_BASELINE


def test_an_entry_with_no_hash_needs_its_version_label_in_the_text():
    registry = make_registry(content_hash=None, access="restricted", doc_version="Rev. 7")
    assert status(registry, {"src-a": PAGE}) == rc.VERSION_NOT_SEEN
    assert status(registry, {"src-a": PAGE + " Rev. 7"}) == rc.UNCHANGED
    unlabelled = make_registry(content_hash=None, access="restricted", doc_version=None)
    assert status(unlabelled, {"src-a": PAGE}) == rc.UNCHANGED


def test_a_deadline_quote_that_has_left_the_page_is_a_real_change():
    registry = make_registry()
    data = registry.model_dump(mode="json")
    data["deadlines"] = [{"id": "d1", "date": "2027-01-01", "description": "EXAMPLE deadline",
                          "source": "src-a", "quote": "Applications close on 1 January 2027."}]
    registry = SourceRegistry.model_validate(data)
    result = rc.check(registry, {"src-a": PAGE})[0]
    assert result.status == rc.QUOTE_MISSING
    assert result.missing_quotes == ["deadline d1: Applications close on 1 January 2027."]
    kept = rc.check(registry, {"src-a": PAGE + " Applications close on 1 January 2027."})[0]
    assert kept.status == rc.HASH_CHANGED and kept.missing_quotes == []


def test_only_fetched_limits_the_report_to_what_was_supplied(tmp_path, capsys):
    data = make_registry().model_dump(mode="json")
    data["entries"].append({**data["entries"][0], "id": "src-b", "url": "https://example.gov/b"})
    registry_path = tmp_path / "registry.yaml"
    registry_path.write_text(json.dumps(data))
    fetched = tmp_path / "fetched.json"
    fetched.write_text(json.dumps({"src-a": PAGE}))
    assert rc.main([str(fetched), "--registry", str(registry_path)]) == 10      # src-b not fetched
    assert "src-b" in capsys.readouterr().out
    assert rc.main([str(fetched), "--registry", str(registry_path), "--only-fetched"]) == 0
    assert "src-b" not in capsys.readouterr().out


def test_a_saved_rule_record_is_not_taken_for_a_registry_page(tmp_path):
    # `rules_diff lookup --save` writes fedramp-rules-<RULE-ID>.txt into the same folder
    # as fetched pages. It is one record of a JSON file: there is no page to compare.
    (tmp_path / "fedramp-rules-FRC-APP-MLF.txt").write_text("FedRAMP rules record FRC-APP-MLF\n")
    (tmp_path / "not-in-registry.txt").write_text("EXAMPLE")
    assert sorted(rc.load_fetched(tmp_path)) == ["not-in-registry"]
