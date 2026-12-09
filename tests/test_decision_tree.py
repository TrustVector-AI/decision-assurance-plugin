"""Decision tree engine. Expected values are hand-computed; the working is in comments."""

import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from schemas import DecisionRecord, SourceRegistry
from schemas.loader import load_decision_record, load_yaml
from scripts import decision_tree as dt

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "quickstart" / "decision.yaml"


def uncertainty(uid: str, p: float, basis: str = "assumption") -> dict:
    return {"id": uid, "name": f"EXAMPLE {uid}", "p": p, "basis": basis,
            "owner": "EXAMPLE", "who_can_confirm": f"EXAMPLE confirmer of {uid}",
            "evidence_needed": f"EXAMPLE evidence for {uid}"}


def two_by_two(p1: float = 0.4, p2: float = 0.5) -> dict:
    """Two options, two uncertainties.

    A: U1 (p1) -> if yes: U2 (p2) -> 1000 or 200; if no: -500
    B: U2 (p2) -> 300 or 0

    With p1 = 0.4 and p2 = 0.5:
        EV(A_yes) = 0.5 * 1000 + 0.5 * 200 = 600
        EV(A)     = 0.4 * 600 + 0.6 * -500 = -60
        EV(B)     = 0.5 * 300 + 0.5 * 0    = 150      -> best is B, EV 150
    """
    return {
        "decision_id": "two-by-two",
        "as_of": "2026-12-05",
        "question": "EXAMPLE question",
        "owner": "EXAMPLE",
        "options": [
            {"id": "A", "name": "EXAMPLE option A"},
            {"id": "B", "name": "EXAMPLE option B"},
        ],
        "uncertainties": [uncertainty("U1", p1), uncertainty("U2", p2)],
        "tree": [
            {"id": "D1", "type": "decision", "children": ["A", "B"]},
            {"id": "A", "type": "chance", "uncertainty": "U1", "children": ["A_yes", "A_no"]},
            {"id": "A_yes", "type": "chance", "uncertainty": "U2", "children": ["A_yy", "A_yn"]},
            {"id": "A_yy", "type": "terminal", "payoff_ref": "costs/A.yaml#yy"},
            {"id": "A_yn", "type": "terminal", "payoff_ref": "costs/A.yaml#yn"},
            {"id": "A_no", "type": "terminal", "payoff_ref": "costs/A.yaml#no"},
            {"id": "B", "type": "chance", "uncertainty": "U2", "children": ["B_y", "B_n"]},
            {"id": "B_y", "type": "terminal", "payoff_ref": "costs/B.yaml#y"},
            {"id": "B_n", "type": "terminal", "payoff_ref": "costs/B.yaml#n"},
        ],
        "gates": [
            {"id": "G1", "when": "EXAMPLE review", "owner": "EXAMPLE Owner",
             "proceed_if": ["Signed sponsorship letter received"],
             "pause_if": ["Fewer than 2 written quotes by 2027-03-31", "Things look bad"]},
            {"id": "G2", "when": "EXAMPLE later review", "proceed_if": ["Pipeline above 3 agencies"]},
        ],
    }


PAYOFFS = {"A_yy": 1000.0, "A_yn": 200.0, "A_no": -500.0, "B_y": 300.0, "B_n": 0.0}
PAYOFFS_P80 = {"A_yy": 800.0, "A_yn": 0.0, "A_no": -700.0, "B_y": 250.0, "B_n": -50.0}


def record(**kwargs) -> DecisionRecord:
    return DecisionRecord.model_validate(two_by_two(**kwargs))


# --- rollback -------------------------------------------------------------------


def test_rollback_expected_values():
    result = dt.rollback(record(), PAYOFFS)
    assert result["values"]["A_yes"] == pytest.approx(600.0)
    assert result["options"] == {"A": pytest.approx(-60.0), "B": pytest.approx(150.0)}
    assert result["best"] == "B"
    assert result["ev"] == pytest.approx(150.0)
    assert result["choices"] == {"D1": "B"}


def test_rollback_at_p80_payoffs():
    # EV(A) = 0.4 * (0.5 * 800 + 0.5 * 0) + 0.6 * -700 = 160 - 420 = -260
    # EV(B) = 0.5 * 250 + 0.5 * -50 = 100
    result = dt.rollback(record(), PAYOFFS_P80)
    assert result["options"] == {"A": pytest.approx(-260.0), "B": pytest.approx(100.0)}


def test_rollback_with_probability_override():
    # U1 certain: EV(A) = 600 -> A is best
    result = dt.rollback(record(), PAYOFFS, {"U1": [1.0, 0.0]})
    assert result["best"] == "A" and result["ev"] == pytest.approx(600.0)


def test_ties_go_to_the_first_option():
    payoffs = dict(PAYOFFS, A_yy=300.0, A_yn=300.0, A_no=300.0, B_y=300.0, B_n=300.0)
    assert dt.rollback(record(), payoffs)["best"] == "A"


def test_three_way_chance_node():
    data = two_by_two()
    data["tree"][6] = {"id": "B", "type": "chance", "uncertainty": "U2",
                       "children": ["B_y", "B_n"], "probabilities": [0.5, 0.5]}
    data["uncertainties"].append(uncertainty("U3", 0.2))
    data["tree"][5] = {"id": "A_no", "type": "chance", "uncertainty": "U3",
                       "children": ["N1", "N2", "N3"], "probabilities": [0.2, 0.3, 0.5]}
    for node_id in ("N1", "N2", "N3"):
        data["tree"].append({"id": node_id, "type": "terminal", "payoff_ref": "costs/A.yaml#x"})
    payoffs = dict(PAYOFFS, N1=100.0, N2=0.0, N3=-1000.0)
    rec = DecisionRecord.model_validate(data)
    # EV(A_no) = 0.2 * 100 + 0.3 * 0 + 0.5 * -1000 = -480; EV(A) = 0.4 * 600 + 0.6 * -480 = -48
    assert dt.rollback(rec, payoffs)["options"]["A"] == pytest.approx(-48.0)
    assert dt.with_first_probability([0.2, 0.3, 0.5], 0.6) == pytest.approx([0.6, 0.15, 0.25])
    assert dt.with_first_probability([1.0, 0.0, 0.0], 0.4) == pytest.approx([0.4, 0.3, 0.3])


# --- value of information ---------------------------------------------------------


def test_evpi_for_u1():
    # U1 yes: A = 600, B = 150 -> 600.  U1 no: A = -500, B = 150 -> 150.
    # Informed EV = 0.4 * 600 + 0.6 * 150 = 330.  EVPI = 330 - 150 = 180.
    assert dt.evpi(record(), PAYOFFS, "U1") == pytest.approx(180.0)


def test_evpi_for_u2_is_zero_because_b_wins_either_way():
    # U2 yes: A = 0.4 * 1000 - 300 = 100, B = 300 -> 300.
    # U2 no:  A = 0.4 * 200 - 300 = -220, B = 0   -> 0.
    # Informed EV = 0.5 * 300 + 0.5 * 0 = 150.  EVPI = 0.
    assert dt.evpi(record(), PAYOFFS, "U2") == pytest.approx(0.0)


def test_evpi_table_is_ranked_and_names_who_can_confirm():
    rows = dt.evpi_table(record(), PAYOFFS)
    assert [(r["rank"], r["uncertainty"]) for r in rows] == [(1, "U1"), (2, "U2")]
    assert rows[0]["evpi"] == pytest.approx(180.0)
    assert rows[0]["who_can_confirm"] == "EXAMPLE confirmer of U1"
    assert rows[0]["evidence_needed"] == "EXAMPLE evidence for U1"
    assert rows[0]["basis"] == "assumption"


def test_evpi_is_never_negative():
    for p1 in (0.0, 0.1, 0.59, 0.6, 0.9, 1.0):
        rec = record(p1=p1)
        for uid in ("U1", "U2"):
            assert dt.evpi(rec, PAYOFFS, uid) >= -1e-9


# --- switch points --------------------------------------------------------------


def test_switch_point_on_u1():
    # EV(A) = 600 p - 500 (1 - p) = 1100 p - 500.  EV(B) = 150.
    # Equal when p = 650 / 1100 = 0.590909...
    points = dt.switch_points(record(), PAYOFFS, "U1")
    assert len(points) == 1
    assert points[0]["p_switch"] == pytest.approx(650 / 1100, abs=1e-6)
    assert (points[0]["below"], points[0]["above"]) == ("B", "A")


def test_no_switch_point_on_u2():
    # EV(A) = 0.4 * (800 q + 200) - 300 = 320 q - 220; EV(B) = 300 q.  A never catches B.
    assert dt.switch_points(record(), PAYOFFS, "U2") == []


def test_switch_table_carries_current_p_and_confirmer():
    rows = dt.switch_table(record(), PAYOFFS)
    assert len(rows) == 1
    assert rows[0]["current_p"] == 0.4
    assert rows[0]["who_can_confirm"] == "EXAMPLE confirmer of U1"


# --- validation -----------------------------------------------------------------


def test_probabilities_summing_to_1_1_stop_the_run():
    # Eval case 13.
    data = two_by_two(p2=0.6)
    data["tree"][6]["probabilities"] = [0.6, 0.5]
    with pytest.raises(ValidationError, match="probabilities sum to 1.1"):
        DecisionRecord.model_validate(data)


def test_missing_payoff_stops_the_run():
    payoffs = {k: v for k, v in PAYOFFS.items() if k != "A_no"}
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.validate(record(), payoffs)
    assert caught.value.problems == ["terminal A_no: payoff costs/A.yaml#no did not resolve"]


def test_basis_naming_an_unknown_source_stops_the_run():
    data = two_by_two()
    data["uncertainties"][0]["basis"] = "source:not-in-registry"
    registry = SourceRegistry.model_validate(
        {"generated": "2026-12-05",
         "entries": [{"id": "known", "title": "EXAMPLE", "tier": "T2",
                      "url": "https://example.gov/x", "topics": ["x"],
                      "last_verified": "2026-12-05"}]}
    )
    rec = DecisionRecord.model_validate(data)
    with pytest.raises(dt.TreeValidationError, match="not in the registry"):
        dt.validate(rec, PAYOFFS, registry)
    data["uncertainties"][0]["basis"] = "source:known"
    dt.validate(DecisionRecord.model_validate(data), PAYOFFS, registry)


def test_record_without_a_tree_stops_the_run():
    rec = DecisionRecord.model_validate(
        {"decision_id": "x", "as_of": "2026-12-05", "question": "EXAMPLE", "owner": "EXAMPLE"}
    )
    with pytest.raises(dt.TreeValidationError, match="no tree"):
        dt.validate(rec, {})


def test_unresolvable_payoff_ref_is_listed(tmp_path):
    path = tmp_path / "decision.yaml"
    path.write_text(json.dumps(two_by_two()))
    with pytest.raises(dt.TreeValidationError) as caught:
        dt.load_payoffs(load_decision_record(path), path)
    assert len(caught.value.problems) == 5
    assert all("does not exist" in p for p in caught.value.problems)


# --- gates ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "criterion, measurable, measure",
    [
        ("Fewer than 2 written quotes by 2027-03-31", True, "date"),
        ("Pipeline above 3 agencies", True, "number"),
        ("Signed sponsorship letter received", True, "document"),
        ("Things look bad", False, "none"),
        ("Leadership feels confident", False, "none"),
    ],
)
def test_is_measurable(criterion, measurable, measure):
    assert dt.is_measurable(criterion) == (measurable, measure)


def test_gate_check_flags_unmeasurable_and_unowned_criteria():
    rows = dt.check_gates(record())
    by_criterion = {r["criterion"]: r for r in rows}
    assert by_criterion["Signed sponsorship letter received"]["issues"] == []
    assert by_criterion["Things look bad"]["issues"] == [
        "not measurable: name a number, a date or a document"
    ]
    assert by_criterion["Pipeline above 3 agencies"]["issues"] == ["gate has no owner"]
    assert len(rows) == 4


def test_gate_without_criteria_is_flagged():
    data = two_by_two()
    data["gates"] = [{"id": "G9", "when": "EXAMPLE", "owner": "EXAMPLE"}]
    rows = dt.check_gates(DecisionRecord.model_validate(data))
    assert rows[0]["issues"] == ["gate has no criteria"]


# --- Mermaid and the full analysis ------------------------------------------------


def test_mermaid_rendering():
    rec = record()
    text = dt.render_mermaid(rec, dt.rollback(rec, PAYOFFS))
    lines = text.splitlines()
    assert lines[0] == "flowchart LR"
    assert '    D1["D1<br/>EV 150"]' in lines
    assert '    A_no(["A_no<br/>-500"])' in lines
    assert '    D1 ==>|"EXAMPLE option B"| B' in lines        # best path is thick
    assert '    D1 -->|"EXAMPLE option A"| A' in lines
    assert '    A -->|"p = 0.40"| A_yes' in lines
    assert '    A -->|"p = 0.60"| A_no' in lines


def test_analyse_reports_both_levels():
    result = dt.analyse(record(), {"p50": PAYOFFS, "p80": PAYOFFS_P80})
    assert result["recommended"] == {
        "p50": "B", "p80": "B", "stable": True,
        "ev_p50": pytest.approx(150.0), "ev_p80": pytest.approx(100.0),
    }
    rows = {r["option"]: r for r in result["ev_table"]}
    assert rows["A"]["ev_p50"] == pytest.approx(-60.0)
    assert rows["A"]["ev_p80"] == pytest.approx(-260.0)
    assert rows["B"]["best_at_p50"] and rows["B"]["best_at_p80"]
    assert result["evpi"]["p50"][0]["uncertainty"] == "U1"
    assert result["mermaid"].startswith("flowchart LR")
    json.dumps(result)


def test_example_decision_runs_end_to_end():
    result = dt.run(SAMPLE)
    assert {r["option"] for r in result["ev_table"]} == {"A", "B"}
    payoffs = result["payoffs"]["p50"]
    # EV(A) is the probability-weighted mix of its two cost-engine NPVs
    expected = 0.3 * payoffs["A_yes"] + 0.7 * payoffs["A_no"]
    assert {r["option"]: r["ev_p50"] for r in result["ev_table"]}["A"] == pytest.approx(expected)
    assert result["gates"] and all(g["issues"] == [] for g in result["gates"])


def test_cli(tmp_path, capsys):
    missing_registry = str(tmp_path / "none.yaml")
    assert dt.main([str(SAMPLE), "--registry", missing_registry]) == 0
    assert "Value of perfect information" in capsys.readouterr().out

    broken = load_yaml(SAMPLE)
    broken["uncertainties"][0]["p"] = 0.6
    broken["tree"][1]["probabilities"] = [0.6, 0.5]
    path = tmp_path / "broken.yaml"
    path.write_text(yaml.safe_dump(broken))
    assert dt.main([str(path), "--registry", missing_registry]) == 1
    assert "the run has stopped" in capsys.readouterr().err


# --- options matrix and the Markdown report ---------------------------------------

from schemas.loader import load_cost_model
from scripts import cost_engine as ce

BUILD_VS_BUY = ROOT / "examples" / "kestrel" / "decision.yaml"


def test_terminal_probabilities_multiply_down_the_path():
    # A: U1 0.4 -> U2 0.5 -> A_yy 0.2, A_yn 0.2; U1 no 0.6 -> A_no
    rec = record()
    assert dt.terminal_probabilities(rec, "A", {}) == [
        ("A_yy", pytest.approx(0.2)), ("A_yn", pytest.approx(0.2)), ("A_no", pytest.approx(0.6)),
    ]
    assert dt.terminal_probabilities(rec, "B", {}) == [("B_y", 0.5), ("B_n", 0.5)]
    assert dt.terminal_probabilities(rec, "A_no", {}) == [("A_no", 1.0)]


def test_options_matrix_matches_the_cost_engine():
    result = dt.run(BUILD_VS_BUY)
    rows = {row["option"]: row for row in result["options_matrix"]}
    assert list(rows) == ["A", "B", "C", "D"]
    model = load_cost_model(BUILD_VS_BUY.parent / "costs" / "program.yaml")
    won = ce.evaluate(model, "platform_vendor_sponsor")
    lost = ce.evaluate(model, "platform_vendor_no_sponsor")

    c = rows["C"]
    assert [o["probability"] for o in c["outcomes"]] == [pytest.approx(0.35), pytest.approx(0.65)]
    assert c["ev_p50"] == pytest.approx(0.35 * won["npv"]["p50"] + 0.65 * lost["npv"]["p50"])
    assert c["ev_p80"] == pytest.approx(0.35 * won["npv"]["p80"] + 0.65 * lost["npv"]["p80"])
    assert c["expected_cost_p50"] == pytest.approx(
        0.35 * won["totals"]["cost_p50"] + 0.65 * lost["totals"]["cost_p50"]
    )
    # the full program is the sponsor-confirmed outcome; the downside is stopping at the gate
    assert c["full_program"] == "C_yes" and c["downside"] == "C_no"
    assert c["full_cost_p50"] == pytest.approx(won["totals"]["cost_p50"])
    assert c["downside_npv_p80"] == pytest.approx(lost["npv"]["p80"])
    assert c["downside_probability"] == pytest.approx(0.65)
    assert c["authorization_month"] == 10 and rows["A"]["authorization_month"] == 16
    assert c["peak_fte"] == pytest.approx(won["staffing"]["peak_fte"])
    assert c["vendor_p50"] == pytest.approx(won["totals"]["vendor_p50"])
    assert c["expected_risk_cost"] == pytest.approx(won["risk"]["expected_cost"])
    assert c["cost_of_delay_per_month"] == pytest.approx(
        ce.delay_sensitivity(model, "platform_vendor_sponsor", (6,))[0]["cost_of_delay_per_month"]
    )

    d = rows["D"]
    assert d["ev_p50"] == 0 and d["full_cost_p50"] == 0 and d["peak_fte"] == 0
    assert d["authorization_month"] is None and d["cost_of_delay_per_month"] is None
    assert d["downside_probability"] == 1.0
    json.dumps(result)


def test_build_vs_buy_example_has_a_switch_point_and_information_value():
    result = dt.run(BUILD_VS_BUY)
    assert result["recommended"]["p50"] == "D"
    switches = result["switch_points"]["p50"]
    assert [(s["uncertainty"], s["below"]) for s in switches] == [("U1", "D")]
    assert 0.35 < switches[0]["p_switch"] < 1
    # knowing the sponsor's answer first: 0.35 * best NPV with a sponsor, against 0 today
    best_with_sponsor = max(
        value for key, value in result["payoffs"]["p50"].items() if key.endswith("_yes")
    )
    assert result["evpi"]["p50"][0]["evpi"] == pytest.approx(0.35 * best_with_sponsor)


def test_analyse_without_a_record_path_has_no_matrix():
    result = dt.analyse(record(), {"p50": PAYOFFS, "p80": PAYOFFS_P80})
    assert result["options_matrix"] == []
    assert [u["id"] for u in result["uncertainties"]] == ["U1", "U2"]


def test_markdown_report_has_every_section():
    text = dt.render_markdown(dt.run(BUILD_VS_BUY))
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Recommendation", "## Tree", "## Expected value", "## Options matrix",
        "## Value of information", "## Switch points", "## Gate criteria",
    ]
    assert "```mermaid\nflowchart LR" in text
    assert "| Who can confirm | Evidence needed |" in text
    assert "EXAMPLE agency contracting officer" in text
    assert "EXAMPLE signed sponsorship letter or funded requirement" in text
    assert "| P50 | U1 | 0.35 | D to " in text
    assert "| G1 | EXAMPLE month 6 leadership review | EXAMPLE Owner | proceed_if |" in text


def test_markdown_report_without_cost_models_and_with_gate_issues():
    text = dt.render_markdown(dt.analyse(record(), {"p50": PAYOFFS, "p80": PAYOFFS_P80}))
    assert "## Options matrix" not in text
    assert "the best option is **B: EXAMPLE option B** (EV 150 at P50 cost, 100 at P80 cost)" in text
    assert "| A | EXAMPLE option A | -60 | -260 |  |" in text
    assert "| B | EXAMPLE option B | 150 | 100 | yes |" in text
    assert "| 1 | U1: EXAMPLE U1 | 0.40 | assumption | 180 |" in text
    assert "| pause_if | Things look bad | no | not measurable: name a number, a date or a document |" in text
    assert "gate has no owner" in text


def test_markdown_says_when_the_best_option_depends_on_cost():
    flipped = dict(PAYOFFS_P80, A_no=400.0, A_yy=2000.0)
    text = dt.render_markdown(dt.analyse(record(), {"p50": PAYOFFS, "p80": flipped}))
    assert "The best option depends on cost: **B** at P50 cost" in text
    assert "but **A** at P80 cost" in text


def test_out_writes_both_report_files(tmp_path, capsys):
    folder = tmp_path / "reports" / "example"
    assert dt.main([str(BUILD_VS_BUY), "--out", str(folder)]) == 0
    assert "decision.md" in capsys.readouterr().out
    data = json.loads((folder / "decision.json").read_text())
    assert data["decision_id"] == "example-build-vs-buy"
    assert (folder / "decision.md").read_text() == dt.render_markdown(dt.run(BUILD_VS_BUY))
    assert dt.main([str(BUILD_VS_BUY), "--markdown"]) == 0
    assert capsys.readouterr().out.startswith("# Decision: EXAMPLE")
