r"""A small JSON Schema validator. Standard library only, no network.

The FedRAMP rules release ships with its own JSON Schema, and the watch scripts check
each downloaded release against it. The project's stack has no JSON Schema library,
so this module checks the keywords listed in SUPPORTED and reports, by name, any
keyword in the schema that it does NOT check. A release is never called "valid"
without that list alongside it: when the list is not empty the most that can be said
is "passed the enforced keywords only" (see `describe`).

    problems, unchecked = validate(instance, schema)

`problems` is a list of "path: message" strings (empty when nothing failed).
`unchecked` is the sorted list of schema keywords that were present but not enforced.

What "equal" and "matches" mean here, because Python's own meanings differ from JSON
Schema's:
- `enum`, `const` and `uniqueItems` compare as JSON does: true is not 1, false is not
  0, and 1 equals 1.0.
- `pattern` follows the schema's regular-expression dialect where it differs from
  Python's: `$` matches only at the very end (never before a final line break), and
  `\d`, `\w`, `\s`, `\b` are ASCII.
- NaN and Infinity are not JSON and are always a problem.
- A schema this module cannot apply (a `$ref` that loops, a pattern that does not
  compile, a keyword with a value of the wrong kind) is reported as a problem, never
  raised as an exception and never passed over.
"""

from __future__ import annotations

import math
import re
import urllib.parse

SUPPORTED = {
    "type", "enum", "const", "properties", "required", "additionalProperties",
    "patternProperties", "propertyNames", "items", "prefixItems", "minItems", "maxItems",
    "uniqueItems", "minLength", "maxLength", "pattern", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "minProperties", "maxProperties",
    "allOf", "anyOf", "oneOf", "not", "if", "then", "else", "$ref", "$defs", "definitions",
}
ANNOTATIONS = {
    "$schema", "$id", "$comment", "title", "description", "default", "examples",
    "deprecated", "readOnly", "writeOnly", "$anchor",
}
MAX_PROBLEMS = 200

_TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool, "null": type(None),
}


def _is_type(value, name: str) -> bool:
    if isinstance(value, float) and not math.isfinite(value):
        return False                      # NaN and Infinity are not JSON numbers
    if name == "integer":
        return (isinstance(value, int) and not isinstance(value, bool)) or (
            isinstance(value, float) and value.is_integer()
        )
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name]) if name in _TYPES else False


def same(one, two) -> bool:
    """Equality as JSON defines it. Python says True == 1 and False == 0; JSON does not."""
    if isinstance(one, bool) or isinstance(two, bool):
        return isinstance(one, bool) and isinstance(two, bool) and one is two
    if isinstance(one, (int, float)) and isinstance(two, (int, float)):
        return one == two
    if isinstance(one, list) and isinstance(two, list):
        return len(one) == len(two) and all(same(a, b) for a, b in zip(one, two))
    if isinstance(one, dict) and isinstance(two, dict):
        return one.keys() == two.keys() and all(same(value, two[key]) for key, value in one.items())
    return type(one) is type(two) and one == two


_COMPILED: dict = {}


def compile_pattern(pattern: str):
    """A schema `pattern` as a Python regular expression with the schema dialect's
    meaning: an unescaped `$` outside a character class becomes "end of the text"
    (Python's `$` also matches before a final line break), and the classes are ASCII."""
    if pattern not in _COMPILED:
        out, in_class, index = [], False, 0
        while index < len(pattern):
            char = pattern[index]
            if char == "\\" and index + 1 < len(pattern):
                out.append(pattern[index:index + 2])
                index += 2
                continue
            if in_class:
                in_class = char != "]"
            elif char == "[":
                in_class = True
            elif char == "$":
                char = "\\Z"
            out.append(char)
            index += 1
        _COMPILED[pattern] = re.compile("".join(out), re.ASCII)
    return _COMPILED[pattern]


def _resolve(ref: str, root: dict):
    """The subschema a local `$ref` points at. Raises KeyError, IndexError or ValueError
    when it points nowhere or outside this schema."""
    base, _, pointer = ref.partition("#")
    own = root.get("$id", "").partition("#")[0] if isinstance(root, dict) else ""
    if base and base != own:
        raise ValueError(f"only local references are supported, not '{ref}'")
    pointer = urllib.parse.unquote(pointer)
    if pointer and not pointer.startswith("/"):
        raise ValueError(f"references by anchor are not supported ('{ref}')")
    node = root
    for part in pointer.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def _not_json(value, path: str, out: list) -> None:
    """Every NaN or Infinity in the instance, wherever the schema looks or does not."""
    if isinstance(value, float) and not math.isfinite(value):
        out.append(f"{path or '$'}: {value!r} is not a JSON value")
    elif isinstance(value, dict):
        for name, item in value.items():
            _not_json(item, f"{path}.{name}" if path else str(name), out)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _not_json(item, f"{path}[{index}]", out)


def validate(instance, schema: dict) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    unchecked: set[str] = set()
    seen_unenforced = [0]          # how many times an unenforced keyword has been met
    active: set = set()            # ($ref, id of the value) pairs being checked right now

    def fail(path: str, message: str) -> None:
        if len(problems) < MAX_PROBLEMS:
            problems.append(f"{path or '$'}: {message}")

    def ok(value, sub, path: str) -> bool:
        before = len(problems)
        check(value, sub, path)
        passed = len(problems) == before
        del problems[before:]
        return passed

    def sure(value, sub, path: str) -> tuple:
        """(passed, certain): `certain` is False when the subschema uses a keyword this
        checker does not enforce, so "passed" may not be what a full validator says."""
        before = seen_unenforced[0]
        passed = ok(value, sub, path)
        return passed, seen_unenforced[0] == before

    def matches(pattern, text: str, path: str) -> bool:
        try:
            return compile_pattern(pattern).search(text) is not None
        except (re.error, TypeError, RecursionError, OverflowError) as error:
            fail(path, f"the schema's pattern {pattern!r} cannot be checked ({error})")
            return True                    # reported once as a problem; do not also report a mismatch

    def check(value, sub, path: str) -> None:
        try:
            apply(value, sub, path)
        except RecursionError:
            fail(path, "the schema could not be applied here: it is nested too deeply or refers to itself")
        except (TypeError, AttributeError, ValueError, KeyError, IndexError) as error:
            fail(path, f"the schema could not be applied here ({error.__class__.__name__}: {error})")

    def apply(value, sub, path: str) -> None:
        if sub is True or sub == {}:
            return
        if sub is False:
            fail(path, "no value is allowed here")
            return
        if not isinstance(sub, dict):
            fail(path, f"the schema here is not an object or a boolean ({type(sub).__name__})")
            return
        for keyword in sub:
            if keyword not in SUPPORTED and keyword not in ANNOTATIONS:
                unchecked.add(keyword)
                seen_unenforced[0] += 1
        if "$ref" in sub:
            key = (sub["$ref"], id(value))
            if key in active:
                fail(path, f"cannot resolve {sub['$ref']}: the reference leads back to itself")
            else:
                active.add(key)
                try:
                    target = _resolve(sub["$ref"], schema)
                except (KeyError, IndexError, ValueError, TypeError, AttributeError) as error:
                    fail(path, f"cannot resolve {sub['$ref']}: {error}")
                else:
                    check(value, target, path)
                finally:
                    active.discard(key)
        if "type" in sub:
            names = sub["type"] if isinstance(sub["type"], list) else [sub["type"]]
            if not any(_is_type(value, name) for name in names):
                fail(path, f"expected {' or '.join(names)}, found {type(value).__name__}")
                return
        if "enum" in sub and not any(same(value, allowed) for allowed in sub["enum"]):
            fail(path, f"{value!r} is not one of the allowed values")
        if "const" in sub and not same(value, sub["const"]):
            fail(path, f"expected {sub['const']!r}")
        if isinstance(value, str):
            if "minLength" in sub and len(value) < sub["minLength"]:
                fail(path, f"shorter than {sub['minLength']} characters")
            if "maxLength" in sub and len(value) > sub["maxLength"]:
                fail(path, f"longer than {sub['maxLength']} characters")
            if "pattern" in sub and not matches(sub["pattern"], value, path):
                fail(path, f"does not match pattern {sub['pattern']!r}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in sub and value < sub["minimum"]:
                fail(path, f"below the minimum {sub['minimum']}")
            if "maximum" in sub and value > sub["maximum"]:
                fail(path, f"above the maximum {sub['maximum']}")
            if "exclusiveMinimum" in sub and value <= sub["exclusiveMinimum"]:
                fail(path, f"not above {sub['exclusiveMinimum']}")
            if "exclusiveMaximum" in sub and value >= sub["exclusiveMaximum"]:
                fail(path, f"not below {sub['exclusiveMaximum']}")
        if isinstance(value, dict):
            properties = sub.get("properties", {})
            patterns = sub.get("patternProperties", {})
            for name in sub.get("required", []):
                if name not in value:
                    fail(path, f"missing required property '{name}'")
            if "minProperties" in sub and len(value) < sub["minProperties"]:
                fail(path, f"fewer than {sub['minProperties']} properties")
            if "maxProperties" in sub and len(value) > sub["maxProperties"]:
                fail(path, f"more than {sub['maxProperties']} properties")
            for name, item in value.items():
                child = f"{path}.{name}" if path else name
                matched = False
                if name in properties:
                    matched = True
                    check(item, properties[name], child)
                for pattern, pattern_schema in patterns.items():
                    if matches(pattern, name, child):
                        matched = True
                        check(item, pattern_schema, child)
                if "propertyNames" in sub:
                    check(name, sub["propertyNames"], f"{child} (name)")
                if not matched and "additionalProperties" in sub:
                    extra = sub["additionalProperties"]
                    if extra is False:
                        fail(path, f"unexpected property '{name}'")
                    else:
                        check(item, extra, child)
        if isinstance(value, list):
            prefix = sub.get("prefixItems", [])
            rest = sub.get("items")
            if isinstance(rest, list):      # the older form: `items` as a list of schemas, one per position
                prefix, rest = rest, sub.get("additionalItems")
                if "additionalItems" in sub:
                    unchecked.discard("additionalItems")
            for index, item in enumerate(value):
                child = f"{path}[{index}]"
                if index < len(prefix):
                    check(item, prefix[index], child)
                elif rest is not None:
                    check(item, rest, child)
            if "minItems" in sub and len(value) < sub["minItems"]:
                fail(path, f"fewer than {sub['minItems']} items")
            if "maxItems" in sub and len(value) > sub["maxItems"]:
                fail(path, f"more than {sub['maxItems']} items")
            if sub.get("uniqueItems"):
                seen = []
                for item in value:
                    if any(same(item, earlier) for earlier in seen):
                        fail(path, "items are not unique")
                        break
                    seen.append(item)
        for part in sub.get("allOf", []):
            check(value, part, path)
        if "anyOf" in sub and not any(ok(value, part, path) for part in sub["anyOf"]):
            fail(path, "matches none of the anyOf alternatives")
        if "oneOf" in sub:
            results = [sure(value, part, path) for part in sub["oneOf"]]
            count = sum(passed for passed, _ in results)
            if count > 1 and not all(certain for passed, certain in results if passed):
                # More than one alternative passed, but one of them only on the keywords
                # enforced here; a full validator might count fewer. Not decidable.
                unchecked.add("oneOf (an alternative uses a keyword that is not enforced)")
            elif count != 1:
                fail(path, f"matches {count} of the oneOf alternatives, expected exactly 1")
        if "not" in sub:
            passed, certain = sure(value, sub["not"], path)
            if passed and certain:
                fail(path, "matches a schema it must not match")
            elif passed:
                unchecked.add("not (its schema uses a keyword that is not enforced)")
        if "if" in sub:
            passed, certain = sure(value, sub["if"], path)
            if not certain and ("then" in sub or "else" in sub):
                # Which branch applies depends on a keyword that is not enforced here.
                # Applying the wrong one would report a problem that is not there, or miss one.
                unchecked.add("if/then/else (the condition uses a keyword that is not enforced)")
            else:
                branch = "then" if passed else "else"
                if branch in sub:
                    check(value, sub[branch], path)

    try:
        _not_json(instance, "", problems)
    except RecursionError:
        problems.append("$: the data is nested too deeply to check")
    del problems[MAX_PROBLEMS:]
    check(instance, schema, "")
    return problems, sorted(unchecked)


def describe(problems: list, unchecked: list) -> str:
    """One line for a report. With keywords left unenforced it never says more than
    "passed the enforced keywords only"."""
    if problems:
        result = f"{len(problems)} problem(s)"
    elif unchecked:
        result = "passed the enforced keywords only"
    else:
        result = "no problems found"
    if unchecked:
        result += "; schema keywords not enforced by this checker: " + ", ".join(unchecked)
    return result
