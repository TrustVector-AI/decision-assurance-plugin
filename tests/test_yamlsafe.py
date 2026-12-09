"""Every YAML file the plugin reads refuses a repeated key and reports bad syntax."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import yaml

from schemas import validate, yamlsafe
from schemas.learning import load_lessons
from schemas.registry import load_registry

ROOT = Path(__file__).resolve().parents[1]


def test_a_repeated_key_is_an_error_that_names_both_lines():
    with pytest.raises(yamlsafe.DuplicateKeyError, match=r"duplicate key 'low' at line 3 \(first used at line 1\)"):
        yamlsafe.load("low: 1\nhigh: 5\nlow: 2\n")


def test_the_same_key_in_two_different_mappings_is_fine():
    assert yamlsafe.load("a: {low: 1}\nb: {low: 2}\n") == {"a": {"low": 1}, "b": {"low": 2}}


def test_bad_syntax_is_a_value_error_and_still_a_yaml_error():
    with pytest.raises(ValueError) as caught:
        yamlsafe.load("a: [1, 2\nb: 3\n")
    assert isinstance(caught.value, yaml.YAMLError)


def test_no_plugin_code_reads_yaml_any_other_way():
    # PyYAML's own loaders keep the last of two identical keys. Only the watch fetch
    # and diff scripts, which run on the system Python without this package, may differ.
    offenders = []
    for folder in ("schemas", "scripts"):
        for path in sorted((ROOT / folder).glob("*.py")):
            if path.name == "yamlsafe.py":
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id == "yaml"
                        and node.attr in {"safe_load", "load", "full_load", "unsafe_load", "safe_load_all", "load_all"}):
                    offenders.append(f"{folder}/{path.name}:{node.lineno}")
    assert offenders == []


def test_validator_reports_a_repeated_key_in_a_cost_model(tmp_path):
    text = (ROOT / "examples/quickstart/costs/B.yaml").read_text(encoding="utf-8")
    path = tmp_path / "B.yaml"
    path.write_text(text + "\nhorizon_years: 1\n", encoding="utf-8")
    found = validate.problems("cost", path)
    assert len(found) == 1 and "duplicate key 'horizon_years'" in found[0]
    assert validate.main(["cost", str(path)]) == 1


def test_validator_reports_a_file_that_is_not_yaml(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("a: [1, 2\nb: 3\n", encoding="utf-8")
    assert validate.main(["decision", str(path)]) == 1
    assert validate.main(["decision", str(tmp_path / "missing.yaml")]) == 1


def test_registry_with_a_repeated_field_is_refused(tmp_path):
    text = (ROOT / "references/source-registry.yaml").read_text(encoding="utf-8")
    path = tmp_path / "registry.yaml"
    path.write_text(text.replace("  tier: T1\n", "  tier: T1\n  tier: T4\n", 1), encoding="utf-8")
    with pytest.raises(yamlsafe.DuplicateKeyError, match="duplicate key 'tier'"):
        load_registry(path)


def test_lessons_ledger_with_a_repeated_field_is_refused(tmp_path):
    text = (ROOT / "tests/fixtures/lessons/sample.yaml").read_text(encoding="utf-8")
    path = tmp_path / "lessons.yaml"
    path.write_text(text.replace("  status: proposed\n", "  status: proposed\n  status: approved\n", 1), encoding="utf-8")
    with pytest.raises(yamlsafe.DuplicateKeyError, match="duplicate key 'status'"):
        load_lessons(path)
