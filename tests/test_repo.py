"""Repo-level smoke tests. Feature tests arrive with later build steps."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_claude_md_exists():
    assert (ROOT / "CLAUDE.md").is_file()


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
