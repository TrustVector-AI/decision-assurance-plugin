"""Inputs that used to be replaced or accepted without a word.

Each test names what was wrong before the fix. Before the fix:
* a YAML file that named a key twice loaded with the second value and no error;
* `.inf` and `.nan` passed validation and turned totals into inf or nan.
"""

import copy
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from schemas import CostModel
from schemas.loader import load_cost_model, load_decision_record, load_yaml
from test_cost_engine import base_model

ROOT = Path(__file__).resolve().parent.parent


# --- duplicate YAML keys ---------------------------------------------------------


def test_duplicate_top_level_key_was_silently_replaced_and_is_now_an_error(tmp_path):
    # Line 1 `a`, line 2 `b`, line 3 `a` again. PyYAML alone returns {"a": 3, "b": 2}.
    path = tmp_path / "dup.yaml"
    path.write_text("a: 1\nb: 2\na: 3\n", encoding="utf-8")
    with pytest.raises(ValueError) as error:
        load_yaml(path)
    message = str(error.value)
    assert "duplicate key 'a'" in message
    assert "line 3" in message            # where the repeat is
    assert "line 1" in message            # where it was first used
    assert str(path) in message


def test_duplicate_nested_key_dropped_the_first_low_and_is_now_an_error(tmp_path):
    # The repeat is the second `low`, on line 4 of the file; the first is on line 3.
    path = tmp_path / "dup_nested.yaml"
    path.write_text(
        "lines:\n"                # 1
        "  - id: L1\n"            # 2
        "    low: 60\n"           # 3
        "    low: 10\n"           # 4
        "    likely: 100\n",      # 5
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"duplicate key 'low' at line 4 \(first used at line 3\)"):
        load_yaml(path)


def test_duplicate_lines_block_in_a_cost_model_no_longer_drops_the_first_block(tmp_path):
    """Two `lines:` blocks: before the fix the model loaded with only the second block,
    so the cost of the first block (L1, PERT 110 x 2 = 220) vanished from the total."""
    import yaml

    data = base_model()
    first = {"lines": data.pop("lines")}
    second = {"lines": [copy.deepcopy(first["lines"][2])]}       # L3 only
    text = yaml.safe_dump(data) + yaml.safe_dump(first) + yaml.safe_dump(second)
    path = tmp_path / "two_blocks.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate key 'lines'"):
        load_cost_model(path)


def test_same_key_in_different_mappings_is_not_a_duplicate(tmp_path):
    path = tmp_path / "ok.yaml"
    path.write_text("a:\n  id: 1\nb:\n  id: 1\nc: [{id: 1}, {id: 1}]\n", encoding="utf-8")
    assert load_yaml(path) == {"a": {"id": 1}, "b": {"id": 1}, "c": [{"id": 1}, {"id": 1}]}


def test_shipped_examples_have_no_duplicate_keys_and_still_load():
    for name in ("quickstart/costs/A.yaml", "quickstart/costs/B.yaml", "kestrel/costs/program.yaml",
                 "kestrel/costs/defer.yaml"):
        assert load_cost_model(ROOT / "examples" / name).model_id
    for name in ("quickstart/decision.yaml", "kestrel/decision.yaml"):
        assert load_decision_record(ROOT / "examples" / name).decision_id


# --- inf and nan -------------------------------------------------------------------


def set_line(data: dict, line_id: str, **changes) -> dict:
    for line in data["lines"]:
        if line["id"] == line_id:
            line.update(changes)
    return data


@pytest.mark.parametrize(
    "change, where",
    [
        (lambda d: set_line(d, "L1", high=math.inf), "lines[L1].high"),
        (lambda d: set_line(d, "L1", quantity=math.inf), "lines[L1].quantity"),
        (lambda d: d["revenue"][0].update(acv=math.inf), "revenue[R1].acv"),
        (lambda d: d["assumptions"][1].update(range=[6, math.inf]), "assumptions[AUTH].range[1]"),
        (lambda d: d["assumptions"][2].update(value=math.nan), "assumptions[X].value"),
    ],
)
def test_inf_and_nan_were_accepted_as_numbers_and_are_now_rejected(change, where):
    data = base_model()
    change(data)
    with pytest.raises(ValidationError) as error:
        CostModel.model_validate(data)
    message = str(error.value)
    assert "inf and nan are not numbers" in message
    assert where in message               # the error names the field


def test_yaml_dot_inf_in_a_cost_model_file_is_rejected(tmp_path):
    import yaml

    data = set_line(base_model(), "L1", high=math.inf)
    path = tmp_path / "inf.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert ".inf" in path.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match=r"lines\[L1\]\.high"):
        load_cost_model(path)


def test_finite_model_still_validates():
    assert CostModel.model_validate(base_model()).model_id == "M1"
