"""The state folder (scripts/state.py): what changes with use goes where DA_STATE_DIR
says, and nowhere in the plugin folder, while an unset DA_STATE_DIR changes nothing."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def run(code: str, state: Path | None = None, cwd: Path = ROOT) -> str:
    env = {k: v for k, v in os.environ.items() if k != "DA_STATE_DIR"}
    if state is not None:
        env["DA_STATE_DIR"] = str(state)
    env["PYTHONPATH"] = str(ROOT)
    done = subprocess.run([sys.executable, "-c", code], cwd=cwd, env=env,
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


PATHS = """
import json
from scripts import learn, watch_common as wc, watch_fetch as wf, rules_diff as rd, ism_diff as idf
from schemas import learning, registry
print(json.dumps({"events": str(learn.EVENTS), "history": str(learn.HISTORY),
  "review": str(learn.REVIEW_DIR), "lessons": str(learning.DEFAULT_LESSONS),
  "pins": str(wc.PINS), "state": str(wf.STATE), "inbox": str(wf.INBOX),
  "config": str(wf.CONFIG), "rules": str(rd.RELEASES), "ism": str(idf.RELEASES),
  "ism_diff": str(idf.DIFFS), "registry": str(registry.DEFAULT_REGISTRY)}))
"""


def test_unset_keeps_every_path_where_it_was():
    paths = json.loads(run(PATHS))
    assert paths["events"] == "reports/_learning/events.jsonl"
    assert paths["review"] == "reports/_learning"
    assert paths["history"] == str(ROOT / "evals" / "history.jsonl")
    assert paths["lessons"] == str(ROOT / "references" / "lessons.yaml")
    assert paths["pins"] == str(ROOT / "watch" / "pins.json")
    assert paths["state"] == str(ROOT / "watch" / "state.json")
    assert paths["inbox"] == str(ROOT / "watch" / "inbox")
    assert paths["config"] == str(ROOT / "watch" / "feeds.yaml")
    assert paths["rules"] == str(ROOT / "watch" / "fedramp-rules")
    assert paths["ism"] == str(ROOT / "watch" / "ism")
    assert paths["registry"] == str(ROOT / "references" / "source-registry.yaml")


def test_set_moves_everything_written_into_the_state_folder(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    paths = json.loads(run(PATHS, state))
    s = str(state.resolve())
    for key in ("events", "history", "review", "lessons", "pins", "state", "inbox",
                "rules", "ism", "ism_diff"):
        assert paths[key].startswith(s), (key, paths[key])
    # Shipped files the state folder does not have yet are read from the plugin.
    assert paths["config"] == str(ROOT / "watch" / "feeds.yaml")
    assert paths["registry"] == str(ROOT / "references" / "source-registry.yaml")


def test_shipped_files_are_read_from_the_plugin_until_the_state_has_its_own(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    code = ("from schemas.learning import load_lessons\nfrom scripts import watch_common as wc\n"
            "print(len(load_lessons().lessons), sorted(wc.load_pins()))")
    shipped_lessons = len(yaml.safe_load((ROOT / "references" / "lessons.yaml").read_text())["lessons"])
    shipped_pins = sorted(json.loads((ROOT / "watch" / "pins.json").read_text()))
    assert run(code, state) == f"{shipped_lessons} {shipped_pins}"
    (state / "references").mkdir()
    (state / "references" / "lessons.yaml").write_text("lessons: []\n")
    (state / "watch").mkdir()
    (state / "watch" / "pins.json").write_text("{}")
    assert run(code, state) == "0 []"


def test_a_proposed_lesson_is_written_to_the_state_folder_not_the_plugin(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    before = (ROOT / "references" / "lessons.yaml").read_bytes()
    run("from scripts import learn\nimport sys\nsys.exit(learn.main(['propose', '--skill', "
        "'fact-check', '--observed', 'o', '--evidence', 'e', '--cause', 'c', '--rule', 'r', "
        "'--effect', 'tighten']))", state)
    run("from scripts import learn\nlearn.main(['log', '--skill', 'fact-check', '--check', "
        "'fetch', '--result', 'fail', '--detail', 'x'])", state, cwd=tmp_path)
    assert (ROOT / "references" / "lessons.yaml").read_bytes() == before
    written = yaml.safe_load((state / "references" / "lessons.yaml").read_text())
    assert len(written["lessons"]) == len(yaml.safe_load(before)["lessons"]) + 1
    assert (state / "reports" / "_learning" / "events.jsonl").is_file()
    assert not (tmp_path / "reports").exists()


def test_registry_update_writes_to_the_state_folder(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    fetched = tmp_path / "fetched"
    fetched.mkdir()
    before = (ROOT / "references" / "source-registry.yaml").read_bytes()
    run(f"from scripts import registry_update as ru\nru.main([{str(fetched)!r}])", state)
    assert (ROOT / "references" / "source-registry.yaml").read_bytes() == before
    # Nothing fetched means nothing to mark, so nothing is written anywhere.
    assert not (state / "references").exists()


def test_describe_flags_an_installed_copy_without_a_state_folder(tmp_path):
    copy = tmp_path / "installed"
    (copy / "scripts").mkdir(parents=True)
    (copy / "scripts" / "__init__.py").write_text("")
    (copy / "scripts" / "state.py").write_text((ROOT / "scripts" / "state.py").read_text())
    env = {k: v for k, v in os.environ.items() if k != "DA_STATE_DIR"}
    done = subprocess.run([sys.executable, "-m", "scripts.state"], cwd=copy, env=env,
                          capture_output=True, text=True)
    assert done.returncode == 2
    assert json.loads(done.stdout)["kept"] is False
    env["DA_STATE_DIR"] = str(tmp_path)
    done = subprocess.run([sys.executable, "-m", "scripts.state"], cwd=copy, env=env,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


def test_watch_fetch_still_runs_as_a_plain_file_for_launchd(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("DA_STATE_DIR", "PYTHONPATH")}
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "watch_fetch.py"), "--help"],
                          cwd=tmp_path, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
