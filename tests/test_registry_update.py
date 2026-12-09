"""registry_update: only unchanged entries get a new last_verified; nothing else moves."""

import datetime
import shutil
from pathlib import Path

import yaml

from schemas.registry import DEFAULT_REGISTRY, load_registry
from scripts import registry_update
from scripts.registry_check import content_hash

DATE = datetime.date(2026, 12, 6)   # never later than the day the tests run


def copy_registry(tmp_path: Path) -> Path:
    target = tmp_path / "source-registry.yaml"
    shutil.copy(DEFAULT_REGISTRY, target)
    return target


def text_for(entry) -> str:
    """A fetched text that keeps every pinned quote of an entry."""
    return "EXAMPLE page text. " + " ".join(entry.pinned_quotes)


def test_only_unchanged_entries_are_marked(tmp_path):
    path = copy_registry(tmp_path)
    registry = load_registry(path)
    with_quotes = [e for e in registry.entries if e.pinned_quotes and e.content_hash]
    same, drifted, broken = with_quotes[0], with_quotes[1], with_quotes[2]

    # make `same` hash-identical by pinning the hash of the text we will supply
    raw = path.read_text()
    raw = raw.replace(same.content_hash, content_hash(text_for(same)))
    path.write_text(raw)
    before = yaml.safe_load(path.read_text())

    fetched = {
        same.id: text_for(same),                       # unchanged
        drifted.id: text_for(drifted) + " extra",      # hash changed, quotes intact
        broken.id: "the page no longer says any of it",  # quote missing
    }
    result = registry_update.update(path, fetched, DATE)
    assert result["updated"] == [same.id]
    statuses = {item["id"]: item["status"] for item in result["review"]}
    assert statuses[drifted.id] == "hash-changed"
    assert statuses[broken.id] == "quote-missing"

    after = yaml.safe_load(path.read_text())
    by_id = {e["id"]: e for e in after["entries"]}
    old = {e["id"]: e for e in before["entries"]}
    assert str(by_id[same.id]["last_verified"]) == "2026-12-06"
    for entry_id, entry in by_id.items():
        expected = dict(old[entry_id])
        if entry_id == same.id:
            expected["last_verified"] = entry["last_verified"]
        assert entry == expected, entry_id          # nothing else changed anywhere
    assert after["deadlines"] == before["deadlines"]


def test_restricted_and_unreachable_entries_are_left_alone(tmp_path):
    path = copy_registry(tmp_path)
    result = registry_update.update(path, {}, DATE)
    assert result["updated"] == []
    assert "asd-ism" in result["unreadable"]
    assert path.read_text() == DEFAULT_REGISTRY.read_text()


def test_set_last_verified_touches_only_the_named_block():
    text = (
        "registry_version: 1\nentries:\n"
        "- id: a\n  title: A\n  last_verified: '2026-12-05'\n"
        "- id: b\n  title: B\n  last_verified: '2026-12-05'\n"
        "deadlines:\n- id: a\n  date: '2027-01-01'\n"
    )
    new, updated = registry_update.set_last_verified(text, ["b"], DATE)
    assert updated == ["b"]
    assert new.count("'2026-12-06'") == 1 and new.count("'2026-12-05'") == 1
    assert "- id: a\n  title: A\n  last_verified: '2026-12-05'\n- id: b" in new
    assert new.endswith("deadlines:\n- id: a\n  date: '2027-01-01'\n")


def test_cli_exit_codes(tmp_path, capsys):
    path = copy_registry(tmp_path)
    fetched = tmp_path / "fetched"
    fetched.mkdir()
    entry = next(e for e in load_registry(path).entries if e.pinned_quotes and e.content_hash)
    (fetched / f"{entry.id}.txt").write_text("nothing relevant")
    code = registry_update.main([str(fetched), "--date", "2026-12-06", "--registry", str(path)])
    out = capsys.readouterr().out
    assert code == 10
    assert "need the user's review and were NOT changed" in out and entry.id in out
    assert registry_update.main([str(tmp_path / "none"), "--registry", str(path)]) == 1


def test_a_future_date_is_refused_and_nothing_is_written(tmp_path, capsys):
    path = copy_registry(tmp_path)
    before = path.read_text()
    fetched = tmp_path / "fetched"
    fetched.mkdir()
    entry = next(e for e in load_registry(path).entries if e.pinned_quotes and e.content_hash)
    (fetched / f"{entry.id}.txt").write_text(text_for(entry))
    code = registry_update.main([str(fetched), "--date", "2999-01-01", "--registry", str(path)])
    assert code == 1 and "in the future" in capsys.readouterr().err
    assert path.read_text() == before


def test_a_rewrite_that_is_not_a_valid_registry_never_reaches_the_file(tmp_path, monkeypatch):
    path = copy_registry(tmp_path)
    before = path.read_text()
    entry = next(e for e in load_registry(path).entries if e.pinned_quotes and e.content_hash)
    fetched = {entry.id: text_for(entry)}
    assert [r.status for r in registry_update.check(load_registry(path), fetched)
            if r.id == entry.id] in (["unchanged"], ["hash-changed"])
    monkeypatch.setattr(registry_update, "set_last_verified",
                        lambda text, ids, date: ("entries: not a registry\n", ["x"]))
    try:
        registry_update.update(path, fetched, DATE)
    except Exception:
        pass
    else:
        raise AssertionError("an invalid rewrite was accepted")
    assert path.read_text() == before
    assert not path.with_name(path.name + ".draft").exists()
