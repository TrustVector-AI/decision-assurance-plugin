"""Repo-level smoke tests. Feature tests arrive with later build steps."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_project_context_is_not_at_the_plugin_root():
    # Claude Code reads .claude/CLAUDE.md as project context for work in this repository.
    # A CLAUDE.md at a plugin's root is not loaded with the plugin, and plugin validation
    # warns about one.
    assert (ROOT / ".claude" / "CLAUDE.md").is_file()
    assert not (ROOT / "CLAUDE.md").exists()


def test_reports_are_gitignored():
    lines = (ROOT / ".gitignore").read_text().splitlines()
    assert "reports/" in [line.strip() for line in lines]


def test_plugin_manifest_names_the_plugin():
    import json

    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["name"] == "decision-assurance"


def test_plugin_components_exist_with_frontmatter():
    paths = [
        "skills/fact-check/SKILL.md",
        "skills/cost-roi-verify/SKILL.md",
        "skills/decision-tree/SKILL.md",
        "agents/source-verifier.md",
        "commands/assure.md",
    ]
    for relative in paths:
        text = (ROOT / relative).read_text()
        assert text.startswith("---\n"), relative
        assert "description:" in text.split("---")[1], relative


def test_the_plugin_icon_is_a_square_png_with_nothing_but_the_picture():
    import struct
    data = (ROOT / ".claude-plugin" / "icon.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(data) < 2 * 1024 * 1024
    width, height = struct.unpack(">II", data[16:24])
    assert width == height and 512 <= width <= 2048
    kinds, at = [], 8
    while at < len(data):
        (length,), kind = struct.unpack(">I", data[at:at + 4]), data[at + 4:at + 8]
        kinds.append(kind)
        at += 12 + length
    assert kinds[0] == b"IHDR" and kinds[-1] == b"IEND" and at == len(data)
    # no text, no camera data, no time stamp: the file says nothing about who made it or where
    assert not {b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME"} & set(kinds), kinds
