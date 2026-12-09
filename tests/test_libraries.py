"""Add-on libraries, the personal .state folder, supplied copies, and what the plugin ships."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from schemas.registry import (available_libraries, load_library, load_registry, with_libraries)

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = {"soc2", "iso-9001", "iso-27001", "iso-27701", "iso-42001", "gdpr", "eu-ai-act",
            "dora", "aiuc-1", "mtcs"}


def run(code: str, state: Path | None = None, local: bool = False) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("DA_STATE_DIR", "DA_NO_LOCAL_STATE")}
    if state is not None:
        env["DA_STATE_DIR"] = str(state)
    if not local:
        env["DA_NO_LOCAL_STATE"] = "1"
    env["PYTHONPATH"] = str(ROOT)
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


# --- the libraries as shipped ------------------------------------------------------------

def test_every_requested_library_ships_and_loads():
    assert set(available_libraries()) == EXPECTED
    for library_id, path in available_libraries().items():
        library = load_library(path)
        assert library.library == library_id
        assert all(entry.library == library_id for entry in library.entries)


def test_library_ids_never_clash_with_the_core_registry():
    merged = with_libraries(load_registry(libraries=False), sorted(EXPECTED))
    core = {e.id for e in load_registry(libraries=False).entries}
    added = [e for e in merged.entries if e.library]
    assert len(added) == sum(len(load_library(p).entries) for p in available_libraries().values())
    assert not core & {e.id for e in added}


@pytest.mark.parametrize("library_id", sorted(EXPECTED))
def test_each_entry_says_what_was_read_and_what_the_user_supplies(library_id):
    for entry in load_library(available_libraries()[library_id]).entries:
        if entry.access == "ok":
            assert entry.last_verified and entry.pinned_quotes, entry.id
        else:
            # Not read: it must say so, and point the user to a copy of their own.
            assert entry.user_copy and entry.content_hash is None, entry.id
            assert "2026-12-07" in entry.notes, entry.id
        if entry.last_verified is None:
            assert entry.doc_version is None and not entry.pinned_quotes, entry.id


def test_iso_libraries_hold_nothing_that_was_not_read():
    for number in ("9001", "27001", "27701", "42001"):
        (entry,) = load_library(available_libraries()[f"iso-{number}"]).entries
        assert entry.access == "restricted" and entry.user_copy
        assert entry.doc_version is None and entry.pinned_quotes == []
        assert "403" in entry.notes


def test_the_eu_gdpr_stays_in_the_core_registry_and_the_library_adds_uk_and_swiss():
    assert load_registry(libraries=False).has("eu-gdpr")
    ids = {e.id for e in load_library(available_libraries()["gdpr"]).entries}
    assert {"uk-gdpr", "uk-dpa-2018", "ch-fadp"} <= ids and "eu-gdpr" not in ids


# --- turning libraries on and off ----------------------------------------------------------

ENABLED = """
import json
from schemas.registry import load_registry, enabled_libraries
r = load_registry()
print(json.dumps({"enabled": enabled_libraries(), "n": len(r.entries),
                  "libs": sorted({e.library for e in r.entries if e.library})}))
"""


def test_none_are_on_until_the_user_turns_them_on(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    core = len(load_registry(libraries=False).entries)
    assert json.loads(run(ENABLED, state)) == {"enabled": [], "n": core, "libs": []}
    run("from scripts import libraries; libraries.enable(['soc2', 'dora'])", state)
    found = json.loads(run(ENABLED, state))
    assert found["enabled"] == ["soc2", "dora"] and found["libs"] == ["dora", "soc2"]
    assert found["n"] == core + 4 + 3
    run("from scripts import libraries; libraries.disable(['soc2'])", state)
    assert json.loads(run(ENABLED, state))["libs"] == ["dora"]
    run("from scripts import libraries; libraries.enable(['all'])", state)
    assert set(json.loads(run(ENABLED, state))["libs"]) == EXPECTED
    assert (state / "libraries.yaml").is_file()


def test_an_unknown_library_is_refused(tmp_path, capsys):
    from scripts import libraries

    with pytest.raises(ValueError, match="no such library: iso-14001"):
        libraries._resolve(["iso-14001"])


def test_the_core_file_alone_is_what_registry_update_reads(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    run("from scripts import libraries; libraries.enable(['all'])", state)
    n = run("from schemas.registry import load_registry, DEFAULT_REGISTRY;"
            "print(len(load_registry(DEFAULT_REGISTRY, libraries=False).entries))", state)
    assert int(n) == len(load_registry(libraries=False).entries)


def test_supplied_copies_are_found_by_entry_id(tmp_path):
    state = tmp_path / "state"
    (state / "library-copies" / "iso-27001").mkdir(parents=True)
    (state / "library-copies" / "iso-27001" / "iso-27001.pdf").write_bytes(b"%PDF-1.7 EXAMPLE")
    out = run("from scripts import libraries; print(libraries.find_copy('iso-27001', 'iso-27001'));"
              "print(libraries.find_copy('iso-9001', 'iso-9001'))", state)
    found, missing = out.splitlines()
    assert found.endswith("library-copies/iso-27001/iso-27001.pdf") and missing == "None"


# --- a verdict on a supplied copy waits on the user --------------------------------------

def test_a_verdict_on_a_user_copy_must_wait_on_the_user(tmp_path):
    from schemas.report_checks import report_problems
    from schemas.verdict import FactCheckReport

    registry = with_libraries(load_registry(libraries=False), ["iso-27001", "aiuc-1"])
    base = {"claim_id": "C1", "verdict": "Supported", "tier": "T2", "source_id": "iso-27001",
            "url": "https://www.iso.org/standard/27001", "quote": "EXAMPLE quote.",
            "source_version": "ISO/IEC 27001 EXAMPLE edition", "retrieved_at": "2026-12-07T12:00:00Z",
            "rationale": "EXAMPLE. The user's copy.", "fetch_file": "iso-27001.user-copy.txt"}

    def codes(**change):
        report = FactCheckReport.model_validate({"decision_id": "example", "as_of": "2026-12-07",
                                                 "sources_checked_on": "2026-12-07",
                                                 "verdicts": [{**base, **change}]})
        return [p["code"] for p in report_problems(report, registry)]

    assert "user-copy-unconfirmed" in codes()
    assert "user-copy-unconfirmed" not in codes(check_status="needs user confirmation")
    # A public page of an entry that also takes a copy: only the copy needs the user.
    public = dict(source_id="aiuc-1-standard", url="https://standard.aiuc-1.com/changelog",
                  fetch_file="aiuc-1-standard.txt")
    assert "user-copy-unconfirmed" not in codes(**public)
    assert "user-copy-unconfirmed" in codes(**{**public, "fetch_file": "aiuc-1-standard.user-copy.txt"})


# --- the personal .state folder ------------------------------------------------------------

def test_a_plugin_folder_with_its_own_state_folder_uses_it(tmp_path, monkeypatch):
    from scripts import state

    monkeypatch.delenv("DA_STATE_DIR", raising=False)
    monkeypatch.delenv("DA_NO_LOCAL_STATE", raising=False)
    monkeypatch.setattr(state, "LOCAL", tmp_path / ".state")
    assert state.root() == state.PLUGIN_ROOT and not state.local_active()
    (tmp_path / ".state").mkdir()
    assert state.root() == tmp_path / ".state" and state.is_set()
    assert state.describe()["set_by"] == "the plugin's .state folder"
    monkeypatch.setenv("DA_NO_LOCAL_STATE", "1")
    assert state.root() == state.PLUGIN_ROOT
    monkeypatch.delenv("DA_NO_LOCAL_STATE")
    monkeypatch.setenv("DA_STATE_DIR", str(tmp_path / "elsewhere"))
    assert state.root() == (tmp_path / "elsewhere").resolve()


# --- what the plugin ships ------------------------------------------------------------------

def tracked(path: str) -> bool:
    return subprocess.run(["git", "ls-files", "--error-unmatch", path], cwd=ROOT,
                          capture_output=True).returncode == 0


def test_the_plugin_ships_with_nothing_pinned_and_no_lessons():
    assert json.loads((ROOT / "watch" / "pins.json").read_text()) == {}
    from schemas.learning import load_lessons
    assert load_lessons(ROOT / "references" / "lessons.yaml").lessons == []
    assert not (ROOT / "evals" / "history.jsonl").exists() or not tracked("evals/history.jsonl")


def test_the_personal_state_folder_is_never_committed():
    assert ".state/" in (ROOT / ".gitignore").read_text().splitlines()


def test_licence_is_mit_everywhere():
    assert (ROOT / "LICENSE").read_text().startswith("MIT License")
    assert json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["license"] == "MIT"
    assert 'license = "MIT"' in (ROOT / "pyproject.toml").read_text()


def test_no_case_study_ships_with_the_plugin():
    # Examples are EXAMPLE records and the user's anonymised spec; no real case study.
    assert not [p for p in (ROOT / "examples").iterdir() if p.name.endswith("_case")]


def test_a_personal_library_in_the_state_folder_is_offered_and_never_shipped(tmp_path):
    state = tmp_path / "state"
    (state / "my-libraries").mkdir(parents=True)
    own = (ROOT / "libraries" / "dora.yaml").read_text().replace("library: dora", "library: my-dora")
    own = own.replace("id: eu-dora-regulation", "id: my-dora-regulation").replace(
        "id: eiopa-dora", "id: my-eiopa-dora").replace("id: eba-operational-resilience", "id: my-eba")
    (state / "my-libraries" / "my-dora.yaml").write_text(own)
    out = run("from scripts import libraries; libraries.enable(['my-dora']);"
              "from schemas.registry import load_registry;"
              "print(sorted({e.library for e in load_registry().entries if e.library}))", state)
    assert out == "['my-dora']"
    assert "my-dora" not in available_libraries()          # the shipped list is unchanged
    (state / "my-libraries" / "soc2.yaml").write_text((ROOT / "libraries" / "soc2.yaml").read_text())
    with pytest.raises(subprocess.CalledProcessError):
        run("from scripts import libraries; libraries.summary()", state)


def test_soc2_guidance_says_there_is_no_prescribed_control_set():
    library = load_library(available_libraries()["soc2"])
    text = " ".join(library.guidance)
    assert "no prescribed set of controls" in text
    assert "aicpa-tsc-2017" in text and "is not Supported" in text
    assert "T5" in text                                  # vendor control libraries are context only


def test_the_tests_never_read_a_users_state_folder_or_settings():
    # A user may set DA_STATE_DIR for every session; conftest must clear it.
    assert "DA_STATE_DIR" not in os.environ and os.environ["DA_NO_LOCAL_STATE"] == "1"
    assert "decision-assurance" not in os.environ["DA_CONFIG_DIR"].split(os.sep)[-1]
