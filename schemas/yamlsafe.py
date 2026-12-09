"""Read YAML without letting a repeated key replace an earlier one. No network access.

PyYAML keeps the last of two identical keys and drops the first without a word. In a
cost model that changes a figure; in the registry it changes a tier; in the lessons
ledger it drops a lesson. Every YAML file this plugin reads goes through `load`, which
makes a repeated key an error that names both lines.
"""

from __future__ import annotations

import yaml

MERGE_TAG = "tag:yaml.org,2002:merge"


class DuplicateKeyError(ValueError):
    """A YAML mapping names the same key twice."""


class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that refuses a mapping with a repeated key."""

    def construct_mapping(self, node, deep=False):
        seen: dict[object, int] = {}
        for key_node, _ in node.value:
            if key_node.tag == MERGE_TAG:
                continue
            key = self.construct_object(key_node, deep=True)
            try:
                first = seen.get(key)
            except TypeError:           # an unhashable key; PyYAML reports it below
                continue
            line = key_node.start_mark.line + 1
            if first is not None:
                raise DuplicateKeyError(
                    f"duplicate key '{key}' at line {line} (first used at line {first}); "
                    "the second would silently replace the first"
                )
            seen[key] = line
        return super().construct_mapping(node, deep)


class YamlSyntaxError(ValueError, yaml.YAMLError):
    """The file is not YAML that can be parsed. A ValueError, so every caller that
    reports a bad input reports this one too instead of ending in a traceback."""


def load(source):
    """Parse YAML from text or an open file. A repeated key raises DuplicateKeyError;
    anything PyYAML cannot parse raises YamlSyntaxError."""
    try:
        return yaml.load(source, Loader=UniqueKeyLoader)  # noqa: S506 (a SafeLoader)
    except DuplicateKeyError:
        raise
    except yaml.YAMLError as error:
        raise YamlSyntaxError(" ".join(str(error).split())) from None
