"""Decision record schema: every structural problem is reported at once, in plain words."""

import pytest
from pydantic import ValidationError

from schemas import DecisionRecord
from schemas.decision_record import RecordProblems
from tree_cases import C, D, T, record_dict, unc


def problems_of(data: dict) -> list[str]:
    with pytest.raises(ValidationError) as caught:
        DecisionRecord.model_validate(data)
    cause = caught.value.errors()[0]["ctx"]["error"]
    assert isinstance(cause, RecordProblems)
    return cause.problems


def test_all_structural_problems_are_collected_in_one_error():
    data = record_dict(
        "example-many-problems", ["A", "B"], [unc("U1", 0.6), unc("U1", 0.6)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"], [0.6, 0.5]), T("Ay"), T("An"),
         C("B", "U7", ["By", "Bn"]), T("By"), T("Bn")],
    )
    found = problems_of(data)
    assert len(found) == 3
    assert any("U1" in problem and "uncertainty" in problem for problem in found)   # duplicate id
    assert "chance node A: probabilities sum to 1.1, not 1" in found               # 0.6 + 0.5
    assert "chance node B: uncertainty U7 is not defined" in found


def test_probability_sets_within_tolerance_count_as_the_same():
    # 0.2 + 0.3 + 0.5 at both nodes; node B differs by 5e-7, inside the 1e-6 tolerance.
    data = record_dict(
        "example-same-sets", ["A", "B"], [unc("U1", 0.2)],
        [D("D1", ["A", "B"]),
         C("A", "U1", ["A1", "A2", "A3"], [0.2, 0.3, 0.5]), T("A1"), T("A2"), T("A3"),
         C("B", "U1", ["B1", "B2", "B3"], [0.2, 0.3000005, 0.4999995]), T("B1"), T("B2"),
         T("B3")],
    )
    assert DecisionRecord.model_validate(data).decision_id == "example-same-sets"


def test_repeat_on_a_path_is_found_through_a_nested_decision():
    data = record_dict(
        "example-deep-repeat", ["A", "B"], [unc("U1", 0.5)],
        [D("D1", ["A", "B"]), C("A", "U1", ["Ay", "An"]), D("Ay", ["go", "stop"]),
         C("go", "U1", ["Gy", "Gn"]), T("Gy"), T("Gn"), T("stop"), T("An"), T("B")],
    )
    assert problems_of(data) == [
        "uncertainty U1: chance node go is below chance node A, which already resolves it; "
        "an uncertainty can appear only once on a path"
    ]
