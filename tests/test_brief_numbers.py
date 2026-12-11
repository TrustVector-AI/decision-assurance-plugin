"""The number check on the CFO brief and the cost report (strict mode): per-period
series do not vouch for a figure, a labelled figure must match its field, a negative
figure must carry its sign, and small counts of people and time are checked."""
import json

from scripts import selfcheck


def engine(tmp_path, data):
    path = tmp_path / "engine.json"
    path.write_text(json.dumps(data))
    return path


def check(tmp_path, report_text, data, strict=True):
    source = engine(tmp_path, data)
    report = tmp_path / "brief.md"
    report.write_text(report_text)
    return [(p["code"], p["where"])
            for p in selfcheck.check_numbers(report, [source], strict=strict)]


ENGINE = {
    "totals": {"cost_p50": 2912500.0, "cost_p80": 3002461.99},
    "npv": {"p50": -2185422.4, "p80": -2265123.38},
    "payback_month": {"p50": 20, "p80": 22},
    "staffing": {"peak_fte": 8.7, "steady_state_fte": 4.7},
    "by_year": [{"year": 1, "cost_p50": 1337666.67, "net_p50": -1337666.67}],
    "monthly": {"cost_p50": [float(123456 + i) for i in range(36)]},
    "delay_sensitivity": [{"slip_months": 3, "npv_loss_p50": 42199.23}],
}


# ---------------------------------------------------------------- 1. series


def test_a_monthly_series_does_not_vouch_for_a_figure(tmp_path):
    text = "Month 5 costs 123,460.\n"
    assert check(tmp_path, text, ENGINE) == [("number-not-from-source", "123,460")]
    # The loose check (digest, decision) still reads every value.
    assert check(tmp_path, text, ENGINE, strict=False) == []


def test_any_list_of_twelve_numbers_is_a_series_and_eleven_is_not(tmp_path):
    twelve = {"rows": [float(500_000 + i) for i in range(12)]}
    eleven = {"rows": [float(500_000 + i) for i in range(11)]}
    assert check(tmp_path, "It costs 500,003.\n", twelve) == [
        ("number-not-from-source", "500,003")]
    assert check(tmp_path, "It costs 500,003.\n", eleven) == []


def test_totals_and_summary_fields_still_vouch(tmp_path):
    text = "Cost is 2,912,500 at P50 and 3,002,462 at P80; year 1 costs 1,337,667 at P50.\n"
    assert check(tmp_path, text, ENGINE) == []


def test_allowed_entries_keep_the_key_path(tmp_path):
    source = engine(tmp_path, ENGINE)
    entries = dict((path, value) for value, path in
                   selfcheck.allowed_entries([source], per_period=False))
    assert entries["npv.p80"] == -2265123.38
    assert entries["totals.cost_p80"] == 3002461.99
    assert not any(path.startswith("monthly") for path in entries)


# ---------------------------------------------------------------- 2. labels


def test_a_p50_figure_labelled_p80_is_caught(tmp_path):
    assert check(tmp_path, "The P80 cost is 2,912,500.\n", ENGINE) == [
        ("number-label-mismatch", "2,912,500")]
    assert check(tmp_path, "The P80 cost is 3,002,462.\n", ENGINE) == []


def test_a_cost_labelled_npv_is_caught(tmp_path):
    assert check(tmp_path, "The NPV at P50 is 2,912,500.\n", ENGINE) == [
        ("number-label-mismatch", "2,912,500")]


def test_rounded_figures_under_a_label_must_round_that_field(tmp_path):
    # $2.9M is near the P50 cost only; under a P80 label it is not the P80 cost.
    assert check(tmp_path, "Total cost at P80 is $2.9M.\n", ENGINE) == [
        ("number-label-mismatch", "$2.9M")]
    assert check(tmp_path, "Total cost at P80 is $3.0M.\n", ENGINE) == []


def test_a_label_written_after_the_figure_counts(tmp_path):
    ok = "NPV is -2,185,422 at P50 cost and -2,265,123 at P80 cost.\n"
    swapped = "NPV is -2,265,123 at P50 cost and -2,185,422 at P80 cost.\n"
    assert check(tmp_path, ok, ENGINE) == []
    assert check(tmp_path, swapped, ENGINE) == [
        ("number-label-mismatch", "-2,265,123"), ("number-label-mismatch", "-2,185,422")]


def test_a_label_before_the_next_figure_is_that_figures(tmp_path):
    # "and at P80" labels the 3,002,462, not the 2,912,500 before it.
    assert check(tmp_path, "Cost at P50 is 2,912,500 and at P80 3,002,462.\n", ENGINE) == []
    assert check(tmp_path, "It costs 2,912,500 a year at P50.\n", ENGINE) == []
    assert check(tmp_path, "It costs 3,002,462 a year at P50.\n", ENGINE) == [
        ("number-label-mismatch", "3,002,462")]


def test_a_percentage_is_not_a_whole_count(tmp_path):
    data = {"authorization_month": 14, "share_of_cost": 0.25, "margin_pct": 43.0}
    assert check(tmp_path, "Contingency is 14% of cost.\n", data) == [
        ("number-not-from-source", "14%")]
    assert check(tmp_path, "Contingency is 25% of cost; margin 43%.\n", data) == []
    # The loose check still lets 14% stand for 14.
    assert check(tmp_path, "Contingency is 14% of cost.\n", data, strict=False) == []


def test_a_label_does_not_reach_past_another_figure(tmp_path):
    # The reserve is not a P80 figure: the label belongs to the cost before it.
    data = dict(ENGINE, risk={"contingency_p50": 200000.0})
    assert check(tmp_path, "The P80 cost 3,002,462 holds a reserve of 200,000.\n", data) == []


def test_payback_and_fte_labels(tmp_path):
    assert check(tmp_path, "Payback in month 20 at P50.\n", ENGINE) == []
    assert check(tmp_path, "Payback in month 22 at P50.\n", ENGINE) == [
        ("number-label-mismatch", "22")]
    assert check(tmp_path, "Peak FTE 8.7, steady-state FTE 4.7.\n", ENGINE) == []
    data = dict(ENGINE, other={"x": 6.5})
    assert check(tmp_path, "Peak FTE 6.5.\n", data) == [("number-label-mismatch", "6.5")]


def test_unlabelled_figures_keep_the_any_value_match(tmp_path):
    assert check(tmp_path, "The program costs 3,002,462 in all.\n", ENGINE) == []


# ---------------------------------------------------------------- tables


def test_p50_and_p80_columns_in_a_table(tmp_path):
    header = "| Option | Cost P50 | Cost P80 |\n|---|---|---|\n"
    assert check(tmp_path, header + "| A | 2,912,500 | 3,002,462 |\n", ENGINE) == []
    assert check(tmp_path, header + "| A | 3,002,462 | 2,912,500 |\n", ENGINE) == [
        ("number-label-mismatch", "3,002,462"), ("number-label-mismatch", "2,912,500")]


def test_a_p50_slash_p80_column_pairs_its_figures_in_order(tmp_path):
    header = "| Option | Full cost P50 / P80 | NPV P50 / P80 |\n|---|---|---|\n"
    ok = header + "| A | 2,912,500 / 3,002,462 | -2,185,422 / -2,265,123 |\n"
    swapped = header + "| A | 3,002,462 / 2,912,500 | -2,185,422 / -2,265,123 |\n"
    assert check(tmp_path, ok, ENGINE) == []
    assert check(tmp_path, swapped, ENGINE) == [
        ("number-label-mismatch", "3,002,462"), ("number-label-mismatch", "2,912,500")]


def test_the_row_label_counts_when_the_header_says_nothing(tmp_path):
    table = ("| Item | Option A |\n|---|---|\n"
             "| Total cost, P50 / P80 | 2,912,500 / 3,002,462 |\n"
             "| NPV at P80 | -2,185,422 |\n")
    assert check(tmp_path, table, ENGINE) == [("number-label-mismatch", "-2,185,422")]


def test_a_remark_in_brackets_is_not_a_label(tmp_path):
    table = ("| Item | Option A |\n|---|---|\n"
             "| Cost at P50 (their P80 is only a share) | 2,912,500 / 1,337,667 |\n")
    assert check(tmp_path, table, ENGINE) == []


# ---------------------------------------------------------------- 3. sign


def test_an_unsigned_npv_whose_value_is_negative_is_caught(tmp_path):
    assert check(tmp_path, "The NPV at P50 is 2,185,422.\n", ENGINE) == [
        ("npv-sign-missing", "2,185,422")]


def test_an_unsigned_loss_outside_an_npv_is_caught(tmp_path):
    assert check(tmp_path, "Year 1 net comes to 1,337,667.\n", {"net_p50": -1337666.67}) == [
        ("number-sign-missing", "1,337,667")]


def test_a_loss_word_or_a_sign_clears_it(tmp_path):
    data = {"net_p50": -1337666.67}
    assert check(tmp_path, "Year 1 loses 1,337,667.\n", data) == []
    assert check(tmp_path, "Year 1 net comes to -1,337,667.\n", data) == []
    table = "| Year | Net loss P50 |\n|---|---|\n| 1 | 1,337,667 |\n"
    assert check(tmp_path, table, data) == []


def test_a_figure_that_is_also_a_positive_value_is_not_a_sign_problem(tmp_path):
    # by_year cost_p50 is positive: the unsigned figure reads as that cost.
    assert check(tmp_path, "Year 1 comes to 1,337,667.\n", ENGINE) == []


# ---------------------------------------------------------------- 4. small counts


def test_small_counts_of_people_and_time_are_checked(tmp_path):
    assert check(tmp_path, "The program needs 10 FTE.\n", ENGINE) == [
        ("number-not-from-source", "10")]
    assert check(tmp_path, "A slip of 6 months.\n", ENGINE) == [
        ("number-not-from-source", "6")]
    assert check(tmp_path, "A 3-month slip loses 42,199 of NPV.\n", ENGINE) == []


def test_list_positions_and_plain_counts_are_not_checked(tmp_path):
    assert check(tmp_path, "This is step 3 of 5. There are 7 red flags and 2 options.\n",
                 ENGINE) == []


def test_a_count_is_not_an_npv(tmp_path):
    # "NPV lost: 3 months 42,199": the 3 is a duration, not an NPV.
    assert check(tmp_path, "Delay, NPV lost: 3 months 42,199 at P50.\n", ENGINE) == []


def test_worth_checking_needs_the_text_for_small_counts():
    number = selfcheck.numbers_in("10 FTE")[0]
    assert selfcheck.worth_checking(number) is False
    assert selfcheck.worth_checking(number, "10 FTE") is True


# ---------------------------------------------------------------- the reports


def test_check_brief_and_check_cost_use_the_strict_check(tmp_path):
    source = engine(tmp_path, ENGINE)
    brief = tmp_path / "brief.md"
    brief.write_text("The P80 cost is 2,912,500 and P80 cost 3,002,462.\n")
    codes = [p["code"] for p in selfcheck.check_brief(brief, [source])]
    assert "number-label-mismatch" in codes
    report = tmp_path / "cost-roi.md"
    report.write_text("Sources checked on 2026-12-11.\n\n## Executive summary\n\n"
                      "The P80 cost is 2,912,500 and P80 cost 3,002,462.\n")
    codes = [p["code"] for p in selfcheck.check_cost(report, [source])]
    assert "number-label-mismatch" in codes


def test_a_figure_in_a_report_beside_the_brief_carries_its_label(tmp_path):
    # The brief is also checked against cost-roi.md; a value there under a P50 column
    # does not vouch for the same figure called P80 in the brief.
    beside = tmp_path / "cost-roi.md"
    beside.write_text("| Option | Cost P50 |\n|---|---|\n| A | 7,654,321 |\n")
    brief = tmp_path / "brief.md"
    brief.write_text("The P80 cost is 7,654,321.\n")
    found = selfcheck.check_numbers(brief, [beside], strict=True)
    assert [(p["code"], p["where"]) for p in found] == [("number-label-mismatch", "7,654,321")]
    brief.write_text("The P50 cost is 7,654,321.\n")
    assert selfcheck.check_numbers(brief, [beside], strict=True) == []
