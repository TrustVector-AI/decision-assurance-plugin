"""The small JSON Schema validator used on downloaded rules releases."""

import pytest

from scripts.mini_jsonschema import compile_pattern, describe, same, validate

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["info", "rules"],
    "additionalProperties": False,
    "properties": {
        "info": {"type": "object", "required": ["version"],
                 "properties": {"version": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}}},
        "rules": {
            "type": "object",
            "patternProperties": {"^EX-[A-Z]{3}-\\d{2}$": {"$ref": "#/$defs/rule"}},
            "additionalProperties": False,
        },
    },
    "$defs": {
        "rule": {
            "type": "object",
            "required": ["statement"],
            "properties": {
                "statement": {"type": "string", "minLength": 1},
                "class": {"enum": ["A", "B", "C"]},
                "tags": {"type": "array", "items": {"type": "string"}, "uniqueItems": True, "minItems": 1},
                "effective": {"oneOf": [{"type": "string"}, {"type": "null"}]},
                "weight": {"type": "integer", "minimum": 1, "maximum": 5},
            },
        }
    },
}


def good() -> dict:
    return {
        "info": {"version": "2026-12-04"},
        "rules": {"EX-ABC-01": {"statement": "EXAMPLE", "class": "B", "tags": ["x"],
                                "effective": None, "weight": 3}},
    }


def test_valid_instance():
    assert validate(good(), SCHEMA) == ([], [])


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda d: d.pop("info"), "$: missing required property 'info'"),
        (lambda d: d.update(extra=1), "$: unexpected property 'extra'"),
        (lambda d: d["info"].update(version="Dec 4"), "info.version: does not match pattern"),
        (lambda d: d["rules"].update({"bad-id": {}}), "rules: unexpected property 'bad-id'"),
        (lambda d: d["rules"]["EX-ABC-01"].pop("statement"), "rules.EX-ABC-01: missing required property 'statement'"),
        (lambda d: d["rules"]["EX-ABC-01"].update(statement=""), "rules.EX-ABC-01.statement: shorter than 1"),
        (lambda d: d["rules"]["EX-ABC-01"].update({"class": "Z"}), "rules.EX-ABC-01.class: 'Z' is not one of"),
        (lambda d: d["rules"]["EX-ABC-01"].update(tags=["x", "x"]), "rules.EX-ABC-01.tags: items are not unique"),
        (lambda d: d["rules"]["EX-ABC-01"].update(tags=[]), "rules.EX-ABC-01.tags: fewer than 1 items"),
        (lambda d: d["rules"]["EX-ABC-01"].update(tags=[1]), "rules.EX-ABC-01.tags[0]: expected string, found int"),
        (lambda d: d["rules"]["EX-ABC-01"].update(effective=5), "rules.EX-ABC-01.effective: matches 0 of the oneOf"),
        (lambda d: d["rules"]["EX-ABC-01"].update(weight=9), "rules.EX-ABC-01.weight: above the maximum 5"),
        (lambda d: d["rules"]["EX-ABC-01"].update(weight=True), "rules.EX-ABC-01.weight: expected integer, found bool"),
    ],
)
def test_each_failure_is_reported_with_its_path(change, message):
    data = good()
    change(data)
    problems, _ = validate(data, SCHEMA)
    assert any(p.startswith(message) for p in problems), problems


def test_unchecked_keywords_are_named_not_ignored():
    schema = {"type": "string", "format": "date", "contentEncoding": "base64", "description": "x"}
    assert validate("anything", schema) == ([], ["contentEncoding", "format"])


def test_combinators_and_conditionals():
    schema = {
        "allOf": [{"type": "object"}],
        "anyOf": [{"required": ["a"]}, {"required": ["b"]}],
        "not": {"required": ["forbidden"]},
        "if": {"properties": {"kind": {"const": "dated"}}, "required": ["kind"]},
        "then": {"required": ["date"]},
        "else": {"required": ["reason"]},
    }
    assert validate({"a": 1, "kind": "dated", "date": "x"}, schema)[0] == []
    assert validate({"a": 1, "kind": "other", "reason": "x"}, schema)[0] == []
    assert validate({"kind": "dated", "date": "x"}, schema)[0] == ["$: matches none of the anyOf alternatives"]
    assert validate({"a": 1, "kind": "dated"}, schema)[0] == ["$: missing required property 'date'"]
    assert validate({"a": 1, "forbidden": 1, "reason": "x"}, schema)[0] == [
        "$: matches a schema it must not match"
    ]


def test_unresolvable_and_remote_references_are_problems():
    assert validate(1, {"$ref": "#/$defs/missing"})[0][0].startswith("$: cannot resolve")
    assert "only local references" in validate(1, {"$ref": "https://example.gov/s.json"})[0][0]


def test_boolean_schemas_and_tuples():
    assert validate([1, "a", 2.5], {"prefixItems": [{"type": "integer"}, {"type": "string"}],
                                    "items": {"type": "number"}})[0] == []
    assert validate([1], {"items": False})[0] == ["[0]: no value is allowed here"]
    assert validate({"x": 1}, {"propertyNames": {"pattern": "^[a-z]+$"}, "additionalProperties": True})[0] == []


# --- finding 21: JSON's meanings, not Python's ------------------------------------------------


@pytest.mark.parametrize(
    "value, schema",
    [
        (True, {"const": 1}), (1, {"const": True}), (False, {"const": 0}), (0, {"const": False}),
        (False, {"enum": [0, 1]}), (1, {"enum": [True, "x"]}),
        ({"a": True}, {"const": {"a": 1}}), ([0], {"enum": [[False]]}),
    ],
)
def test_true_is_not_one_and_false_is_not_zero(value, schema):
    problems, _ = validate(value, schema)
    assert len(problems) == 1 and problems[0].startswith("$: ")


def test_json_equality():
    assert validate(1.0, {"const": 1})[0] == [] and validate(1, {"enum": [1.0]})[0] == []
    assert validate([1, True, 0, False, "1"], {"uniqueItems": True})[0] == []
    assert validate([1, 1.0], {"uniqueItems": True})[0] == ["$: items are not unique"]
    assert validate([{"a": [1]}, {"a": [True]}], {"uniqueItems": True})[0] == []
    assert same({"a": [1, 2.0]}, {"a": [1.0, 2]}) and not same("1", 1) and not same(None, False)


@pytest.mark.parametrize(
    "pattern, text, expected",
    [
        ("^[A-Z]{3}$", "ABC", True),
        ("^[A-Z]{3}$", "ABC\n", False),            # Python's own "$" would accept this
        ("^\\d{2}$", "33", True),
        ("^\\d{2}$", "\u0663\u0663", False),      # Arabic-Indic digits: Python's own \\d would accept them
        ("^\\w+$", "caf\u00e9", False),
        ("^a[$]b$", "a$b", True),                   # "$" inside a class is a character
        ("^a\\$$", "a$", True),                    # an escaped "$" is a character
        ("^a\\$$", "a$\n", False),
        ("X$", "abcX", True),
        ("X$", "abcX\n", False),
    ],
)
def test_patterns_follow_the_schema_dialect(pattern, text, expected):
    assert (compile_pattern(pattern).search(text) is not None) is expected
    assert (validate(text, {"pattern": pattern})[0] == []) is expected


def test_a_key_with_a_trailing_line_break_does_not_slip_past_a_pattern():
    schema = {"patternProperties": {"^EX-[A-Z]{3}-\\d{2}$": {}}, "additionalProperties": False}
    assert validate({"EX-ABC-01": 1}, schema)[0] == []
    assert validate({"EX-ABC-01\n": 1}, schema)[0] == ["$: unexpected property 'EX-ABC-01\n'"]
    names = {"propertyNames": {"pattern": "^[A-Z]{2}-\\d{2}$"}}
    assert validate({"AC-02": 1}, names)[0] == []
    assert len(validate({"AC-02\n": 1}, names)[0]) == 1 and len(validate({"AC-\u0660\u0662": 1}, names)[0]) == 1


def test_nan_and_infinity_are_never_valid():
    assert validate({"a": float("nan"), "b": [1, float("inf")]}, {})[0] == [
        "a: nan is not a JSON value", "b[1]: inf is not a JSON value"]
    problems, _ = validate(float("nan"), {"type": "number", "minimum": 0, "maximum": 10})
    assert problems == ["$: nan is not a JSON value", "$: expected number, found float"]
    assert validate(float("-inf"), {"type": "integer"})[0][1] == "$: expected integer, found float"


@pytest.mark.parametrize(
    "value, schema, message",
    [
        (1, {"$ref": "#"}, "$: cannot resolve #: the reference leads back to itself"),
        (1, {"$ref": "#/$defs/a", "$defs": {"a": {"$ref": "#/$defs/b"}, "b": {"$ref": "#/$defs/a"}}},
         "$: cannot resolve #/$defs/a: the reference leads back to itself"),
        ("x", {"pattern": "(?<name"}, "$: the schema's pattern '(?<name' cannot be checked"),
        ({"k": 1}, {"patternProperties": {"[": {}}}, "k: the schema's pattern '[' cannot be checked"),
        ({}, {"required": 5}, "$: the schema could not be applied here (TypeError"),
        (3, {"minimum": "two"}, "$: the schema could not be applied here (TypeError"),
        ({"a": 1}, {"properties": ["a"]}, "$: the schema could not be applied here"),
        (1, 5, "$: the schema here is not an object or a boolean (int)"),
        ([1], {"items": 7}, "[0]: the schema here is not an object or a boolean (int)"),
    ],
)
def test_a_schema_that_cannot_be_applied_is_a_problem_not_a_crash(value, schema, message):
    problems, _ = validate(value, schema)
    assert len(problems) == 1 and problems[0].startswith(message), problems


def test_a_schema_that_refers_to_itself_for_nested_data_is_fine():
    schema = {"$ref": "#/$defs/node",
              "$defs": {"node": {"type": "object", "required": ["name"],
                                 "properties": {"child": {"$ref": "#/$defs/node"}}}}}
    assert validate({"name": "a", "child": {"name": "b", "child": {"name": "c"}}}, schema)[0] == []
    assert validate({"name": "a", "child": {"name": "b", "child": {}}}, schema)[0] == [
        "child.child: missing required property 'name'"]


def test_items_given_as_a_list_checks_each_position():
    schema = {"items": [{"type": "integer"}, {"type": "integer"}], "additionalItems": {"type": "string"}}
    assert validate([1, 2, "x"], schema) == ([], [])
    assert validate([1, "a"], schema)[0] == ["[1]: expected integer, found str"]
    assert validate([1, 2, 3], schema)[0] == ["[2]: expected string, found int"]


def test_references_that_are_valid_resolve_and_those_that_are_not_do_not():
    spaced = {"$ref": "#/$defs/a%20b", "$defs": {"a b": {"type": "string"}}}
    assert validate("x", spaced)[0] == [] and validate(1, spaced)[0] == ["$: expected string, found int"]
    own = {"$id": "https://example.gov/s.json", "$ref": "https://example.gov/s.json#/$defs/a",
           "$defs": {"a": {"type": "string"}}}
    assert validate("x", own)[0] == [] and validate(1, own)[0] == ["$: expected string, found int"]
    assert validate(5, {"$ref": "#/$defs//a", "$defs": {"a": {"type": "string"}}})[0][0].startswith(
        "$: cannot resolve #/$defs//a")
    assert "by anchor" in validate(5, {"$ref": "#name", "$defs": {"a": {"$anchor": "name"}}})[0][0]
    assert "only local references" in validate(5, {"$id": "https://example.gov/s.json",
                                                   "$ref": "https://example.gov/other.json#/a"})[0][0]


def test_a_condition_that_rests_on_an_unenforced_keyword_is_not_decided():
    # `format` is not enforced, so whether the `if` holds is unknown: neither branch is applied
    # and the report says so, instead of failing (or passing) on the wrong branch.
    schema = {"if": {"format": "date"}, "then": {"maxLength": 3}, "else": {"minLength": 99}}
    assert validate("not-a-date", schema) == (
        [], ["format", "if/then/else (the condition uses a keyword that is not enforced)"])
    assert validate("not-a-date", {"not": {"format": "date"}}) == (
        [], ["format", "not (its schema uses a keyword that is not enforced)"])
    assert validate(5, {"not": {"format": "date", "type": "string"}}) == ([], ["format"])     # decided by `type`
    assert validate("x", {"oneOf": [{"type": "string"}, {"format": "date"}]}) == (
        [], ["format", "oneOf (an alternative uses a keyword that is not enforced)"])
    assert validate("x", {"oneOf": [{"type": "string"}, {"minLength": 1}]})[0] == [
        "$: matches 2 of the oneOf alternatives, expected exactly 1"]
    # a condition made only of enforced keywords is decided as before
    assert validate("abcd", {"if": {"type": "string"}, "then": {"maxLength": 3}})[0] == ["$: longer than 3 characters"]


def test_the_one_line_result_never_says_more_than_was_checked():
    assert describe([], []) == "no problems found"
    assert describe([], ["format"]) == ("passed the enforced keywords only; "
                                        "schema keywords not enforced by this checker: format")
    assert describe(["$: x", "$: y"], ["contains", "format"]) == (
        "2 problem(s); schema keywords not enforced by this checker: contains, format")
    assert describe(["$: x"], []) == "1 problem(s)"


def test_data_nested_too_deeply_is_a_problem_not_a_crash():
    value = []
    for _ in range(100000):
        value = [value]
    problems, _ = validate(value, {"items": {"$ref": "#"}})
    assert problems and all("nested too deeply" in problem for problem in problems)
