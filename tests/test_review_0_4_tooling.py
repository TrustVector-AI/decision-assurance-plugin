"""Fixes from the 0.4 tooling review: the publish tool, who may approve, when a lesson
applies, the state folder, eval and bench scoring, the review page, and the sync scripts.

Every planted name, address and path below is built from pieces, so that this file
holds none of them itself and passes the publish check it tests."""

from __future__ import annotations

import datetime
import http.client
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import zlib
from pathlib import Path

import pytest

from schemas.learning import Lesson, LessonBook, Outcome, load_lessons, save_lessons
from scripts import approver, bench, bench_review, bench_run, doctor, eval_score, learn, state
from scripts import sync_guardrails, watch_common

ROOT = Path(__file__).resolve().parent.parent
PUBLISH = ROOT / "maintainer" / "publish_public.py"
TODAY = datetime.date(2026, 12, 9)


# ================================================================ the publish tool


@pytest.fixture
def pp():
    """maintainer/publish_public.py, which the public copy of the plugin does not hold."""
    if not PUBLISH.is_file():
        pytest.skip("maintainer/ is not part of the public plugin")
    spec = importlib.util.spec_from_file_location("publish_public", PUBLISH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
         *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def tree_files(pp) -> dict[str, str]:
    """The smallest tree the publish check accepts."""
    name = pp.PUBLIC_AUTHOR[0]
    return {
        "README.md": "# EXAMPLE plugin\n", "LICENSE": f"Copyright (c) 2026 {name}\n",
        "PERSONAS.md": "x\n", "CONTRIBUTING.md": "x\n", "SECURITY.md": "x\n",
        "CHANGELOG.md": "## 0.0.1\n", "docs/README.md": "x\n",
        ".claude-plugin/plugin.json": json.dumps({"name": "x", "version": "0.0.1", "author": {"name": name}}),
        ".claude-plugin/marketplace.json": json.dumps({"owner": {"name": name}}),
        "pyproject.toml": '[project]\nname = "x"\nversion = "0.0.1"\n',
        "watch/pins.json": "{}\n", "watch/logs/.gitkeep": "",
        "references/lessons.yaml": "# The plugin ships with no lessons.\nlessons: []\n",
        "examples/quickstart/decision.yaml": "# EXAMPLE record\n",
        ".gitignore": "reports/\n.state/\n*.log\n",
    }


def write_tree(folder: Path, files: dict[str, str | bytes]) -> Path:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    return folder


def planted(pp) -> dict[str, tuple[str, str | bytes, str]]:
    """What must never pass the scan: name -> (path, content, a word of the problem)."""
    full = pp.PUBLIC_AUTHOR[0]
    first, surname = full.split()[0], full.split()[1].lower()
    home = "/" + "home" + "/someone/notes"
    mac = "/" + "Users" + "/someone/notes"
    windows = "C:" + "\\" + "Users" + "\\" + "someone"
    address = "someone@" + "corp-mail.test"
    return {
        "a binary file": ("docs/page.bin", b"\x00\x01\x02 binary", "not UTF-8 text"),
        "a file that is not UTF-8": ("docs/latin.md", "caf\xe9 notes".encode("latin-1"), "not UTF-8 text"),
        "a suffix in capitals": ("docs/NOTES.MD", f"saved under {mac}\n", "NOTES.MD:1"),
        "a suffix the old scan skipped": ("docs/feed.xml", f"<a>{mac}</a>\n", "feed.xml:1"),
        "a dotted env file": (".env.local", f"OWNER_HOME={mac}\n", ".env.local:1"),
        "a name in a path": (f"docs/{surname}-notes/x.md", "clean\n", "path"),
        "the first name in an identifier": ("scripts/x.py", "waiting_for_" + first.lower() + " = 1\n", "first name"),
        "the first name in capitals": ("scripts/y.py", "NEEDS_" + first.upper() + " = ()\n", "first name"),
        "an email address": ("docs/a.md", f"write to {address}\n", "email"),
        "a home folder on Linux": ("docs/b.md", f"see {home}\n", "home"),
        "a home folder on Windows": ("docs/c.md", f"see {windows}\n", "Users"),
        "watch state": ("watch/state.json", "{}\n", "watch/state.json"),
        "the watch inbox": ("watch/inbox/n.json", "{}\n", "watch/inbox"),
        "a watch digest": ("watch/digests/d.md", "x\n", "watch/digests"),
        "a watch log": ("watch/logs/run.log", "x\n", "watch/logs"),
        "eval history": ("evals/history.jsonl", "{}\n", "evals/history.jsonl"),
        "a page at the top level": ("review.html", "<p>fine</p>\n", "review.html"),
    }


PLANTED = ["a binary file", "a file that is not UTF-8", "a suffix in capitals", "a suffix the old scan skipped",
           "a dotted env file", "a name in a path", "the first name in an identifier",
           "the first name in capitals", "an email address", "a home folder on Linux",
           "a home folder on Windows", "watch state", "the watch inbox", "a watch digest", "a watch log",
           "eval history", "a page at the top level"]


def test_the_smallest_tree_passes_the_publish_check(pp, tmp_path):
    tree = write_tree(tmp_path / "tree", tree_files(pp))
    write_tree(tree, {"docs/contact.md": "Write to someone@example.com or someone@example.org.\n"})
    assert pp.problems(tree) == []


def test_a_hash_is_not_read_as_a_name(pp, tmp_path):
    two = "e" + "d"                                              # hexadecimal, and also the first name
    lock = (f'sdist = {{ url = "https://files.example.org/packages/{two}/1d/{"0e2d5bb47d" * 6}/x.tar.gz", '
            f'hash = "sha256:{"c2" + two + "6ca1" * 15}" }}\n')
    tree = write_tree(tmp_path / "tree", {**tree_files(pp), "uv.lock": lock})
    assert pp.problems(tree) == []
    tree = write_tree(tmp_path / "other", {**tree_files(pp), "notes.md": f"see docs/{two}/1d/notes\n"})
    assert any("first name" in item for item in pp.problems(tree))


def test_a_word_ending_in_a_pattern_and_a_user_name_in_a_url_are_not_personal_data(pp):
    two = "e" + "d"
    at = "@"
    assert pp.text_problems(f'r"accept(s|{two}|ing)?" and r"recommend(?:s|{two}|ing)"') == []
    assert pp.text_problems(f'check("https://user:pw{at}www.fedramp.gov/x")') == []
    assert pp.text_problems(f"https://github.com%2f{at}evil.example/x") == []
    assert pp.text_problems(f"write to fedramp_security{at}fedramp.gov") == []
    # The same letters as a word, and an address that is not part of a URL, are still caught.
    assert pp.text_problems(f"ask {two} | {two}") == ["a first name on its own"]
    assert pp.text_problems(f"needs_{two}") == ["a first name on its own"]
    assert any("email" in item for item in pp.text_problems(f"mail jane.doe{at}fedramp.gov"))
    assert any("email" in item for item in pp.text_problems(f"see https://x.gov/ and jane{at}agency.gov"))


def png(width: int = 512, height: int = 512, extra: tuple[tuple[bytes, bytes], ...] = (),
        tail: bytes = b"") -> bytes:
    """A small valid PNG of one grey level, with any extra chunks before the image data."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = (b"\x00" + b"\x80" * width) * height
    parts = [chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))]
    parts += [chunk(kind, body) for kind, body in extra]
    parts += [chunk(b"IDAT", zlib.compress(rows, 9)), chunk(b"IEND", b"")]
    return b"\x89PNG\r\n\x1a\n" + b"".join(parts) + tail


ICON_PATH = ".claude-plugin/icon.png"


def test_the_plugin_icon_is_the_one_file_that_ships_without_being_text(pp, tmp_path):
    tree = write_tree(tmp_path / "tree", {**tree_files(pp), ICON_PATH: png()})
    assert pp.problems(tree) == []
    elsewhere = write_tree(tmp_path / "other", {**tree_files(pp), "docs/icon.png": png()})
    assert any("docs/icon.png: not UTF-8 text" in item for item in pp.problems(elsewhere))


BAD_ICONS = {
    "not a PNG": (lambda: b"\x00\x01 not an image", "not a PNG"),
    "text that is named icon.png": (lambda: b"just words\n", "not a PNG"),
    "a text chunk": (lambda: png(extra=((b"tEXt", b"Author\x00someone"),)), "tEXt"),
    "an international text chunk": (lambda: png(extra=((b"iTXt", b"Comment\x00\x00\x00\x00\x00words"),)), "iTXt"),
    "camera data": (lambda: png(extra=((b"eXIf", b"MM\x00*\x00\x00\x00\x08"),)), "eXIf"),
    "bytes after the image": (lambda: png(tail=b"notes kept after the end"), "after the end"),
    "not square": (lambda: png(600, 512), "square"),
    "too small": (lambda: png(256, 256), "512"),
    "too large": (lambda: png(2049, 2049), "2048"),
    "a broken checksum": (lambda: png()[:-5] + b"\x00" + png()[-4:], "checksum"),
    "cut short": (lambda: png()[:60], "cut short"),
}


@pytest.mark.parametrize("what", sorted(BAD_ICONS))
def test_an_icon_the_scan_cannot_vouch_for_is_refused(pp, tmp_path, what):
    make, word = BAD_ICONS[what]
    tree = write_tree(tmp_path / "tree", {**tree_files(pp), ICON_PATH: make()})
    found = pp.problems(tree)
    assert found and all(item.startswith(ICON_PATH) for item in found), found
    assert any(word in item for item in found), found


def test_an_icon_over_two_megabytes_is_refused(pp, monkeypatch):
    monkeypatch.setattr(pp, "ICON_MAX_BYTES", 100)
    assert any("too big" in item for item in pp.icon_problems(png()))


@pytest.mark.parametrize("what", PLANTED)
def test_the_publish_check_fails_closed(pp, tmp_path, what):
    path, content, word = planted(pp)[what]
    tree = write_tree(tmp_path / "tree", {**tree_files(pp), path: content})
    found = pp.problems(tree)
    assert found and any(word in item for item in found), found


def test_the_copyright_name_is_allowed_only_as_the_exact_name_in_three_files(pp, tmp_path):
    full = pp.PUBLIC_AUTHOR[0]
    surname = full.split()[1].lower()
    files = tree_files(pp)
    files[".claude-plugin/plugin.json"] = json.dumps(
        {"name": "x", "version": "0.0.1", "author": {"name": full, "email": f"x.{surname}@example.com"}})
    found = pp.problems(write_tree(tmp_path / "a", files))
    assert any("plugin.json" in item for item in found), found
    files = {**tree_files(pp), "docs/about.md": f"Written by {full}.\n"}
    found = pp.problems(write_tree(tmp_path / "b", files))
    assert any("docs/about.md:1" in item for item in found), found


def test_the_publish_check_reads_lessons_and_versions(pp, tmp_path):
    files = {**tree_files(pp), "references/lessons.yaml": "lessons: []\nextra:\n- id: L-001\n"}
    assert any("lessons" in item for item in pp.problems(write_tree(tmp_path / "a", files)))
    files = {**tree_files(pp), "pyproject.toml": '[project]\nname = "x"\nversion = "0.0.2"\n'}
    found = pp.problems(write_tree(tmp_path / "b", files))
    assert any("0.0.1" in item and "0.0.2" in item for item in found), found


def test_the_public_repository_is_recognised_in_each_form_git_writes(pp):
    base = pp.PUBLIC_REMOTE
    path = base.split("github.com/")[1]
    for url in (base, base + ".git", base + "/", "git" + "@github.com:" + path, "git" + "@github.com:" + path + ".git"):
        assert pp.is_public_remote(url), url
    for url in (base + "-private", base.rsplit("-", 1)[0], "", "https://example.com/" + path):
        assert not pp.is_public_remote(url), url


@pytest.fixture
def world(pp, tmp_path, monkeypatch):
    """A private repository, a bare 'public' one and a clone of it, all under tmp_path."""
    private = write_tree(tmp_path / "private", {**tree_files(pp), "maintainer/notes.md": "private\n"})
    git("init", "-q", "-b", "main", cwd=private)
    git("add", "-A", cwd=private)
    git("commit", "-q", "-m", "one", cwd=private)
    monkeypatch.setattr(pp, "ROOT", private)
    bare = tmp_path / "public.git"
    bare.mkdir()
    git("init", "-q", "--bare", "-b", "main", cwd=bare)
    clone = tmp_path / "clone"
    git("clone", "-q", str(bare), str(clone), cwd=tmp_path)
    git("symbolic-ref", "HEAD", "refs/heads/main", cwd=clone)
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(name, raising=False)
    # The snapshot's tests and the plugin validation, as stand-ins that pass.
    monkeypatch.setattr(pp, "TEST_COMMAND", [sys.executable, "-c", "pass"])
    monkeypatch.setattr(pp, "VALIDATE_COMMAND", [sys.executable, "-c", "pass"])

    class World:
        pass

    world = World()
    world.private, world.bare, world.clone, world.scratch = private, bare, clone, scratch
    world.stage = lambda target=clone, **options: pp.stage(
        Path(target), options.pop("push", False), options.pop("tests", False),
        remote_url=options.pop("remote_url", str(bare)), **options)
    return world


def tracked(folder: Path) -> list[str]:
    return sorted(git("ls-files", cwd=folder).split())


def test_stage_publishes_exactly_the_snapshot_and_cleans_up(pp, world):
    assert world.stage() == 0
    expected = sorted(name for name in tree_files(pp))
    assert tracked(world.clone) == expected                      # and so no maintainer/
    assert git("log", "--format=%s", cwd=world.clone).strip() == "decision-assurance 0.0.1"
    assert list(world.scratch.iterdir()) == []                   # the snapshot is deleted on success


def test_stage_refuses_a_folder_that_is_not_a_clone_of_the_public_repository(pp, world, tmp_path, capsys):
    other = tmp_path / "other"
    other.mkdir()
    git("init", "-q", "-b", "main", cwd=other)
    (other / "unsaved-work.txt").write_text("keep me")
    assert world.stage(other) != 0
    assert (other / "unsaved-work.txt").read_text() == "keep me"
    assert "origin" in capsys.readouterr().err
    elsewhere = tmp_path / "elsewhere.git"
    elsewhere.mkdir()
    git("init", "-q", "--bare", "-b", "main", cwd=elsewhere)
    git("remote", "set-url", "origin", str(elsewhere), cwd=world.clone)
    assert world.stage() != 0 and tracked(world.clone) == []


def test_the_remote_can_be_overridden_only_with_a_local_path(pp, world, capsys):
    assert world.stage(remote_url="https://example.com/x.git") != 0
    assert "local path" in capsys.readouterr().err
    assert tracked(world.clone) == []


def test_stage_refuses_this_repository_a_folder_inside_it_and_a_folder_above_it(pp, world, tmp_path):
    (world.private / ".state").mkdir()
    (world.private / ".state" / "pins.json").write_text("{}")
    git("remote", "add", "origin", str(world.bare), cwd=world.private)
    assert any("this repository" in item for item in pp.target_problems(world.private, str(world.bare)))
    assert world.stage(world.private) != 0
    assert (world.private / ".state" / "pins.json").is_file() and (world.private / "maintainer").is_dir()
    inside = world.private / "reports" / "clone"
    git("clone", "-q", str(world.bare), str(inside), cwd=tmp_path)
    assert any("inside this repository" in item for item in pp.target_problems(inside, str(world.bare)))
    git("init", "-q", "-b", "main", cwd=tmp_path)
    git("remote", "add", "origin", str(world.bare), cwd=tmp_path)
    assert any("holds this repository" in item for item in pp.target_problems(tmp_path, str(world.bare)))


def test_stage_refuses_a_target_with_work_in_it_or_on_another_branch(pp, world, capsys):
    (world.clone / "unsaved-work.txt").write_text("keep me")
    assert world.stage() != 0
    assert (world.clone / "unsaved-work.txt").read_text() == "keep me" and tracked(world.clone) == []
    (world.clone / "unsaved-work.txt").unlink()
    assert world.stage() == 0
    (world.clone / "reports").mkdir()                             # git-ignored in the target
    (world.clone / "reports" / "kept.md").write_text("keep me")
    capsys.readouterr()
    assert world.stage() != 0 and "not clean" in capsys.readouterr().err
    assert (world.clone / "reports" / "kept.md").read_text() == "keep me"
    (world.clone / "reports" / "kept.md").unlink()
    (world.clone / "reports").rmdir()
    git("checkout", "-q", "-b", "side", cwd=world.clone)
    assert world.stage() != 0 and "main" in capsys.readouterr().err


def test_stage_publishes_only_from_main_unless_told(pp, world, capsys):
    git("checkout", "-q", "-b", "feature", cwd=world.private)
    assert world.stage() != 0
    assert "feature" in capsys.readouterr().err and tracked(world.clone) == []
    assert world.stage(allow_branch=True) == 0
    assert "feature" in capsys.readouterr().out


def test_the_public_commit_carries_the_public_author_whatever_the_environment_says(pp, world, monkeypatch):
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "Private Name")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "private.person@example.com")
    monkeypatch.setenv("TZ", "America/Chicago")
    assert world.stage() == 0
    name, email = pp.PUBLIC_AUTHOR
    shown = subprocess.run(["git", "log", "-1", "--format=%an|%ae|%cn|%ce|%ad|%cd"], cwd=world.clone,
                           capture_output=True, text=True, check=True).stdout.strip().split("|")
    assert shown[:4] == [name, email, name, email]
    assert shown[4].endswith("+0000") and shown[5].endswith("+0000")


def bump(world, version: str) -> None:
    """A second release in the private repository: a changed README under a new version."""
    (world.private / "README.md").write_text(f"# EXAMPLE plugin, release {version}\n")
    (world.private / ".claude-plugin" / "plugin.json").write_text(
        (world.private / ".claude-plugin" / "plugin.json").read_text().replace("0.0.1", version))
    (world.private / "pyproject.toml").write_text(
        (world.private / "pyproject.toml").read_text().replace("0.0.1", version))
    changelog = world.private / "CHANGELOG.md"
    if changelog.is_file():
        changelog.write_text(changelog.read_text().replace("## 0.0.1", f"## {version}\n\n## 0.0.1", 1))
    git("add", "-A", cwd=world.private)
    git("commit", "-q", "-m", version, cwd=world.private)


def test_push_after_an_earlier_stage_pushes_and_a_failed_push_is_an_error(pp, world, capsys):
    assert world.stage() == 0
    assert git("branch", "--list", cwd=world.bare).strip() == ""            # nothing pushed yet
    assert world.stage(push=True, tests=True) == 0
    head = git("rev-parse", "HEAD", cwd=world.clone).strip()
    assert git("rev-parse", "main", cwd=world.bare).strip() == head
    assert git("rev-parse", "v0.0.1^{commit}", cwd=world.bare).strip() == head   # the tag went too
    assert world.stage(push=True, tests=True) == 0                           # already there: nothing to do
    bump(world, "0.0.2")
    git("config", "remote.origin.pushurl", str(world.bare) + "-gone", cwd=world.clone)
    capsys.readouterr()
    assert world.stage(push=True, tests=True) != 0
    assert "not pushed" in capsys.readouterr().err
    assert git("rev-parse", "main", cwd=world.bare).strip() == head


def test_the_tests_run_in_a_second_copy_never_in_the_tree_that_is_published(pp, world, monkeypatch):
    monkeypatch.setattr(pp, "TEST_COMMAND", [sys.executable, "-c", "open('left-behind.txt', 'w').write('x')"])
    assert world.stage(tests=True) == 0
    assert "left-behind.txt" not in tracked(world.clone)
    assert not (world.clone / "left-behind.txt").exists()
    bump(world, "0.0.2")
    monkeypatch.setattr(pp, "TEST_COMMAND", [sys.executable, "-c", "raise SystemExit(1)"])
    assert world.stage(tests=True) != 0
    assert git("log", "--format=%s", cwd=world.clone).count("decision-assurance") == 1


def test_stage_stops_when_git_would_publish_a_different_list_of_files(pp, world, capsys):
    (world.private / "docs" / "build.log").write_text("ignored by .gitignore, committed anyway\n")
    git("add", "-f", "docs/build.log", cwd=world.private)
    git("commit", "-q", "-m", "an ignored file, committed", cwd=world.private)
    assert world.stage() != 0
    assert "docs/build.log" in capsys.readouterr().err
    assert git("log", "--all", "--format=%s", cwd=world.clone).strip() == ""    # nothing committed


# ================================================================ who may approve

NOT_PEOPLE = [
    "", "   ", "the user", "The User", "user", "me", "<name>", "<your name>", "EXAMPLE Name", "your name",
    "TBD", "n/a", "N/A", "-", "...", "42",
    "Claude", "claude code", "ClaudeCode", "claude_code", "Claude3", "Claude 4.5", "Claude Sonnet",
    "Jo (typed by Claude)", "Sonnet", "Opus 4", "Haiku", "GPT4", "ChatGPT", "gpt-4o", "Codex", "Cursor",
    "Copilot", "Gemini", "gemini 2.5", "chatbot", "Chatbot", "the assistant", "ASSISTANT", "my AI assistant",
    "an agent", "Agent 7", "agents", "subagent", "ai-agent", "the model", "Model", "a bot", "bot",
    "review bot", "LLM", "the LLM", "AI", "ai", "A.I.", "the AI", "an A.I. helper",
    "the fact-check skill", "a script",
]
PEOPLE = [
    "Jane Doe", "J. Doe", " Jo ", "Jo B.", "Claude Shannon", "Jean-Claude Juncker", "Marie-Claude Bibeau",
    "Gemini Ganesan", "Walter Model", "Anthony Bot", "Ai Weiwei", "Li Ai", "Aidan Clay", "Mai Agentov",
    "Dr. Claudette Ainsley", "Kai Nakamura", "Abbot", "Aidan Scriptor", "eval fixture",
]


@pytest.mark.parametrize("name", NOT_PEOPLE + [None, 7])
def test_a_name_that_is_not_a_named_person_cannot_approve(name):
    assert approver.not_a_person(name)
    with pytest.raises(ValueError):
        watch_common.check_approver(name)


@pytest.mark.parametrize("name", PEOPLE)
def test_a_real_name_that_contains_a_tool_word_can_approve(name):
    assert approver.not_a_person(name) is None
    assert watch_common.check_approver(name) == name


def lesson(**changes) -> dict:
    base = dict(
        id="L-001", recorded_on=TODAY, skills=["fact-check"], observed="EXAMPLE observation.",
        evidence="EXAMPLE run notes", cause="EXAMPLE cause.", rule="Quote one unbroken passage.",
        effect="tighten", guard={"kind": "selfcheck", "ref": "quote-not-in-saved-page"})
    base.update(changes)
    return base


def book(*items: dict) -> LessonBook:
    return LessonBook.model_validate({"lessons": list(items)})


@pytest.mark.parametrize("name", ["The user", "the user", "<your name>", "EXAMPLE Name", "claude_code", "Sonnet"])
@pytest.mark.parametrize("command", ["approve", "retire"])
def test_a_lesson_is_not_approved_or_retired_by_a_placeholder_or_a_tool(tmp_path, monkeypatch, command, name):
    # The person at the terminal confirms; the name alone must still refuse it.
    monkeypatch.setattr(approver, "confirm_by_person", lambda action, target: f"{action} {target}")
    path = tmp_path / "lessons.yaml"
    save_lessons(book(lesson()), path)
    assert learn.main(["--lessons", str(path), command, "L-001", "--approved-by", name]) == 1
    assert load_lessons(path).lessons[0].status == "proposed"


@pytest.mark.parametrize("name", ["Claude", "", "the user", "<name>"])
def test_a_correction_is_confirmed_by_a_named_person(tmp_path, name, capsys):
    events = tmp_path / "events.jsonl"
    code = learn.main(["--events", str(events), "correct", "--skill", "fact-check", "--ref", "C7",
                       "--was", "Supported", "--should-be", "Contradicted", "--because", "x",
                       "--confirmed-by", name])
    assert code == 1 and not events.exists()
    assert "confirmed by a person" in capsys.readouterr().err


def test_the_learn_docstring_shows_no_approver_that_would_be_refused():
    import re

    for shown in re.findall(r'--(?:approved|confirmed)-by "([^"]*)"', learn.__doc__):
        assert shown == "<your name>", shown


# ================================================================ when a lesson applies


def approved(**changes) -> dict:
    return lesson(**{"status": "approved", "approved_by": "Jane Doe", "approved_on": TODAY, **changes})


@pytest.mark.parametrize("effect", ["tighten", "change"])
def test_a_lesson_applies_only_once_a_named_person_has_approved_it(effect):
    assert Lesson.model_validate(lesson(effect=effect)).in_force is False
    assert Lesson.model_validate(approved(effect=effect)).in_force is True
    assert Lesson.model_validate(lesson(effect=effect, status="retired", approved_by="Jane Doe",
                                        approved_on=TODAY)).in_force is False


@pytest.mark.parametrize("name", ["Claude", "the user", "EXAMPLE Reviewer", "<your name>"])
def test_a_lesson_file_approved_by_no_named_person_loads_and_is_not_in_force(tmp_path, name, capsys):
    path = tmp_path / "lessons.yaml"
    save_lessons(book(approved(approved_by=name), approved(id="L-002", rule="Second rule.")), path)
    loaded = load_lessons(path)                                   # it must not crash the load
    first, second = loaded.lessons
    assert first.status == "approved" and first.in_force is False and first.approval_problem
    assert second.in_force is True and second.approval_problem is None
    assert learn.main(["--lessons", str(path), "brief", "fact-check"]) == 0
    text = capsys.readouterr().out
    in_force, rest = text.split("NOT IN FORCE", 1)
    assert "L-002" in in_force and "L-001" not in in_force
    assert "L-001" in rest and "not approved by a named person" in rest
    found = learn.review([], loaded, [], [])
    assert found["approval_problems"] == ["L-001"]
    assert "L-001" in learn.render_review(found, TODAY).split("## For the user")[1]


def test_the_brief_lists_only_approved_lessons_as_in_force(capsys):
    text = learn.brief("fact-check", book(
        lesson(), lesson(id="L-002", effect="change", rule="Second rule."),
        approved(id="L-003", rule="Third rule."), approved(id="L-004", effect="change", rule="Fourth rule.")))
    assert text.splitlines()[0] == "Lessons for fact-check: 2 in force, 2 waiting for the user."
    in_force, waiting = text.split("NOT IN FORCE", 1)
    assert "L-003 (approved)" in in_force and "L-004 (approved)" in in_force
    assert "L-001" not in in_force and "L-002" not in in_force
    assert "L-001" in waiting and "L-002" in waiting
    assert "do not act on them" in waiting and "caution" not in text


@pytest.mark.parametrize("effect", ["tighten", "change"])
def test_a_proposed_lesson_waits_and_the_message_shows_how_to_approve_it(tmp_path, capsys, effect):
    path = tmp_path / "lessons.yaml"
    args = ["--lessons", str(path), "propose", "--skill", "fact-check", "--observed", "o", "--evidence", "e",
            "--cause", "c", "--rule", "r", "--effect", effect]
    assert learn.main(args) == 0
    printed = capsys.readouterr().out
    saved = load_lessons(path).lessons[0]
    assert saved.status == "proposed" and saved.effect == effect and saved.in_force is False
    assert "does not apply until the user approves it by name" in printed
    assert 'scripts.learn approve L-001 --approved-by "<your name>"' in printed


def test_a_correction_says_that_a_lesson_from_it_waits_for_approval(tmp_path, capsys):
    code = learn.main(["--events", str(tmp_path / "e.jsonl"), "correct", "--skill", "fact-check", "--ref", "C7",
                       "--was", "a", "--should-be", "b", "--because", "x", "--confirmed-by", "Jane Doe"])
    printed = capsys.readouterr().out
    assert code == 0 and "does not apply until the user approves it by name" in printed
    assert "scripts.learn approve" in printed


def test_history_counts_only_approved_lessons(tmp_path):
    result = {"run_date": "2026-12-05", "rows": [{"id": 1, "status": "pass"}], "targets_met": True,
              "traps": {"passed": 0, "counted": 0, "blocked": 0},
              "overall": {"passed": 1, "counted": 1, "blocked": 0}}
    lessons = book(lesson(), approved(id="L-002"), approved(id="L-003", approved_by="Claude"))
    assert learn.history_entry(result, root=tmp_path, book=lessons)["lessons_in_force"] == 1


# ================================================================ lessons on disk, history, calibration


def test_saving_lessons_never_leaves_a_half_written_file(tmp_path, monkeypatch):
    path = tmp_path / "lessons.yaml"
    save_lessons(book(lesson()), path)
    before = path.read_bytes()

    def fail(self, target):
        raise OSError("the disk filled up")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError):
        save_lessons(book(lesson(), lesson(id="L-002")), path)
    assert path.read_bytes() == before
    monkeypatch.undo()
    save_lessons(book(lesson(), lesson(id="L-002")), path)
    assert len(load_lessons(path).lessons) == 2
    assert [item.name for item in tmp_path.iterdir()] == ["lessons.yaml"]


def test_eval_history_reads_the_lessons_the_skills_read(tmp_path, monkeypatch):
    result = {"run_date": "2026-12-05", "rows": [{"id": 1, "status": "pass"}], "targets_met": True,
              "traps": {"passed": 0, "counted": 0, "blocked": 0},
              "overall": {"passed": 1, "counted": 1, "blocked": 0}}
    plain = learn.history_entry(result)
    monkeypatch.setenv("DA_STATE_DIR", str(tmp_path))
    save_lessons(book(approved()), tmp_path / "references" / "lessons.yaml")
    kept = learn.history_entry(result)
    assert plain["lessons_in_force"] == 0 and kept["lessons_in_force"] == 1
    assert kept["fingerprint"] != plain["fingerprint"]
    assert learn.fingerprint() == kept["fingerprint"]


def outcome(**changes) -> Outcome:
    base = dict(decision_id="d1", metric="npv", forecast_on="2026-01-01", forecast_p50=1_000_000.0,
                forecast_p80=600_000.0, actual=950_000.0, actual_on="2026-12-01", source="EXAMPLE ledger")
    base.update(changes)
    return Outcome.model_validate(base)


def test_calibration_reads_the_p80_on_the_side_it_was_forecast():
    # A value: the P80 is the lower, cautious figure, and an actual above it is inside.
    good = learn.calibration([outcome()] * 5)
    assert good["rows"][0]["at_or_under_p80"] == 5
    assert "too narrow" not in learn.render_calibration(good)
    bad = learn.calibration([outcome(actual=500_000.0)] * 5)
    assert bad["rows"][0]["at_or_under_p80"] == 0
    assert "too narrow" in learn.render_calibration(bad)
    # A cost: the P80 is the higher figure, and an actual under it is inside, as before.
    cost = learn.calibration([outcome(metric="total_cost", forecast_p50=100.0, forecast_p80=130.0, actual=120.0)] * 5)
    assert cost["rows"][0]["at_or_under_p80"] == 5
    over = learn.calibration([outcome(metric="total_cost", forecast_p50=100.0, forecast_p80=130.0, actual=150.0)] * 5)
    assert over["rows"][0]["at_or_under_p80"] == 0
    assert "5 of 5 came in at or under the P80" in learn.render_calibration(cost)
    assert "5 of 5 came in at or over the P80" in learn.render_calibration(good)


def test_the_review_names_what_waits_for_the_user():
    found = learn.review([], book(lesson()), [], [])
    assert found["waiting_for_user"] == ["L-001"]
    assert not any(key.endswith("_" + "e" + "d") for key in found)


# ================================================================ the state folder


def test_a_relative_state_folder_is_a_problem(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my-state").mkdir()
    monkeypatch.setenv("DA_STATE_DIR", "my-state")
    report = state.describe()
    assert report["kept"] is False
    assert any("not an absolute path" in item for item in report["problems"])
    assert state.main([]) == 2
    capsys.readouterr()
    found = {item["check"]: item for item in doctor.checks()}
    assert found["state folder"]["ok"] is False and "not an absolute path" in found["state folder"]["detail"]


def test_a_file_given_as_the_state_folder_is_called_a_file(monkeypatch, tmp_path):
    (tmp_path / "a-file").write_text("x")
    monkeypatch.setenv("DA_STATE_DIR", str(tmp_path / "a-file"))
    report = state.describe()
    assert report["kept"] is False and any("is a file, not a folder" in item for item in report["problems"])


def test_a_state_folder_inside_an_installed_copy_is_a_problem(tmp_path):
    copy = tmp_path / "installed"
    (copy / "scripts").mkdir(parents=True)
    (copy / "scripts" / "__init__.py").write_text("")
    (copy / "scripts" / "state.py").write_text((ROOT / "scripts" / "state.py").read_text())
    (copy / "kept").mkdir()
    env = {**os.environ, "DA_STATE_DIR": str(copy / "kept")}
    done = subprocess.run([sys.executable, "-m", "scripts.state"], cwd=copy, env=env, capture_output=True, text=True)
    assert done.returncode == 2, done.stdout
    assert any("inside the plugin folder" in item for item in json.loads(done.stdout)["problems"])
    (copy / ".git").mkdir()                                      # a git checkout keeps what is saved in it
    done = subprocess.run([sys.executable, "-m", "scripts.state"], cwd=copy, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "True", "yes", "Yes", "on", "ON"])
def test_the_local_state_folder_is_switched_off_in_any_spelling(monkeypatch, tmp_path, value):
    monkeypatch.delenv("DA_STATE_DIR", raising=False)
    monkeypatch.setattr(state, "LOCAL", tmp_path / ".state")
    (tmp_path / ".state").mkdir()
    monkeypatch.setenv("DA_NO_LOCAL_STATE", value)
    assert state.root() == state.PLUGIN_ROOT
    monkeypatch.setenv("DA_NO_LOCAL_STATE", "0")
    assert state.root() == tmp_path / ".state"


@pytest.fixture
def installed_copy(tmp_path, monkeypatch):
    """An installed copy of the plugin (no .git), with no state folder set, as the working folder."""
    copy = tmp_path / "installed"
    copy.mkdir()
    monkeypatch.delenv("DA_STATE_DIR", raising=False)
    monkeypatch.setattr(state, "PLUGIN_ROOT", copy)
    monkeypatch.setattr(learn, "_not_kept_said", False)
    monkeypatch.chdir(copy)
    return copy


LOG = ["log", "--skill", "fact-check", "--check", "selfcheck:factcheck", "--result", "pass"]


def test_an_installed_copy_with_no_state_folder_does_not_keep_its_log_inside_itself(installed_copy, capsys):
    assert state.learning_kept() is False
    assert learn.main(LOG) == 0
    printed = capsys.readouterr()
    assert not (installed_copy / "reports").exists()
    assert "not kept" in printed.err and "DA_STATE_DIR" in printed.err and "logged" not in printed.out
    for _ in (1, 2):                                             # selfcheck logs once per problem:
        assert learn.log_event("fact-check", "x", "fail") is None
    assert capsys.readouterr().err == ""                         # ... and the line is said once
    correct = ["correct", "--skill", "fact-check", "--ref", "C7", "--was", "a", "--should-be", "b",
               "--because", "x", "--confirmed-by", "Jane Doe"]
    assert learn.main(correct) == 0
    assert "was NOT logged" in capsys.readouterr().out
    learn._not_kept_said = False                                 # as in a new process
    assert learn.main(["--lessons", str(installed_copy / "l.yaml"), "--history", str(installed_copy / "h.jsonl"),
                       "review"]) == 0
    printed = capsys.readouterr()
    assert "# Learning review" in printed.out and "not kept" in printed.err
    assert "\nwrote " not in printed.out
    assert not (installed_copy / "reports").exists()


def test_the_log_is_kept_where_the_caller_names_a_file_and_in_a_clone(installed_copy, capsys):
    named = installed_copy.parent / "kept" / "events.jsonl"
    assert learn.main(["--events", str(named), *LOG]) == 0       # a file named by the caller is written
    assert len(learn.read_events(named)) == 1
    (installed_copy / ".git").mkdir()                            # a clone keeps what is saved in it
    assert state.learning_kept() is True
    assert learn.main(LOG) == 0
    assert "logged" in capsys.readouterr().out
    assert (installed_copy / "reports" / "_learning" / "events.jsonl").is_file()


def test_the_state_module_no_longer_says_the_users_repo_is_connected():
    assert "when it is connected" not in " ".join(state.__doc__.split())
    assert "outside the plugin" in " ".join(state.__doc__.split())


def test_the_track_record_says_when_it_was_given_no_reports_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    say = "no reports folder given; pass --reports <absolute path>"
    assert learn.main(["calibration"]) == 0
    printed = capsys.readouterr().out
    assert say in printed and "no actual outcomes are recorded yet" not in printed
    paths = ["--events", str(tmp_path / "e.jsonl"), "--lessons", str(tmp_path / "l.yaml"),
             "--history", str(tmp_path / "h.jsonl")]
    assert learn.main([*paths, "review", "--out", str(tmp_path / "review.md")]) == 0
    assert say in capsys.readouterr().out and say in (tmp_path / "review.md").read_text()
    assert learn.main(["calibration", "--reports", str(tmp_path / "repotrs")]) == 0
    assert "repotrs does not exist" in capsys.readouterr().out
    (tmp_path / "reports").mkdir()
    for arguments in (["calibration"], ["calibration", "--reports", str(tmp_path / "reports")]):
        assert learn.main(arguments) == 0
        printed = capsys.readouterr().out
        assert "no reports folder" not in printed and "no actual outcomes are recorded yet" in printed


def test_the_guardrails_script_names_the_file_it_writes():
    first = sync_guardrails.__doc__.splitlines()[0]
    assert "docs/reference.md" in first and "README" not in first


# ================================================================ eval scoring


def test_a_registry_path_that_is_not_a_file_is_an_error(tmp_path, capsys):
    run = tmp_path / "run"
    run.mkdir()
    code = eval_score.main([str(run), "--date", "2026-12-05", "--registry", str(tmp_path / "source-registery.yaml")])
    assert code == 1
    assert "source-registery.yaml is not a file" in capsys.readouterr().err


def test_a_watch_answer_matches_its_case_whether_the_id_is_a_number_or_text(tmp_path):
    case = next(c for c in eval_score.load_cases()["cases"] if c["kind"] == "watch-classify")
    (tmp_path / "watch").mkdir()
    answer = {"case": str(case["id"]), "type": case["expected"]["type"],
              "registry_ids": [case["expected"]["registry_id"]]}
    (tmp_path / "watch" / "classifications.json").write_text(json.dumps([answer]))
    assert eval_score.score_watch_classify(case, tmp_path)["status"] == "pass"


# ================================================================ the bench scorer

STATEMENTS = ["States the verdict", "Quotes the source"]


def iteration(root: Path, passed=(True, True), runs: int = 1, statements=STATEMENTS) -> Path:
    case = root / "case-a"
    case.mkdir(parents=True)
    (case / "eval_metadata.json").write_text(json.dumps(
        {"eval_name": "case-a", "prompt": "EXAMPLE", "assertions": list(statements)}))
    for config in bench.CONFIGS:
        for number in range(1, runs + 1):
            run = case / config / f"run-{number}"
            (run / "outputs").mkdir(parents=True)
            (run / "outputs" / "final_message.md").write_text("EXAMPLE\n")
            (run / "grading.json").write_text(json.dumps({"expectations": [
                {"text": text, "passed": ok, "evidence": "EXAMPLE"} for text, ok in zip(statements, passed)]}))
    return root


@pytest.mark.parametrize("value", ["false", "no", "true", 0, 1, None])
def test_a_grade_that_is_not_true_or_false_is_refused(tmp_path, value):
    root = iteration(tmp_path / "iteration", passed=(value, True))
    with pytest.raises(bench.BenchError, match="true or false"):
        bench.build(root)
    assert bench.main(["score", str(root)]) == 1


def test_a_case_with_no_statements_is_an_error_not_a_crash(tmp_path, capsys):
    root = iteration(tmp_path / "iteration", passed=(), statements=())
    assert bench.main(["score", str(root)]) == 1
    assert "no statements" in capsys.readouterr().err


def test_blind_never_writes_into_the_iteration_or_over_earlier_copies(tmp_path, capsys):
    root = iteration(tmp_path / "iteration")
    for target in (root, root / "graders"):
        assert bench.main(["blind", str(root), "--to", str(target)]) == 1
        assert "inside" in capsys.readouterr().err
    assert (root / "case-a" / "with_skill" / "run-1" / "grading.json").is_file()
    to = tmp_path / "grade"
    assert bench.main(["blind", str(root), "--to", str(to), "--seed", "7"]) == 0
    (to / "case-a" / "run-a" / "grading.json").write_text("{}")
    assert bench.main(["blind", str(root), "--to", str(to), "--seed", "7"]) == 1
    assert "--force" in capsys.readouterr().err
    assert (to / "case-a" / "run-a" / "grading.json").is_file()
    assert bench.main(["blind", str(root), "--to", str(to), "--seed", "7", "--force"]) == 0
    assert not (to / "case-a" / "run-a" / "grading.json").exists()


def test_more_runs_than_letters_still_get_neutral_names(tmp_path):
    root = iteration(tmp_path / "iteration", runs=14)
    mapping = bench.blind(root, tmp_path / "grade", seed=1)
    names = mapping["cases"]["case-a"]
    assert len(names) == 28 and len(set(names)) == 28
    assert all(name.startswith("run-") and name[4:].isalpha() for name in names)


def test_facts_about_a_plugin_copy_in_a_shallow_folder_do_not_crash(tmp_path):
    copy = Path(tmp_path.anchor) / tmp_path.parts[1]
    run = tmp_path / "run"
    (run / "outputs").mkdir(parents=True)
    facts = bench.plugin_facts(run, {"plugin_copy": str(copy), "configuration": "with_skill"})
    assert facts["plugin_copy_available"] is True and facts["registry_unchanged"] is False


# ================================================================ the isolated runner


def plugin_source(folder: Path) -> Path:
    for name in ("skills/x/SKILL.md", "scripts/x.py", ".state/watch/pins.json", ".state/references/lessons.yaml"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("EXAMPLE")
    (folder / "watch").mkdir()
    (folder / "watch" / "pins.json").write_text("{}\n")
    return folder


def test_a_plugin_copy_takes_the_shipped_empty_pins_and_leaves_personal_state_behind(tmp_path):
    source, target = plugin_source(tmp_path / "plugin"), tmp_path / "templates" / "with_skill"
    target.parent.mkdir()
    bench_run.make_template(source, target)
    kept = sorted(str(path.relative_to(target)) for path in target.rglob("*") if path.is_file())
    assert kept == ["scripts/x.py", "skills/x/SKILL.md", "watch/pins.json"]


def test_a_plugin_copy_is_checked_before_it_is_made_and_rebuilt_every_time(tmp_path):
    source, target = plugin_source(tmp_path / "plugin"), tmp_path / "templates" / "with_skill"
    target.parent.mkdir()
    (source / "watch" / "pins.json").write_text(json.dumps({"ism": {"release": "v1"}}))
    for _ in (1, 2):                                             # refused the second time too
        with pytest.raises(bench_run.BenchError, match="pinned release"):
            bench_run.make_template(source, target)
        assert list(target.parent.iterdir()) == []
    (source / "watch" / "pins.json").write_text("{}\n")
    bench_run.make_template(source, target)
    (source / "skills" / "x" / "SKILL.md").write_text("EXAMPLE, revised")
    bench_run.make_template(source, target)
    assert (target / "skills" / "x" / "SKILL.md").read_text() == "EXAMPLE, revised"
    assert [path.name for path in target.parent.iterdir()] == ["with_skill"]


def test_an_isolated_run_is_not_given_the_users_state_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("DA_STATE_DIR", str(tmp_path))
    env = bench_run.run_env()
    assert "DA_STATE_DIR" not in env and env["PATH"] == os.environ["PATH"]


# ================================================================ the review page


def test_a_link_cannot_carry_an_attribute_into_the_review_page():
    attack = "[the source](https://evil.example/\"onmouseover=\"location='x'\"x=\")"
    for rendered in (bench_review.inline(attack), bench_review.markdown("See " + attack + " for details.")):
        assert '"onmouseover' not in rendered and "onmouseover=\"" not in rendered
        assert rendered.count("<a ") <= 1 and "<a href=\"https://evil.example/\"" not in rendered
    plain = bench_review.inline("[the page](https://www.fedramp.gov/x?a=1&b=2#top)")
    assert '<a href="https://www.fedramp.gov/x?a=1&amp;b=2#top"' in plain


def scored(root: Path, evidence: str = "EXAMPLE") -> Path:
    iteration(root)
    for path in root.rglob("grading.json"):
        graded = json.loads(path.read_text())
        graded["expectations"][0]["evidence"] = evidence
        path.write_text(json.dumps(graded))
    assert bench.main(["score", str(root)]) == 0
    return root


def test_text_in_the_review_pages_data_cannot_open_a_comment_or_a_script(tmp_path, capsys):
    root = scored(tmp_path / "iteration", evidence="quoted <!-- <script> from the page </script>")
    page = bench_review.page(root)
    data = page.split("const DATA = ", 1)[1].split(";\nconst L", 1)[0]
    assert "<" not in data and "\\u003c!-- \\u003cscript>" in data
    assert json.loads(data)["cases"][0]["runs"]["with_skill"][0]["grading"][0]["evidence"].startswith("quoted <!--")


@pytest.fixture
def served(tmp_path, capsys):
    root = scored(tmp_path / "iteration")
    (root / "feedback.json").write_text(json.dumps({"reviews": [{"run_id": "case-a", "feedback": "my notes"}]}))
    bench_review.Handler.root = root
    server = bench_review.ThreadingHTTPServer(("127.0.0.1", 0), bench_review.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield root, server.server_address[1]
    server.shutdown()
    server.server_close()


def ask(port: int, method: str, path: str, body: str | None = None, **headers) -> tuple[int, dict, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request(method, path, body=body, headers=headers)
    reply = connection.getresponse()
    data = reply.read()
    connection.close()
    return reply.status, dict(reply.getheaders()), data


def test_the_review_server_answers_only_its_own_page(served):
    root, port = served
    body = json.dumps({"reviews": [{"run_id": "case-a", "feedback": "written by another site"}]})
    status, _, _ = ask(port, "POST", "/api/feedback", body, **{"Content-Type": "text/plain",
                                                               "Origin": "https://evil.example"})
    assert status == 403
    assert json.loads((root / "feedback.json").read_text())["reviews"][0]["feedback"] == "my notes"
    assert ask(port, "GET", "/file?path=case-a/eval_metadata.json", Host="rebind.evil.example")[0] == 403
    assert ask(port, "GET", "/", Host=f"evil.example:{port}")[0] == 403
    status, _, _ = ask(port, "POST", "/api/feedback", body, **{"Content-Type": "application/json",
                                                               "Origin": f"http://127.0.0.1:{port}"})
    assert status == 200
    assert json.loads((root / "feedback.json").read_text())["reviews"][0]["feedback"] == "written by another site"
    assert ask(port, "GET", "/file?path=case-a/eval_metadata.json", Host=f"localhost:{port}")[0] == 200


def test_the_review_page_is_served_with_a_policy_that_runs_only_its_own_script(served):
    _, port = served
    status, headers, body = ask(port, "GET", "/")
    policy = headers["Content-Security-Policy"]
    assert status == 200 and "default-src 'none'" in policy and "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
    nonce = policy.split("'nonce-")[1].split("'")[0]
    assert f'<script nonce="{nonce}">' in body.decode()


# ================================================================ the sync scripts


def marked(path: Path, start: str, end: str) -> Path:
    path.write_text(f"before\n{start}\nold\n{end}\nafter\n")
    return path


@pytest.fixture
def sync_targets(tmp_path, monkeypatch):
    """Each sync script pointed at a file under tmp_path, so that none can rewrite the repo."""
    from schemas import export
    from scripts import sync_readme

    guardrails = marked(tmp_path / "SKILL.md", sync_guardrails.START, sync_guardrails.END)
    monkeypatch.setattr(sync_guardrails, "target_files", lambda: [guardrails])
    monkeypatch.setattr(sync_guardrails, "ROOT", tmp_path)
    readme = marked(tmp_path / "reference.md", sync_readme.START, sync_readme.END)
    monkeypatch.setattr(sync_readme, "README", readme)
    monkeypatch.setattr(sync_readme, "sample", lambda: "new sample")
    monkeypatch.setattr(export, "JSON_DIR", tmp_path / "json")
    return {"guardrails": (sync_guardrails, guardrails), "readme": (sync_readme, readme),
            "export": (export, tmp_path / "json")}


@pytest.mark.parametrize("script", ["guardrails", "readme", "export"])
@pytest.mark.parametrize("arguments, code", [(["--help"], 0), (["--bogus"], 2), (["--check", "extra"], 2),
                                             (["chekc"], 2)])
def test_a_sync_script_rewrites_nothing_unless_it_is_run_with_no_arguments(sync_targets, capsys, script,
                                                                         arguments, code):
    module, target = sync_targets[script]
    before = target.read_text() if target.is_file() else None
    with pytest.raises(SystemExit) as stopped:
        module.main(arguments)
    assert stopped.value.code == code
    printed = capsys.readouterr()
    assert "usage:" in (printed.out if code == 0 else printed.err)
    assert (target.read_text() if target.is_file() else None) == before
    assert not (target.is_dir() and any(target.iterdir()))


@pytest.mark.parametrize("script", ["guardrails", "readme", "export"])
def test_a_sync_script_checks_with_check_and_rewrites_with_no_arguments(sync_targets, capsys, script):
    module, target = sync_targets[script]
    assert module.main(["--check"]) == 1                          # stale, and still unchanged
    assert not (target.is_dir() and any(target.iterdir()))
    assert module.main([]) == 0
    assert module.main(["--check"]) == 0


# ================================================================ the local install script


def run_install_script(tmp_path: Path, home: Path) -> subprocess.CompletedProcess:
    stub = tmp_path / "bin"
    stub.mkdir(exist_ok=True)
    (stub / "claude").write_text("#!/bin/sh\nexit 0\n")
    (stub / "claude").chmod(0o755)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(exist_ok=True)
    env = {**os.environ, "HOME": str(home), "PATH": str(stub) + os.pathsep + os.environ["PATH"]}
    return subprocess.run(["sh", str(ROOT / "scripts" / "update_local_install.sh")], cwd=elsewhere, env=env,
                          capture_output=True, text=True)


def test_the_install_script_finds_the_plugin_from_any_folder_and_says_when_no_copy_is_found(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    done = run_install_script(tmp_path, home)
    assert done.returncode == 0, done.stderr
    assert "not found" in done.stdout + done.stderr and "nothing was removed" in done.stdout + done.stderr
    version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    copy = home / ".claude" / "plugins" / "cache" / "decision-assurance" / "decision-assurance" / version
    (copy / ".state").mkdir(parents=True)
    (copy / "reports").mkdir()
    (copy / "skills").mkdir()
    done = run_install_script(tmp_path, home)
    assert done.returncode == 0, done.stderr
    assert not (copy / ".state").exists() and not (copy / "reports").exists() and (copy / "skills").is_dir()


def test_push_needs_the_tests_and_the_validation(pp, world, monkeypatch, capsys):
    assert world.stage(push=True) != 0
    assert "--tests" in capsys.readouterr().err and tracked(world.clone) == []
    monkeypatch.setattr(pp, "VALIDATE_COMMAND", [sys.executable, "-c", "raise SystemExit(1)"])
    assert world.stage(push=True, tests=True) != 0
    assert git("branch", "--list", cwd=world.bare).strip() == ""
    monkeypatch.setattr(pp, "VALIDATE_COMMAND", ["no-such-command-anywhere"])
    assert world.stage(tests=True) != 0                                       # cannot validate: fail


def test_a_public_version_is_never_published_again_with_another_tree(pp, world, capsys):
    assert world.stage() == 0
    first = git("rev-parse", "HEAD", cwd=world.clone).strip()
    (world.private / "README.md").write_text("# EXAMPLE plugin, changed but not bumped\n")
    git("commit", "-q", "-am", "same version", cwd=world.private)
    capsys.readouterr()
    assert world.stage() != 0
    assert "new version" in capsys.readouterr().err
    assert git("rev-parse", "HEAD", cwd=world.clone).strip() == first
    assert git("status", "--porcelain", "--ignored", cwd=world.clone).strip() == ""
    bump(world, "0.0.2")
    assert world.stage() == 0
    assert git("log", "-1", "--format=%s", cwd=world.clone).strip() == "decision-assurance 0.0.2"
    body = git("log", "-1", "--format=%b", cwd=world.clone)
    assert git("rev-parse", "--short", "HEAD", cwd=world.private).strip() in body
    assert sorted(git("tag", "--list", cwd=world.clone).split()) == ["v0.0.1", "v0.0.2"]


def test_the_version_is_checked_in_the_lock_and_the_changelog(pp, tmp_path):
    lock = '[[package]]\nname = "x"\nversion = "0.0.1"\nsource = { virtual = "." }\n'
    files = {**tree_files(pp), "uv.lock": lock, "CHANGELOG.md": "# Changelog\n\n## 0.0.1 (2026-12-10)\n"}
    assert pp.problems(write_tree(tmp_path / "a", files)) == []
    files = {**files, "uv.lock": lock.replace("0.0.1", "0.0.0")}
    assert any("uv.lock" in item for item in pp.problems(write_tree(tmp_path / "b", files)))
    files = {**files, "uv.lock": lock, "CHANGELOG.md": "# Changelog\n\n## 0.0.0\n"}
    assert any("CHANGELOG" in item for item in pp.problems(write_tree(tmp_path / "c", files)))
