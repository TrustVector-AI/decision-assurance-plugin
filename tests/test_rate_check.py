"""Rate comparison: arithmetic done by a script, never by hand."""

import json

import pytest

from scripts import rate_check


def test_difference_against_a_burdened_wage():
    found = rate_check.compare(185000, 132270, burden=1.35)
    assert found["comparable"] == pytest.approx(178564.5)
    assert found["difference"] == pytest.approx(185000 / 178564.5 - 1)
    assert found["difference_percent"] == 3.6
    assert found["flagged"] is False


def test_difference_without_a_burden_is_flagged_over_20_percent():
    found = rate_check.compare(185000, 132270)
    assert found["difference_percent"] == 39.9
    assert found["flagged"] is True


def test_exactly_20_percent_is_not_over_the_threshold():
    assert rate_check.compare(120.0, 100.0)["flagged"] is False
    assert rate_check.compare(120.01, 100.0)["flagged"] is True
    assert rate_check.compare(79.99, 100.0)["flagged"] is True
    assert rate_check.compare(80.0, 100.0)["flagged"] is False


def test_a_rate_below_the_fetched_figure_reads_as_below():
    entry = {"line": "L1", **rate_check.compare(90.0, 100.0)}
    assert "10.0% below" in rate_check.sentence(entry)
    assert "Do not change his number" not in rate_check.sentence(entry)


def test_zero_or_negative_rates_are_refused():
    for yours, fetched, burden in ((0, 100, None), (100, 0, None), (100, 100, 0)):
        with pytest.raises(ValueError):
            rate_check.compare(yours, fetched, burden)


def test_out_file_keeps_one_entry_per_line(tmp_path, capsys):
    out = tmp_path / "rate_checks.json"
    base = ["--yours", "185000", "--fetched", "132270", "--out", str(out)]
    assert rate_check.main(["--line", "L3", *base]) == 0
    assert rate_check.main(["--line", "L4", *base, "--burden", "1.35"]) == 0
    assert rate_check.main(["--line", "L3", *base, "--burden", "1.4"]) == 0
    saved = json.loads(out.read_text())
    assert [item["line"] for item in saved] == ["L4", "L3"]
    assert saved[1]["burden"] == 1.4
    assert "ask the user which is right" not in capsys.readouterr().out.splitlines()[-1]


def test_bad_input_exits_1(tmp_path):
    assert rate_check.main(["--line", "L1", "--yours", "0", "--fetched", "5"]) == 1


def test_an_out_file_that_is_not_a_list_is_an_error_and_is_left_alone(tmp_path, capsys):
    target = tmp_path / "rates.json"
    target.write_text('{"L1": 1}')
    code = rate_check.main(["--line", "L1", "--yours", "110", "--fetched", "100", "--out", str(target)])
    assert code == 1 and target.read_text() == '{"L1": 1}'
    assert "does not hold a list" in capsys.readouterr().err
