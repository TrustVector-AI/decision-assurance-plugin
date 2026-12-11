"""Terminal payoffs are NPVs from each terminal's own cost model. They can only be
compared when every model uses one horizon and one discount rate; models priced on
different dates are compared with a warning. Every figure here is an EXAMPLE."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from schemas.loader import load_yaml
from scripts import decision_tree as dt
from tree_cases import D, T, one_chance, unc, write_case

COSTS = {"A": 100, "By": 90, "Bn": 90}


def edit_model(folder: Path, terminal: str, **changes) -> None:
    path = folder / "costs" / f"{terminal}.yaml"
    model = load_yaml(path)
    rate = changes.pop("rate", None)
    if rate is not None:
        next(a for a in model["assumptions"] if a["id"] == model["discount_rate"])["value"] = rate
    model.update(changes)
    path.write_text(yaml.safe_dump(model, sort_keys=False))


def stopped(path: Path) -> list[str]:
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.run(path)
    return caught.value.problems


def test_different_horizons_stop_the_run_naming_each_model(tmp_path):
    path = one_chance(tmp_path, "example-horizon", 0.5, COSTS)
    edit_model(tmp_path, "A", horizon_years=3)
    problems = [p for p in stopped(path) if "horizon_years" in p]
    assert len(problems) == 1
    text = problems[0]
    assert "1 years: costs/By.yaml (terminal By), costs/Bn.yaml (terminal Bn)" in text
    assert "3 years: costs/A.yaml (terminal A)" in text
    assert "one common horizon" in text


def test_different_discount_rates_stop_the_run_naming_each_model(tmp_path):
    path = one_chance(tmp_path, "example-rate", 0.5, COSTS)
    edit_model(tmp_path, "By", rate=0.1)
    edit_model(tmp_path, "Bn", rate=0.1)
    problems = [p for p in stopped(path) if "discount rate" in p]
    assert len(problems) == 1
    text = problems[0]
    assert "0%: costs/A.yaml (terminal A)" in text
    assert "10%: costs/By.yaml (terminal By), costs/Bn.yaml (terminal Bn)" in text
    assert "one discount rate" in text and "owned" in text


def test_horizon_and_rate_both_differ_lists_both_problems(tmp_path):
    """The finding's case: A over 3 years at 10 percent, B over 10 years at 2 percent."""
    path = one_chance(tmp_path, "example-both", 0.5, COSTS)
    edit_model(tmp_path, "A", horizon_years=3, rate=0.1)
    edit_model(tmp_path, "By", horizon_years=10, rate=0.02)
    edit_model(tmp_path, "Bn", horizon_years=10, rate=0.02)
    problems = stopped(path)
    assert any("horizon_years" in p for p in problems)
    assert any("discount rates" in p for p in problems)


def test_different_as_of_dates_warn_and_the_run_goes_on(tmp_path):
    path = one_chance(tmp_path, "example-as-of", 0.5, COSTS)
    edit_model(tmp_path, "A", as_of="2026-12-01")
    edit_model(tmp_path, "By", as_of="2026-06-01")
    edit_model(tmp_path, "Bn", as_of="2026-06-01")
    result = dt.run(path)
    warnings = [w for w in result["warnings"] if "priced at different dates" in w]
    assert len(warnings) == 1
    assert "2026-06-01: costs/By.yaml (terminal By), costs/Bn.yaml (terminal Bn)" in warnings[0]
    assert "2026-12-01: costs/A.yaml (terminal A)" in warnings[0]
    assert "priced at different dates" in dt.render_markdown(result)
    assert "priced at different dates" in dt.render(result)


def test_a_model_without_as_of_beside_one_with_it_warns(tmp_path):
    path = one_chance(tmp_path, "example-as-of-missing", 0.5, COSTS)
    edit_model(tmp_path, "A", as_of="2026-12-01")
    warning = next(w for w in dt.run(path)["warnings"] if "priced at different dates" in w)
    assert "no as_of: costs/By.yaml (terminal By), costs/Bn.yaml (terminal Bn)" in warning


def test_identical_horizon_rate_and_date_raise_nothing(tmp_path):
    path = one_chance(tmp_path, "example-same", 0.5, COSTS)
    for terminal in COSTS:
        edit_model(tmp_path, terminal, horizon_years=3, rate=0.05, as_of="2026-12-01")
    result = dt.run(path)
    assert not any("priced at different dates" in w for w in result["warnings"])


def test_one_model_shared_by_several_terminals_is_compared_once(tmp_path):
    """By and Bn read two scenarios of one model; A reads another model on the same basis."""
    path = write_case(
        tmp_path, "example-shared", ["A", "B"], [unc("U1", 0.5)],
        [D("D1", ["A", "B"]), T("A"),
         {"id": "B", "type": "chance", "uncertainty": "U1", "children": ["By", "Bn"]},
         T("By", "costs/B.yaml#base"), T("Bn", "costs/B.yaml#base")],
        {"A": 100, "B": 90},
    )
    edit_model(tmp_path, "A", as_of="2026-12-01")
    edit_model(tmp_path, "B", as_of="2026-12-01")
    result = dt.run(path)
    assert not any("priced at different dates" in w for w in result["warnings"])
    # The shared model is listed once, with both of its terminals.
    edit_model(tmp_path, "B", horizon_years=2)
    text = next(p for p in stopped(path) if "horizon_years" in p)
    assert text.count("costs/B.yaml") == 1
    assert "costs/B.yaml (terminals By, Bn)" in text
