"""Lessons and pins change only when a person decides: the hook keeps Claude away from the
files and the functions, and the commands ask a person at a terminal to type a phrase."""

from __future__ import annotations

import builtins
import datetime
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from schemas.learning import LessonBook, load_lessons, save_lessons
from scripts import approver, hook_guard, ism_diff as im, learn, rules_diff as rd

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "scripts" / "hook_guard.py"


def run_hook(tool: str, tool_input: dict, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"tool_name": tool, "tool_input": tool_input}),
                          capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", **(env or {})})


# --- the hook: file tools ------------------------------------------------------------------


@pytest.mark.parametrize("tool, key", [("Edit", "file_path"), ("Write", "file_path"),
                                       ("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")])
@pytest.mark.parametrize("path", ["/p/decision-assurance/references/lessons.yaml",
                                  "/p/decision-assurance/watch/pins.json",
                                  "/opt/x/.local/state/decision-assurance/watch/pins.json"])
@pytest.mark.parametrize("env", [{}, {"DA_EVAL": "1"}])
def test_the_hook_blocks_file_tools_on_the_lessons_and_pins_files(tool, key, path, env):
    done = run_hook(tool, {key: path, "old_string": "a", "new_string": "b", "content": "x"}, env)
    assert done.returncode == 2
    assert "user's decision" in done.stderr and "own terminal" in done.stderr


@pytest.mark.parametrize("tool, path", [("Read", "/p/references/lessons.yaml"), ("Read", "/p/watch/pins.json"),
                                        ("Edit", "/p/references/learning.md"), ("Write", "/p/watch/pins.json.md"),
                                        ("Edit", "/p/tests/test_lessons.py")])
def test_the_hook_lets_reads_and_other_files_through(tool, path):
    assert run_hook(tool, {"file_path": path, "content": "x"}).returncode == 0


def test_the_hook_watches_notebook_and_multi_edit():
    matcher = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"][0]["matcher"]
    assert set(matcher.split("|")) >= {"Bash", "Read", "Grep", "Glob", "WebFetch", "Edit", "Write",
                                       "MultiEdit", "NotebookEdit"}


# --- the hook: shell commands that write the files ---------------------------------------------


@pytest.mark.parametrize("command", [
    "echo '{}' > watch/pins.json",
    "printf x >> references/lessons.yaml",
    "cat new.json >| /p/watch/pins.json",
    "cat new.json | tee watch/pins.json",
    "tee -a references/lessons.yaml < x",
    "sed -i '' 's/proposed/approved/' references/lessons.yaml",
    "sed -i.bak 's/a/b/' watch/pins.json",
    "perl -pi -e 's/a/b/' references/lessons.yaml",
    "cp /tmp/forged.json watch/pins.json",
    "cp /tmp/pins.json watch/",
    "mv /tmp/x.yaml references/lessons.yaml",
    "mv watch/pins.json /tmp/gone.json",
    "rm watch/pins.json",
    "install -m 644 x references/lessons.yaml",
    "dd if=/tmp/x of=watch/pins.json",
    "git checkout -- references/lessons.yaml",
    "git restore watch/pins.json",
    "cd watch && echo x > pins.json",
    "python3 -c \"import json; json.dump({}, open('watch/pins.json', 'w'))\"",
    "python3 -c \"from pathlib import Path; Path('references/lessons.yaml').write_text('x')\"",
    "python3 - <<'EOF'\nimport pathlib\np = pathlib.Path('watch/pins.json')\np.write_text('{}')\nEOF",
    "cat <<EOF > references/lessons.yaml\nlessons: []\nEOF",
    "python3 -c \"import os; os.replace('/tmp/x', 'watch/pins.json')\"",
])
@pytest.mark.parametrize("env", [{}, {"DA_EVAL": "1"}])
def test_the_hook_blocks_shell_writes_to_the_files(command, env):
    done = run_hook("Bash", {"command": command}, env)
    assert done.returncode == 2, command
    assert "user's decision" in done.stderr


# --- the hook: Python that calls the approval functions -----------------------------------------


@pytest.mark.parametrize("command", [
    "python3 -c \"from scripts.learn import set_status, load_lessons\"",
    "uv run python -c 'from scripts import learn; learn.set_status(b, \"L-007\", \"approved\", \"Jane\", d)'",
    "python3 -c \"from scripts.watch_common import set_pin; set_pin('ism', 'v1', {}, 'Jane')\"",
    "python3 -c \"import scripts.ism_diff as m; m.pin_release('v2026.09.4', 'Jane Doe')\"",
    "python3 -c \"import scripts.rules_diff as m; m.pin_release('CR26.v33', 'Jane Doe')\"",
    "python3 -c \"import scripts.watch_common as w; w.check_approver = lambda n: n\"",
    "python3 -c \"import scripts.approver as a; a.confirm_by_person = lambda *x: 1\"",
    "python3 -c \"import scripts.learn as l; getattr(l, 'set_status')\"",
    "python3 -c \"from scripts import learn; learn.main(['approve', 'L-007', '--approved-by', 'Jane'])\"",
    "python3 -c \"from scripts import ism_diff; ism_diff.main(['pin', 'v1', '--approved-by', 'Jane'])\"",
    "python3 - <<'EOF'\nfrom scripts.learn import save_lessons\nEOF",
])
@pytest.mark.parametrize("env", [{}, {"DA_EVAL": "1"}])
def test_the_hook_blocks_direct_calls_to_the_approval_functions(command, env):
    done = run_hook("Bash", {"command": command}, env)
    assert done.returncode == 2, command


@pytest.mark.parametrize("command", [
    "cat watch/pins.json",
    "jq . watch/pins.json",
    "grep -n L-007 references/lessons.yaml",
    "head -40 references/lessons.yaml > /tmp/head.txt",
    "cp watch/pins.json /tmp/pins-backup.json",
    "git diff watch/pins.json",
    "git log -- references/lessons.yaml",
    "python3 -c \"import json; print(json.load(open('watch/pins.json')))\" 2>&1",
    "python3 -c \"import yaml; print(yaml.safe_load(open('references/lessons.yaml', 'r')))\"",
    "grep -rn 'def set_pin(' scripts/",
    "grep -n set_status scripts/learn.py",
    "PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q tests/test_approval_gate.py",
    "uv run python -m scripts.learn review",
    "python3 -m scripts.ism_diff show ISM-0001",
    "echo approve the plan",
])
def test_the_hook_lets_reads_and_ordinary_commands_through(command):
    assert run_hook("Bash", {"command": command}).returncode == 0, command


def test_blocked_names_what_it_stops():
    assert hook_guard.blocked("rm watch/pins.json") == hook_guard.WHAT_FILES
    assert hook_guard.blocked("python3 -c 'from scripts.learn import set_status'") == hook_guard.WHAT_CALLS
    assert hook_guard.blocked("cat watch/pins.json") is None
    assert hook_guard.file_blocked("Write", {"file_path": "/x/lessons.yaml"}) == hook_guard.WHAT_FILES
    assert hook_guard.file_blocked("Read", {"file_path": "/x/lessons.yaml"}) is None


# --- confirm_by_person ------------------------------------------------------------------------


class Stream(io.StringIO):
    def __init__(self, tty: bool):
        super().__init__()
        self._tty = tty

    def isatty(self):
        return self._tty


@pytest.mark.parametrize("stdin_tty, stdout_tty", [(False, False), (True, False), (False, True)])
def test_confirmation_needs_a_terminal_on_both_sides(stdin_tty, stdout_tty):
    asked = []
    with pytest.raises(approver.NotConfirmed, match="own terminal"):
        approver.confirm_by_person("approve", "L-007", Stream(stdin_tty), Stream(stdout_tty),
                                   ask=lambda prompt: asked.append(prompt) or "approve L-007")
    assert asked == []                                    # nobody was even asked


@pytest.mark.parametrize("typed", ["", "y", "yes", "approve L-008", "retire L-007", "approve", "APPROVE L-007"])
def test_confirmation_refuses_any_other_text(typed):
    with pytest.raises(approver.NotConfirmed, match="not confirmed"):
        approver.confirm_by_person("approve", "L-007", Stream(True), Stream(True), ask=lambda prompt: typed)


def test_confirmation_refuses_end_of_input():
    def eof(prompt):
        raise EOFError

    with pytest.raises(approver.NotConfirmed):
        approver.confirm_by_person("pin", "CR26.v33", Stream(True), Stream(True), ask=eof)


def test_confirmation_accepts_the_phrase_and_shows_it_in_the_prompt():
    prompts = []
    phrase = approver.confirm_by_person("pin", "CR26.v33", Stream(True), Stream(True),
                                        ask=lambda prompt: prompts.append(prompt) or "  pin   CR26.v33 ")
    assert phrase == "pin CR26.v33" and "'pin CR26.v33'" in prompts[0]


def test_no_environment_variable_skips_the_confirmation(monkeypatch):
    for name in ("DA_EVAL", "DA_APPROVE", "DA_CONFIRM", "DA_YES", "CI", "DA_NONINTERACTIVE"):
        monkeypatch.setenv(name, "1")
    with pytest.raises(approver.NotConfirmed):
        approver.confirm_by_person("approve", "L-007", Stream(False), Stream(False), ask=lambda p: "approve L-007")


def test_the_confirmation_is_a_value_error_so_every_cli_reports_it():
    assert issubclass(approver.NotConfirmed, ValueError)


# --- the CLIs ---------------------------------------------------------------------------------


def _book(path: Path) -> Path:
    lesson = dict(id="L-001", recorded_on=datetime.date(2026, 1, 1), skills=["fact-check"],
                  observed="EXAMPLE observation.", evidence="EXAMPLE run notes", cause="EXAMPLE cause.",
                  rule="Quote one unbroken passage.", effect="tighten",
                  guard={"kind": "selfcheck", "ref": "quote-not-in-saved-page"})
    save_lessons(LessonBook.model_validate({"lessons": [lesson]}), path)
    return path


def at_a_terminal(monkeypatch, typed: str) -> list:
    prompts = []
    monkeypatch.setattr(approver, "_is_tty", lambda stream: True)
    monkeypatch.setattr(builtins, "input", lambda prompt="": prompts.append(prompt) or typed)
    return prompts


@pytest.mark.parametrize("command", ["approve", "retire"])
def test_learn_refuses_without_a_terminal(tmp_path, command, capsys):
    path = _book(tmp_path / "lessons.yaml")
    before = path.read_bytes()
    assert learn.main(["--lessons", str(path), command, "L-001", "--approved-by", "Jane Doe"]) == 1
    assert "own terminal" in capsys.readouterr().err
    assert path.read_bytes() == before


@pytest.mark.parametrize("command", ["approve", "retire"])
def test_learn_refuses_a_wrong_phrase(tmp_path, monkeypatch, command, capsys):
    path = _book(tmp_path / "lessons.yaml")
    at_a_terminal(monkeypatch, "yes")
    assert learn.main(["--lessons", str(path), command, "L-001", "--approved-by", "Jane Doe"]) == 1
    assert "not confirmed" in capsys.readouterr().err
    assert load_lessons(path).lessons[0].status == "proposed"


@pytest.mark.parametrize("command, status", [("approve", "approved"), ("retire", "retired")])
def test_learn_proceeds_with_the_right_phrase(tmp_path, monkeypatch, command, status):
    path = _book(tmp_path / "lessons.yaml")
    prompts = at_a_terminal(monkeypatch, f"{command} L-001")
    assert learn.main(["--lessons", str(path), command, "L-001", "--approved-by", "Jane Doe"]) == 0
    saved = load_lessons(path).lessons[0]
    assert saved.status == status and saved.approved_by == "Jane Doe"
    assert f"'{command} L-001'" in prompts[0]


def test_learn_refuses_a_bad_name_or_lesson_before_asking(tmp_path, monkeypatch):
    path = _book(tmp_path / "lessons.yaml")
    prompts = at_a_terminal(monkeypatch, "approve L-001")
    assert learn.main(["--lessons", str(path), "approve", "L-001", "--approved-by", "Claude"]) == 1
    assert learn.main(["--lessons", str(path), "approve", "L-009", "--approved-by", "Jane Doe"]) == 1
    assert prompts == []


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "feeds.yaml"
    path.write_text("allowed_hosts:\n  - github.com\n")
    return path


@pytest.mark.parametrize("module, release", [(rd, "CR26.v33"), (im, "v2026.09.4")])
def test_pin_refuses_without_a_terminal(module, release, config, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(module, "pin_release", lambda *a, **k: called.append(a))
    assert module.main(["--config", str(config), "pin", release, "--approved-by", "Jane Doe"]) == module.EXIT_ERROR
    assert "own terminal" in capsys.readouterr().err and called == []


@pytest.mark.parametrize("module, release", [(rd, "CR26.v33"), (im, "v2026.09.4")])
def test_pin_refuses_a_wrong_phrase(module, release, config, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(module, "pin_release", lambda *a, **k: called.append(a))
    at_a_terminal(monkeypatch, f"pin {release}x")
    assert module.main(["--config", str(config), "pin", release, "--approved-by", "Jane Doe"]) == module.EXIT_ERROR
    assert "not confirmed" in capsys.readouterr().err and called == []


@pytest.mark.parametrize("module, release", [(rd, "CR26.v33"), (im, "v2026.09.4")])
def test_pin_proceeds_with_the_right_phrase(module, release, config, monkeypatch):
    called = []

    def fake(*args, **kwargs):
        called.append(args)
        return {"release": args[0], "approved_by": args[1], "overrides": []}

    monkeypatch.setattr(module, "pin_release", fake)
    at_a_terminal(monkeypatch, f"pin {release}")
    assert module.main(["--config", str(config), "pin", release, "--approved-by", "Jane Doe"]) == module.EXIT_SAME
    assert called == [(release, "Jane Doe")]


@pytest.mark.parametrize("module, release", [(rd, "CR26.v33"), (im, "v2026.09.4")])
def test_pin_refuses_a_tool_name_before_asking(module, release, config, monkeypatch, capsys):
    prompts = at_a_terminal(monkeypatch, f"pin {release}")
    assert module.main(["--config", str(config), "pin", release, "--approved-by", "Claude"]) == module.EXIT_ERROR
    assert "a pin is approved by a person" in capsys.readouterr().err and prompts == []
