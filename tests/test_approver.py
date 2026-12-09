"""The approver setting: "the user" by default, a name set once, changed or cleared any
time, kept outside the plugin folder; and the setup check."""

from __future__ import annotations

import json

import pytest

from scripts import approver, doctor
from schemas.verdict import NEEDS_CONFIRMATION, Verdict


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv(approver.ENV, str(tmp_path / "cfg"))
    return tmp_path / "cfg"


def test_the_default_is_the_user_and_nothing_is_written(config):
    assert approver.name() == "the user"
    assert approver.state() == {"name": "the user", "set": False, "asked": False,
                                "path": str(config / "settings.json")}
    assert not config.exists()


def test_a_name_is_set_changed_and_cleared(config):
    approver.set_name("  Jane Doe ")
    assert approver.name() == "Jane Doe" and approver.state()["asked"] is True
    approver.set_name("J. Doe")
    assert approver.name() == "J. Doe"
    approver.clear()
    assert approver.state() == {"name": "the user", "set": False, "asked": False,
                                "path": str(config / "settings.json")}


def test_keeping_the_default_stops_the_question(config):
    approver.set_name("Jane Doe")
    approver.keep_default()
    assert approver.state()["name"] == "the user" and approver.state()["asked"] is True


@pytest.mark.parametrize("bad", ["", "  ", "Claude", "the user", "my AI assistant", "review bot"])
def test_a_name_that_is_not_a_person_is_refused(bad):
    with pytest.raises(ValueError):
        approver.set_name(bad)
    assert approver.state()["set"] is False


def test_a_damaged_settings_file_reads_as_the_default(config):
    config.mkdir()
    (config / "settings.json").write_text("{not json")
    assert approver.name() == "the user"


def test_the_setting_lives_outside_the_plugin(monkeypatch, tmp_path):
    monkeypatch.delenv(approver.ENV)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert approver.path() == tmp_path / "xdg" / "decision-assurance" / "settings.json"
    assert doctor.ROOT not in approver.path().parents


def test_cli(capsys):
    assert approver.main([]) == 0 and capsys.readouterr().out.strip() == "the user"
    assert approver.main(["set", "Jane Doe"]) == 0
    capsys.readouterr()
    assert approver.main(["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "Jane Doe"
    assert approver.main(["set", "Claude"]) == 1
    assert "not a person's name" in capsys.readouterr().err


def test_approver_uses_only_the_standard_library():
    import ast
    import sys

    for script in ("approver", "doctor"):
        tree = ast.parse((doctor.ROOT / "scripts" / f"{script}.py").read_text())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module != "scripts":
                names.add((node.module or "").split(".")[0])
        assert names <= set(sys.stdlib_module_names), (script, names)


def test_doctor_reports_each_check(capsys):
    found = {item["check"]: item for item in doctor.checks()}
    assert {"uv", "state folder", "approver"} <= set(found)
    assert found["approver"]["detail"].startswith("'the user'")
    code = doctor.main(["--json"])
    report = json.loads(capsys.readouterr().out)
    assert code == (0 if report["ready"] else 1)


def test_reports_that_name_a_person_still_load():
    base = {"claim_id": "C1", "verdict": "Unverifiable", "rationale": "EXAMPLE."}
    old = Verdict.model_validate({**base, "check_status": "needs Pat confirmation"})
    assert old.check_status == NEEDS_CONFIRMATION
    assert Verdict.model_validate({**base, "check_status": NEEDS_CONFIRMATION}).check_status == NEEDS_CONFIRMATION
