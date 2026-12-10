"""The public documentation: links resolve, examples are fictional, nothing personal ships."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGES = sorted(p for p in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), ROOT / "examples" / "README.md"])
EXAMPLES = ("quickstart", "kestrel", "fernhill", "quarry")
# Written in pieces so this file itself holds no local path.
LOCAL_PATH = re.compile("|".join("/" + name + "/" for name in ("Users", "Volumes", "private" + "/tmp", "home")))


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_relative_link_resolves(page):
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
        if re.match(r"https?:|mailto:", target):
            continue
        assert (page.parent / target).exists(), f"{page.relative_to(ROOT)} links to {target}"


def test_the_docs_cover_every_skill_and_command():
    for skill in (ROOT / "skills").iterdir():
        if (skill / "SKILL.md").is_file():
            assert (ROOT / "docs" / "skills" / f"{skill.name}.md").is_file(), skill.name
    commands = (ROOT / "docs" / "commands.md").read_text(encoding="utf-8")
    for command in (ROOT / "commands").glob("*.md"):
        assert f"/{command.stem}" in commands, command.stem


@pytest.mark.parametrize("name", EXAMPLES)
def test_each_example_is_marked_fictional_and_has_sample_output(name):
    folder = ROOT / "examples" / name
    record = (folder / "decision.yaml").read_text(encoding="utf-8")
    assert "EXAMPLE" in record.splitlines()[0]
    assert any((folder / "sample-output").glob("*.md"))
    personas = (ROOT / "PERSONAS.md").read_text(encoding="utf-8")
    assert f"examples/{name}/" in personas


def test_sample_output_holds_no_local_paths():
    for path in (ROOT / "examples").rglob("sample-output/**/*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            assert not LOCAL_PATH.search(text), path.relative_to(ROOT)


# --- instruction text that has gone wrong before ------------------------------------------

INSTRUCTIONS = sorted(
    [*(ROOT / "skills").rglob("*.md"), *(ROOT / "commands").glob("*.md"), *(ROOT / "agents").glob("*.md"),
     *(ROOT / "references").glob("*.md")]
)
COMMAND_FILES = sorted([*(ROOT / "skills").glob("*/SKILL.md"), *(ROOT / "commands").glob("*.md")])
EVERY_TEXT = sorted({*PAGES, *INSTRUCTIONS, *(ROOT / "libraries").glob("*.yaml"),
                     *(ROOT / "examples").glob("*/decision.yaml")})


def test_the_check_status_is_written_as_the_schema_has_it():
    from schemas.verdict import NEEDS_CONFIRMATION

    assert NEEDS_CONFIRMATION == "needs user confirmation"
    for path in [*INSTRUCTIONS, *PAGES]:
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert "needs the user confirmation" not in text, path.relative_to(ROOT)
        assert "needs the user's confirmation" not in text.replace(
            "waits on the user's confirmation", ""), path.relative_to(ROOT)


def command_snippets(text: str) -> list[str]:
    """What a reader would run: every line of a fenced block, and every inline code span
    that starts like a command or a shell redirect."""
    snippets, fenced, prose = [], False, []
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        (snippets if fenced else prose).append(line)
    for span in re.findall(r"`([^`\n]+)`", "\n".join(prose)):
        if re.match(r"(uv run|python3?|cd|>|--\w)", span.strip()):
            snippets.append(span)
    return snippets


@pytest.mark.parametrize("path", COMMAND_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_command_writes_reports_to_a_relative_path(path):
    """Every command runs after a cd to the plugin root, so a relative reports/ path would
    land inside the plugin. The files name REPORTS once and use it."""
    text = path.read_text(encoding="utf-8")
    for snippet in command_snippets(text):
        assert not re.search(r"(^|[\s>=])reports/", snippet), f"{path.relative_to(ROOT)}: {snippet}"
    if "$REPORTS" in text:
        assert "**REPORTS** is the absolute path" in " ".join(text.split()), path.relative_to(ROOT)


def test_the_libraries_script_is_never_run_with_bare_python():
    # scripts.libraries imports the schemas, which need the project environment.
    for path in EVERY_TEXT:
        text = path.read_text(encoding="utf-8")
        assert "python3 -m scripts.libraries" not in text, path.relative_to(ROOT)
    scripts = (ROOT / "docs" / "scripts.md").read_text(encoding="utf-8")
    section = scripts.split("## scripts.libraries", 1)[1].split("\n## ", 1)[0]
    assert "Standard library only" not in section


def test_the_privacy_page_lists_every_guardrail():
    from scripts import sync_guardrails

    page = " ".join((ROOT / "docs" / "concepts" / "privacy-and-state.md").read_text(encoding="utf-8").split())
    names = re.findall(r"^- \*\*([^*]+)\*\*", sync_guardrails.block(), flags=re.M)
    assert len(names) == 15
    for name in names:
        assert f"**{name}**" in page, name
    assert "word for word:" not in page


@pytest.mark.parametrize("phrase", [
    "leaves your machine", "never sent anywhere", "stay on your machine",
    "Send your decision record anywhere", "Mirrors are not sources", "it is never cited",
    "confirmed by hand", "applies as soon as it is recorded", "from the moment it is recorded",
])
def test_no_page_makes_a_promise_the_plugin_does_not_keep(phrase):
    for path in [*PAGES, *INSTRUCTIONS]:
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert phrase not in text, path.relative_to(ROOT)


def test_the_public_pages_say_the_tool_can_be_wrong():
    sentence = "means the quoted source said so on the date shown, not that a requirement has been met"
    for name in ("README.md", "docs/faq.md"):
        assert sentence in " ".join((ROOT / name).read_text(encoding="utf-8").split()), name


def test_the_docs_say_no_lesson_applies_before_approval():
    learning = " ".join((ROOT / "docs" / "concepts" / "learning.md").read_text(encoding="utf-8").split())
    assert "Nothing it learns takes effect until you approve it" in learning
    assert "whether it only adds a caution or changes the method" in learning
    changelog = " ".join((ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split())
    assert "every lesson now waits for approval" in changelog


def test_the_readme_names_the_version_that_ships():
    import json

    version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    assert f"early release ({version})" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_page_for_agents_says_how_to_install_and_use_the_plugin():
    page = (ROOT / "robots.md").read_text(encoding="utf-8")
    flat = " ".join(page.split())
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for line in ("/plugin marketplace add TrustVector-AI/decision-assurance-plugin",
                 "/plugin install decision-assurance@decision-assurance"):
        assert line in readme and line in page
    assert "claude plugin marketplace add TrustVector-AI/decision-assurance-plugin" in page
    assert "claude plugin install decision-assurance@decision-assurance" in page
    assert "/decision-assurance:setup" in page and "Restart Claude Code" in flat
    for skill in (ROOT / "skills").glob("*/SKILL.md"):
        assert f"`{skill.parent.name}`" in page, skill.parent.name
    for command in (ROOT / "commands").glob("*.md"):
        assert f"/decision-assurance:{command.stem}" in page, command.stem
    # what an agent must not do for the person
    assert "Never approve" in flat and "only when the person asks" in flat
    assert "can be wrong" in flat
    # the pages a reader starts from point to it
    assert "(robots.md)" in readme
    assert "(robots.md)" in (ROOT / "AGENTS.md").read_text(encoding="utf-8")

