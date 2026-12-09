"""Red-flag checks: a clean model raises nothing; each broken copy raises its flag."""

import json
from pathlib import Path

import pytest

from schemas import CostModel, DecisionRecord, SourceRegistry
from scripts import red_flags as rf
from test_cost_engine import CLASS_TABLE, base_model

ROOT = Path(__file__).resolve().parent.parent


def tagged_assumption(assumption_id: str, tags: list[str], text: str = "EXAMPLE") -> dict:
    return {
        "id": assumption_id,
        "text": text,
        "owner": "EXAMPLE",
        "basis": "EXAMPLE",
        "range": ["low", "high"],
        "who_can_confirm": "EXAMPLE",
        "tags": tags,
    }


def clean_model() -> dict:
    """M1 from the cost engine tests, completed so that no check fires.

    Base cost (everything except contingency) at PERT means:
        M1 lines 374.5 + conmon 6 * 10 = 60 + hosting 12 * 5 = 60 -> 494.5
    Contingency 100 -> 100 / 494.5 = 20.2%, just above the class 4 floor of 20%.
    as_of 2026-12-05 and authorization month 7 -> authorized on 2027-07-05.
    """
    data = base_model()
    data["as_of"] = "2026-12-05"
    data["lines"] += [
        {"id": "L4", "wbs": "conmon", "low": 10, "likely": 10, "high": 10,
         "unit": "USD per month", "timing": "recurring", "start_month": 7, "assumption": "X"},
        {"id": "L5", "wbs": "hosting_delta", "low": 5, "likely": 5, "high": 5,
         "unit": "USD per month", "timing": "recurring", "start_month": 1, "assumption": "X"},
        {"id": "L6", "wbs": "contingency", "low": 100, "likely": 100, "high": 100,
         "unit": "USD", "timing": "one_time", "start_month": 1, "assumption": "X"},
    ]
    data["revenue"][0]["earliest_month"] = 7
    data["revenue"][0]["agency"] = "EXAMPLE Agency One"
    data["revenue"].append(
        {"id": "R2", "customer": "EXAMPLE Agency Two", "agency": "EXAMPLE Agency Two",
         "acv": 600, "p_stage": 0.25, "ramp": 1, "earliest_month": 9,
         "depends_on_authorization": True, "assumption": "X", "sponsor_uncertainty": "U1"}
    )
    data["assumptions"] += [
        tagged_assumption("FIPS", ["fips199_categorization"]),
        tagged_assumption("BOUNDARY", ["boundary_scope", "federal_subset"]),
        tagged_assumption("NETTING", ["soc2_iso_netting"]),
    ]
    return data


def record() -> DecisionRecord:
    return DecisionRecord.model_validate(
        {
            "decision_id": "example",
            "as_of": "2026-12-05",
            "question": "EXAMPLE",
            "owner": "EXAMPLE",
            "uncertainties": [
                {"id": "U1", "name": "EXAMPLE sponsor confirmed", "p": 0.3,
                 "basis": "assumption", "owner": "EXAMPLE", "who_can_confirm": "EXAMPLE",
                 "evidence_needed": "EXAMPLE"}
            ],
        }
    )


def registry(deadline: str | None = "2027-08-01", vendor_tier: str = "T5") -> SourceRegistry:
    def entry(entry_id: str, tier: str) -> dict:
        return {"id": entry_id, "title": "EXAMPLE", "tier": tier,
                "url": f"https://example.gov/{entry_id}", "topics": ["example"],
                "last_verified": "2026-12-05"}

    data = {
        "generated": "2026-12-05",
        "entries": [entry("example-deadlines", "T2"), entry("vendor-blog", vendor_tier)],
    }
    if deadline:
        data["deadlines"] = [
            {"id": "example-cutoff", "date": deadline,
             "description": "EXAMPLE submission cut-off", "source": "example-deadlines"}
        ]
    return SourceRegistry.model_validate(data)


def model(data: dict) -> CostModel:
    return CostModel.model_validate(data)


def flags(findings: list[dict]) -> list[str]:
    return [f["flag"] for f in findings]


def run(data: dict, **kwargs) -> list[str]:
    kwargs.setdefault("record", record())
    kwargs.setdefault("registry", registry())
    return flags(rf.run_all(model(data), class_table=CLASS_TABLE, **kwargs))


# --- the clean model ---------------------------------------------------------


def test_clean_model_raises_nothing():
    assert run(clean_model()) == []


def test_every_finding_has_flag_evidence_and_fix():
    findings = rf.run_all(model(base_model()), class_table=CLASS_TABLE)
    assert findings
    for item in findings:
        assert set(item) == {"flag", "evidence", "fix"}
        assert all(isinstance(v, str) and v for v in item.values())


# --- 1 FIPS 199 --------------------------------------------------------------


def test_no_fips199_categorization():
    data = clean_model()
    data["assumptions"] = [a for a in data["assumptions"] if a["id"] != "FIPS"]
    assert run(data) == ["no_fips199_categorization"]


def test_fips199_assumption_may_live_on_the_decision_record():
    data = clean_model()
    data["assumptions"] = [a for a in data["assumptions"] if a["id"] != "FIPS"]
    rec = record().model_dump(mode="json")
    rec["assumptions"] = [tagged_assumption("A1", ["fips199_categorization"])]
    assert run(data, record=DecisionRecord.model_validate(rec)) == []


# --- 2 boundary --------------------------------------------------------------


def test_boundary_not_stated():
    data = clean_model()
    data["assumptions"] = [a for a in data["assumptions"] if a["id"] != "BOUNDARY"]
    assert run(data) == ["boundary_not_stated"]


def test_boundary_is_whole_product():
    data = clean_model()
    for a in data["assumptions"]:
        if a["id"] == "BOUNDARY":
            a["tags"] = ["boundary_scope", "whole_product"]
    assert run(data) == ["boundary_is_whole_product"]


# --- 3 recurring costs -------------------------------------------------------


@pytest.mark.parametrize(
    "drop, phrase",
    [("L4", "continuous monitoring"), ("L3", "annual assessment"), ("L5", "federal hosting delta")],
)
def test_missing_recurring_lines(drop, phrase):
    data = clean_model()
    data["lines"] = [l for l in data["lines"] if l["id"] != drop]
    findings = rf.missing_recurring_lines(model(data))
    assert flags(findings) == ["missing_recurring_costs"]
    assert phrase in findings[0]["evidence"]


def test_one_time_assessment_does_not_count_as_annual():
    data = clean_model()
    for line in data["lines"]:
        if line["id"] == "L3":
            line["timing"] = "one_time"
            del line["period_months"]
    assert "annual assessment" in rf.missing_recurring_lines(model(data))[0]["evidence"]


def test_model_with_no_conmon_or_annual_assessment_is_flagged():
    # Eval case 12.
    data = clean_model()
    data["lines"] = [l for l in data["lines"] if l["id"] not in ("L3", "L4")]
    evidence = rf.missing_recurring_lines(model(data))[0]["evidence"]
    assert "continuous monitoring" in evidence and "annual assessment" in evidence


# --- 4 revenue ---------------------------------------------------------------


def test_revenue_before_authorization():
    # Eval case 11: revenue starts month 3, authorization modelled for month 14.
    data = clean_model()
    data["horizon_years"] = 2
    data["authorization_month"] = 14
    data["revenue"][0]["earliest_month"] = 3
    data["revenue"][1]["earliest_month"] = 14
    findings = rf.revenue_before_authorization(model(data), record())
    assert flags(findings) == ["revenue_before_authorization"]
    assert "month 14" in findings[0]["evidence"]
    assert "R1 starts month 3" in findings[0]["evidence"]
    assert "R2" not in findings[0]["evidence"]


def test_revenue_without_sponsor_uncertainty():
    data = clean_model()
    data["revenue"][0]["sponsor_uncertainty"] = None
    assert run(data) == ["revenue_without_sponsor_uncertainty"]


def test_revenue_pointing_at_an_unknown_uncertainty():
    data = clean_model()
    data["revenue"][1]["sponsor_uncertainty"] = "U9"
    findings = rf.revenue_before_authorization(model(data), record())
    assert flags(findings) == ["revenue_without_sponsor_uncertainty"]
    assert "R2" in findings[0]["evidence"]


# --- 5 pipeline --------------------------------------------------------------


def test_single_agency_pipeline():
    data = clean_model()
    data["revenue"][1]["agency"] = "EXAMPLE Agency One"
    assert run(data) == ["single_agency_pipeline"]


def test_no_revenue_is_not_a_pipeline_flag():
    data = clean_model()
    data["revenue"] = []
    data["scenarios"] = []
    assert rf.single_agency_pipeline(model(data)) == []


# --- 6 assessment anchors ----------------------------------------------------


def assessment_anchored(data: dict, anchor: str) -> dict:
    for line in data["lines"]:
        if line["id"] == "L3":
            del line["assumption"]
            del line["quotes"]
            line["anchor"] = anchor
    return data


def test_assessment_anchored_to_t5():
    assert run(assessment_anchored(clean_model(), "vendor-blog")) == ["assessment_anchored_to_t5"]


def test_assessment_anchor_missing_from_registry():
    assert run(assessment_anchored(clean_model(), "nowhere")) == ["assessment_anchor_not_in_registry"]


def test_assessment_anchored_to_non_t5_source_passes():
    data = assessment_anchored(clean_model(), "vendor-blog")
    assert run(data, registry=registry(vendor_tier="T3")) == []


def test_assessment_needs_two_written_quotes():
    data = clean_model()
    for line in data["lines"]:
        if line["id"] == "L3":
            line["quotes"] = 1
    assert run(data) == ["assessment_without_written_quotes"]


# --- 7 netting ---------------------------------------------------------------


def test_no_soc2_iso_netting():
    data = clean_model()
    data["assumptions"] = [a for a in data["assumptions"] if a["id"] != "NETTING"]
    assert run(data) == ["no_soc2_iso_netting"]


# --- 8 staff ramp ------------------------------------------------------------


def test_staff_at_full_from_month_one():
    data = clean_model()
    for line in data["lines"]:
        if line["id"] == "L2":
            line["start_month"] = 1
            line["ramp_months"] = 0
    assert "staff_at_full_from_month_one" in run(data)


def test_staff_with_ramp_from_month_one_passes():
    data = clean_model()
    for line in data["lines"]:
        if line["id"] == "L2":
            line["start_month"] = 1
    assert rf.staff_at_full_from_month_one(model(data)) == []


# --- 9 contingency -----------------------------------------------------------


def test_contingency_share():
    contingency, base = rf.contingency_share(model(clean_model()))
    assert contingency == pytest.approx(100.0)
    assert base == pytest.approx(494.5)


def test_contingency_below_class():
    data = clean_model()
    for line in data["lines"]:
        if line["id"] == "L6":
            line["low"] = line["likely"] = line["high"] = 90     # 90 / 494.5 = 18.2%
    findings = rf.contingency_below_class(model(data), CLASS_TABLE)
    assert flags(findings) == ["contingency_below_class"]
    assert "18.2%" in findings[0]["evidence"]
    assert "20%" in findings[0]["evidence"]
    assert "not verified" in findings[0]["evidence"]


def test_no_contingency_line():
    data = clean_model()
    data["lines"] = [l for l in data["lines"] if l["id"] != "L6"]
    assert run(data) == ["no_contingency"]


# --- 10 deadlines ------------------------------------------------------------


def test_timeline_crossing_a_registry_deadline():
    # Authorized on 2027-07-05; a cut-off on 2027-06-11 falls inside the timeline.
    findings = rf.timeline_crosses_deadline(
        model(clean_model()), registry(deadline="2027-06-11"), record()
    )
    assert flags(findings) == ["timeline_crosses_deadline"]
    assert "2027-06-11" in findings[0]["evidence"]
    assert "2027-07-05" in findings[0]["evidence"]
    assert "example-deadlines" in findings[0]["evidence"]


def test_several_crossed_deadlines_make_one_finding():
    reg = registry("2027-06-11").model_dump(mode="json")
    reg["deadlines"].append(
        {"id": "earlier", "date": "2027-01-01", "description": "EXAMPLE earlier cut-off",
         "source": "example-deadlines"}
    )
    findings = rf.timeline_crosses_deadline(
        model(clean_model()), SourceRegistry.model_validate(reg), record()
    )
    assert len(findings) == 1
    assert "2 published deadline(s)" in findings[0]["evidence"]
    assert findings[0]["evidence"].index("2027-01-01") < findings[0]["evidence"].index("2027-06-11")


def test_deadline_after_authorization_is_not_crossed():
    assert rf.timeline_crosses_deadline(model(clean_model()), registry("2027-07-06"), record()) == []


def test_deadline_on_the_authorization_date_counts_as_crossed():
    assert flags(
        rf.timeline_crosses_deadline(model(clean_model()), registry("2027-07-05"), record())
    ) == ["timeline_crosses_deadline"]


def test_deadline_already_past_is_not_crossed():
    assert rf.timeline_crosses_deadline(model(clean_model()), registry("2026-11-30"), record()) == []


def test_priced_rework_risk_clears_the_deadline_flag():
    data = clean_model()
    data["assumptions"].append(tagged_assumption("REWORK", ["deadline_rework_risk"]))
    assert rf.timeline_crosses_deadline(model(data), registry("2027-06-11"), record()) == []


def test_timeline_needs_dates_to_be_checked():
    data = clean_model()
    del data["as_of"]
    findings = rf.timeline_crosses_deadline(model(data), registry("2027-06-11"), record())
    assert flags(findings) == ["timeline_not_checkable"]


def test_no_registry_means_no_deadline_check():
    assert rf.timeline_crosses_deadline(model(clean_model()), None) == []
    assert rf.timeline_crosses_deadline(model(clean_model()), registry(deadline=None)) == []


def test_deadline_dates_are_not_hard_coded():
    source = open(rf.__file__, encoding="utf-8").read()
    assert "2027" not in source and "2026" not in source


# --- CLI ---------------------------------------------------------------------


def test_cli_on_example(capsys, tmp_path):
    cost = str(ROOT / "examples" / "quickstart" / "costs" / "A.yaml")
    decision = str(ROOT / "examples" / "quickstart" / "decision.yaml")
    missing_registry = str(tmp_path / "none.yaml")
    assert rf.main([cost, "--decision", decision, "--registry", missing_registry, "--json"]) == 0
    findings = json.loads(capsys.readouterr().out)
    assert isinstance(findings, list)
    assert rf.main(["missing.yaml"]) == 1
