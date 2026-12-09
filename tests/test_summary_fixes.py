"""The one-page summary: the fixes from the independent review.

Expected text is worked out by hand from EXAMPLE cases (tests/tree_cases.py); the
working is in each docstring.
"""

import copy
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from schemas.loader import load_yaml
from schemas.registry import load_registry
from scripts import decision_tree as dt
from scripts import summary
from tree_cases import C, D, GATE, T, one_chance, unc, write_case

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "quickstart" / "decision.yaml"
BUILD_VS_BUY = ROOT / "examples" / "kestrel"


def run_engine(record: Path, out: Path | None = None, use_factcheck: bool = False) -> Path:
    """What `scripts.decision_tree <record> --out <out>` does. `use_factcheck` passes the
    folder's factcheck.json to the engine, as --out does when the file is there."""
    out = out or record.parent / "out"
    if use_factcheck:
        result = dt.run(record, load_registry(), out / "factcheck.json")
    else:
        result = dt.run(record, load_registry())
    dt.write_reports(result, out)
    return out


def page(record: Path, out: Path | None = None) -> str:
    return summary.render(summary.collect(record, out or run_engine(record), load_registry()))


def verdict(claim_id: str, label: str, status: str, **extra) -> dict:
    base = {"claim_id": claim_id, "verdict": label, "rationale": "EXAMPLE rationale",
            "check_status": status}
    if label in ("Supported", "Outdated"):
        base.update(
            tier="T3", source_id="fedramp-notices", url="https://fedramp.gov/notices/0002",
            quote="EXAMPLE quote of fewer than twenty-five words",
            source_version="EXAMPLE version label", retrieved_at="2026-12-05T10:00:00Z",
        )
    base.update(extra)
    return base


def write_factcheck(folder: Path, verdicts: list[dict], decision_id="example-build-vs-buy",
                    checked_on="2026-12-05") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "factcheck.json").write_text(json.dumps(
        {"decision_id": decision_id, "as_of": "2026-12-05", "sources_checked_on": checked_on,
         "verdicts": verdicts}))


@pytest.fixture
def bvb(tmp_path) -> Path:
    """A private copy of the build-vs-buy example, so a test can edit it."""
    shutil.copytree(BUILD_VS_BUY, tmp_path / "case")
    return tmp_path / "case" / "decision.yaml"


# --- 1. the switch sentence -------------------------------------------------------------


def test_switch_sentence_reads_from_where_the_probability_stands(tmp_path):
    """A = -100.  B = -200 (1 - p).  They meet at p = 0.5: A below, B above.
    p is 0.80 now, so B is best and it is a FALL to 0.50 that changes the answer to A."""
    record = one_chance(tmp_path, "example-above", 0.8, {"A": 100, "By": 0, "Bn": 200})
    text = page(record)
    assert "**B: EXAMPLE option B.** Expected value -40 at P50 cost, -40 at P80 cost." in text
    assert "Changes to A if U1 falls to p = 0.50 (assumed now: 0.80)." in text
    assert "reaches" not in text


def test_nearest_switch_on_each_side_and_how_many_are_not_shown(tmp_path):
    """A = -200.  B = -230 + 90p.  C = -300 + 200p.  E = -500 + 405p.
    Switches at 30/90 = 0.33 (A to B), 70/110 = 0.64 (B to C), 200/205 = 0.98 (C to E).
    p is 0.50 now: B is best. Nearest above is 0.64 (0.14 away), nearest below 0.33
    (0.17 away); the third, at 0.98, is counted and left to decision.md."""
    record = write_case(
        tmp_path, "example-three-switches", ["A", "B", "C", "E"], [unc("U1", 0.5)],
        [D("D1", ["A", "B", "C", "E"]), T("A"), C("B", "U1", ["By", "Bn"]), T("By"), T("Bn"),
         C("C", "U1", ["Cy", "Cn"]), T("Cy"), T("Cn"), C("E", "U1", ["Ey", "En"]), T("Ey"),
         T("En")],
        {"A": 200, "By": 140, "Bn": 230, "Cy": 100, "Cn": 300, "Ey": 95, "En": 500},
    )
    lines = page(record).splitlines()
    first = lines.index(
        "Changes to C if U1 reaches p = 0.64 (assumed now: 0.50). "
        "That is at P50 cost; at P80 cost the switch is at p = 0.64."
    )
    assert lines[first + 1] == (
        "Changes to A if U1 falls to p = 0.33 (assumed now: 0.50). "
        "That is at P50 cost; at P80 cost the switch is at p = 0.33. "
        "1 more switch point in `decision.md`."
    )


def test_switch_next_to_the_assumed_probability_is_never_printed_as_the_same_number(tmp_path):
    """A = -100.  B = -154.8 (1 - p): they meet at p = 1 - 100/154.8 = 0.354; p now 0.35."""
    record = one_chance(tmp_path, "example-close", 0.35, {"A": 100, "By": 0, "Bn": 154.8})
    text = page(record)
    assert "Changes to B if U1 reaches p = 0.354 (assumed now: 0.350)." in text
    assert "p = 0.35 (assumed now: 0.35)" not in text


def test_build_vs_buy_switch_gives_the_p80_figure_beside_the_p50_one(bvb):
    text = page(bvb)
    assert (
        "Changes to C if U1 reaches p = 0.51 (assumed now: 0.35). "
        "That is at P50 cost; at P80 cost the switch is at p = 0.54."
    ) in text
    assert "worth up to 952,666 at P50 cost (859,123 at P80 cost)." in text


# --- 2. a decision.json that no longer matches its inputs -------------------------------


def test_refuses_when_a_cost_model_changed_after_the_engine_ran(bvb, capsys):
    out = run_engine(bvb)
    model = bvb.parent / "costs" / "program.yaml"
    model.write_text(model.read_text() + "\n# EXAMPLE edit\n")
    with pytest.raises(ValueError, match="cost model costs/program.yaml has changed since the engine ran"):
        summary.collect(bvb, out, load_registry())
    assert summary.main([str(bvb), str(out)]) == 1
    err = capsys.readouterr().err
    assert "Its figures are out of date. Run scripts.decision_tree" in err
    assert not (out / "summary.md").exists()


def test_refuses_when_the_record_changed_after_the_engine_ran(bvb):
    out = run_engine(bvb)
    bvb.write_text(bvb.read_text() + "\n# EXAMPLE edit\n")
    with pytest.raises(ValueError, match="the decision record decision.yaml has changed"):
        summary.collect(bvb, out, load_registry())


def test_refuses_a_decision_json_without_input_hashes(bvb):
    out = run_engine(bvb)
    stored = json.loads((out / "decision.json").read_text())
    del stored["inputs"]
    (out / "decision.json").write_text(json.dumps(stored))
    with pytest.raises(ValueError, match="carries no input hashes"):
        summary.collect(bvb, out, load_registry())


# --- 3. a fact check from another decision, or from an earlier date ---------------------


def test_refuses_a_fact_check_for_another_decision(bvb):
    out = run_engine(bvb)
    write_factcheck(out, [], decision_id="example-other")
    with pytest.raises(ValueError, match="is for decision 'example-other', not 'example-build-vs-buy'"):
        summary.collect(bvb, out, load_registry())


def test_fact_check_older_than_the_record_is_not_printed_as_this_runs_date(bvb):
    out = bvb.parent / "out"
    write_factcheck(out, [verdict("C1", "Supported", "machine-checked"),
                          verdict("C2", "Supported", "machine-checked")], checked_on="2026-11-01")
    run_engine(bvb, out)
    data = summary.collect(bvb, out, load_registry())
    assert data["sources_checked_before_as_of"] is True
    text = summary.render(data)
    assert text.splitlines()[2].startswith(
        "Sources were last checked on 2026-11-01, before this record's as-of date: they have "
        "not been checked for this run. Decision `example-build-vs-buy`, as of 2026-12-05"
    )
    assert "Sources checked on 2026-11-01." not in text
    assert "fact check older than this record" in text


# --- 6. ties ----------------------------------------------------------------------------


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A")])
def test_tie_is_reported_without_naming_one_recommendation(tmp_path, order):
    """A = -500.  B = 0.5 * 0 + 0.5 * -1000 = -500.  Same answer whichever is listed first."""
    record = one_chance(tmp_path, "example-tie", 0.5, {"A": 500, "By": 0, "Bn": 1000},
                        options=order)
    text = page(record)
    assert (
        "**Tie: the numbers do not pick one option.** At P50 cost A and B tie (EV -500 each); "
        "at P80 cost A and B tie (EV -500 each)."
    ) in text
    # Each tied option gets its line: A costs 500; B's full program is Bn at 1,000.
    assert "Full program (A, tied): cost 500 (P50) to 500 (P80)" in text
    assert "Full program (B, tied): cost 1,000 (P50) to 1,000 (P80)" in text
    assert "**A: EXAMPLE option A.**" not in text and "**B: EXAMPLE option B.**" not in text
    assert "tie" in (record.parent / "out" / "decision.md").read_text()


# --- 8. every option negative -----------------------------------------------------------


def test_all_negative_is_said_with_each_options_zero_crossing(tmp_path):
    """A = -100 always.  B = -200 (1 - p) reaches 0 only at p = 1 and is never positive."""
    record = one_chance(tmp_path, "example-negative", 0.8, {"A": 100, "By": 0, "Bn": 200})
    data = summary.collect(record, run_engine(record), load_registry())
    assert data["all_options_negative"] == {"p50": True, "p80": True}
    assert (
        "Every option has a negative expected value at today's probabilities (at P50 and P80 "
        "cost): the best is the least negative, not a gain. A stays negative at every "
        "probability; B stays negative at every probability."
    ) in summary.render(data)

    # An option that does cross: EV(A) = -300 + 1000p is zero at p = 0.30 (P50 cost);
    # at P80 cost take EV(A) = -400 + 1000p, zero at p = 0.40. p is 0.20 now.
    crossing = copy.deepcopy(data)

    def rows(at: float) -> list[dict]:
        return [
            {"option": "A", "name": "EXAMPLE", "uncertainty": "U1", "current_p": 0.2,
             "ev_now": -100.0, "crossings": [{"p": at, "direction": "up"}]},
            {"option": "B", "name": "EXAMPLE", "uncertainty": "U1", "current_p": 0.2,
             "ev_now": -50.0, "crossings": []},
        ]

    crossing["zero_crossings"] = {"p50": rows(0.3), "p80": rows(0.4)}
    assert (
        "A turns positive if U1 rises above p = 0.30 at P50 cost (0.40 at P80 cost); "
        "B stays negative at every probability."
    ) in summary.render(crossing)


def test_build_vs_buy_is_not_called_all_negative(bvb):
    assert "negative expected value" not in page(bvb)


# --- 9. a probability whose basis names a source ----------------------------------------


def sourced(bvb: Path) -> Path:
    data = load_yaml(bvb)
    data["uncertainties"][0]["basis"] = "source:fedramp-notices"
    bvb.write_text(yaml.safe_dump(data, sort_keys=False))
    return bvb


def test_unchecked_source_basis_stays_under_needs_user_confirmation(bvb):
    record = sourced(bvb)
    out = run_engine(record)
    data = summary.collect(record, out, load_registry())
    assert data["verification_log"] == {
        "machine-checked": [], "needs user confirmation": ["U1"], "assumption": ["A1"]}
    assert data["unchecked_sources"] == ["U1"]
    assert "- needs user confirmation: 1 (U1)" in summary.render(data)
    assert "1 probability naming a source nobody checked" in summary.render(data)
    assert "(named, not checked: treat as an assumption)" in (out / "decision.md").read_text()


def test_source_basis_supported_by_a_verdict_is_machine_checked(bvb):
    record = sourced(bvb)
    out = record.parent / "out"
    write_factcheck(out, [verdict("C1", "Supported", "machine-checked"),
                          verdict("C2", "Supported", "machine-checked"),
                          verdict("U1", "Supported", "machine-checked",
                                  quote="EXAMPLE: the source gives 35 percent.")])
    run_engine(record, out, use_factcheck=True)
    data = summary.collect(record, out, load_registry())
    assert data["verification_log"] == {
        "machine-checked": ["C1", "C2", "U1"], "needs user confirmation": [], "assumption": ["A1"]}
    assert data["unchecked_sources"] == []
    assert "(supported by the fact check)" in (out / "decision.md").read_text()


def test_refuses_when_the_engine_ran_before_the_fact_check_that_supports_a_probability(bvb):
    record = sourced(bvb)
    out = run_engine(record)                       # no factcheck.json yet: U1 not checked
    write_factcheck(out, [verdict("C1", "Supported", "machine-checked"),
                          verdict("C2", "Supported", "machine-checked"),
                          verdict("U1", "Supported", "machine-checked",
                                  quote="EXAMPLE: the source gives 35 percent.")])
    with pytest.raises(ValueError, match="disagree on whether the sourced probability of U1"):
        summary.collect(record, out, load_registry())


# --- 10. the registry was not loaded ----------------------------------------------------


def test_never_claims_registry_anchors_when_the_registry_was_not_loaded(bvb):
    out = run_engine(bvb)
    text = summary.render(summary.collect(bvb, out, None))
    assert "Every line has a registry anchor" not in text
    assert (
        "- Source registry not loaded: no anchor was checked against it. Only owners, bases "
        "and vendor quotes were checked."
    ) in text
    assert "source registry not loaded" in text.split("not yet safe to act on")[1]
    loaded = summary.render(summary.collect(bvb, out, load_registry()))
    assert "- None. Every line has a registry anchor or an owned assumption." in loaded


# --- 11. an unstable or caveated result -------------------------------------------------


def test_unstable_result_shows_both_values_for_both_contenders(tmp_path):
    """A costs 100.  By and Bn cost (0, 80, 250): P50 = 570/6 = 95, P80 = 95 + 0.8416*250/6
    = 130.07.  P50: B -95 beats A -100.  P80: A -100 beats B -130."""
    record = one_chance(tmp_path, "example-unstable", 0.5,
                        {"A": 100, "By": (0, 80, 250), "Bn": (0, 80, 250)})
    text = page(record)
    assert (
        "**No stable answer.** B is best at P50 cost (EV -95); A is best at P80 cost (EV -100). "
        "The choice turns on cost risk. Both (EV at P50 / P80 cost): B -95 / -130; A -100 / -100."
    ) in text
    assert "Full program (B, best at P50 cost): cost 95 (P50) to 130 (P80)" in text


def test_full_program_line_names_its_option(tmp_path):
    """B's outcomes cost 0 (By) and 200 (Bn, 20% likely): the full program is the 200 one."""
    record = one_chance(tmp_path, "example-named", 0.8, {"A": 100, "By": 0, "Bn": 200})
    assert (
        "Full program (B): cost 200 (P50) to 200 (P80), peak 0.0 FTE, authorization in month "
        "n/a. Downside: 20% chance of NPV -200."
    ) in page(record)


def test_not_yet_safe_line_counts_what_stands_in_the_way(bvb):
    out = bvb.parent / "out"
    write_factcheck(out, [verdict("C1", "Outdated", "machine-checked"),
                          verdict("C2", "Unverifiable", "needs user confirmation")])
    run_engine(bvb, out)
    data = summary.collect(bvb, out, load_registry())
    flags = len(data["red_flags"])
    assert flags >= 1
    assert (
        "**Best on the numbers, not yet safe to act on:** 1 failed claim, 1 unverifiable claim, "
        f"0 claims not checked, 0 unanchored cost lines, {flags} red flag{'' if flags == 1 else 's'}"
    ) in summary.render(data)


def test_no_not_yet_safe_line_when_nothing_stands_in_the_way(bvb):
    out = bvb.parent / "out"
    write_factcheck(out, [verdict("C1", "Supported", "machine-checked"),
                          verdict("C2", "Supported", "machine-checked")])
    run_engine(bvb, out)
    for name in ("factcheck.md", "cost-roi.md"):
        (out / name).write_text("EXAMPLE report\n")
    data = summary.collect(bvb, out, load_registry())
    data["red_flags"] = []
    text = summary.render(data)
    assert "not yet safe to act on" not in text
    assert text.splitlines()[-1] == (
        "Detail: `factcheck.md`, `cost-roi.md`, `decision.md` in this folder.")


# --- 15 and 16. gate problems; questions worth nothing ----------------------------------


def test_gate_problems_are_in_the_summary(tmp_path):
    gate = {**GATE, "pause_if": ["Things look bad"]}
    record = one_chance(tmp_path, "example-gates", 0.8, {"A": 100, "By": 0, "Bn": 200},
                        gates=[gate])
    text = page(record)
    assert (
        "- **Gate criteria**: 1 of 2 have problems: G1 pause_if “Things look bad” "
        "(not measurable: name a number, a date or a document)."
    ) in text
    assert "1 gate criterion with a problem" in text


def test_says_no_question_changes_the_choice_when_the_top_value_is_zero(tmp_path):
    out = tmp_path / "out"
    dt.write_reports(dt.run(SAMPLE, load_registry()), out)
    text = summary.render(summary.collect(SAMPLE, out, load_registry()))
    assert (
        "- No question changes the choice: the value of information is 0 for every "
        "uncertainty, at P50 and at P80 cost."
    ) in text
    assert "worth up to 0" not in text
    assert not re.search(r"(?<!\d)-0\b(?![.,]\d)", text)      # no "-0" anywhere


# --- 18. cut lists and reports that are not there ---------------------------------------


def test_footer_names_only_the_reports_that_exist(bvb):
    out = run_engine(bvb)
    text = summary.render(summary.collect(bvb, out, load_registry()))
    assert text.splitlines()[-1] == (
        "Detail: `decision.md` in this folder. Not in this folder: `factcheck.md` (fact check "
        "not run), `cost-roi.md` (cost verification not run)."
    )


def test_pointer_to_a_missing_report_says_it_is_missing(bvb):
    out = run_engine(bvb)
    data = summary.collect(bvb, out, load_registry())
    data["red_flags"] = [
        {"model": "program", "flag": f"example_flag_{i}", "evidence": "EXAMPLE evidence"}
        for i in range(10)
    ]
    # 10 flags, 6 shown: 4 more.
    assert (
        "- …and 4 more in `cost-roi.md`. That file is not in this folder: cost verification "
        "not run."
    ) in summary.render(data)
    (out / "cost-roi.md").write_text("EXAMPLE report\n")
    present = summary.render(summary.collect(bvb, out, load_registry()) | {"red_flags": data["red_flags"]})
    assert "- …and 4 more in `cost-roi.md`." in present.splitlines()


def test_long_id_lists_are_cut_with_a_count(bvb):
    out = bvb.parent / "out"
    write_factcheck(out, [])
    run_engine(bvb, out)
    data = summary.collect(bvb, out, load_registry())
    data["unverifiable_claims"] = [{"claim": f"C{i}"} for i in range(1, 16)]   # 15, 12 shown
    text = summary.render(data)
    assert (
        "- Unverifiable: C1, C2, C3, C4, C5, C6, C7, C8, C9, C10, C11, C12, "
        "+3 more in `factcheck.json`."
    ) in text


def test_page_stays_within_the_limit_when_everything_is_long(bvb):
    out = bvb.parent / "out"
    write_factcheck(out, [])
    run_engine(bvb, out)
    data = summary.collect(bvb, out, load_registry())
    data["failed_claims"] = [
        {"claim": f"C{i}", "verdict": "Outdated", "text": "EXAMPLE claim", "source": "example",
         "source_version": "EXAMPLE"} for i in range(40)
    ]
    data["unverifiable_claims"] = [{"claim": f"V{i}"} for i in range(40)]
    data["claims_not_checked"] = [f"N{i}" for i in range(40)]
    data["unanchored"] = [{"model": "program", "line": f"L{i}", "reason": "EXAMPLE"} for i in range(40)]
    data["red_flags"] = [{"model": "program", "flag": f"flag_{i}", "evidence": "EXAMPLE"} for i in range(40)]
    data["gate_problems"] = [
        {"gate": f"G{i}", "kind": "pause_if", "criterion": "EXAMPLE", "issues": ["gate has no owner"]}
        for i in range(10)
    ]
    data["engine_warnings"] = ["EXAMPLE warning one", "EXAMPLE warning two"]
    lines = summary.render(data).splitlines()
    assert len(lines) <= summary.MAX_LINES
    # factcheck.json is there, its write-up is not.
    assert ("- …and 34 more in `factcheck.md`. That file is not in this folder: the fact-check "
            "write-up was not found.") in lines
    assert any(line.endswith("+7 more in `decision.md`.") for line in lines)   # 10 gates, 3 shown
    assert any("+1 more in `decision.md`)" in line for line in lines)           # 2 warnings, 1 shown
