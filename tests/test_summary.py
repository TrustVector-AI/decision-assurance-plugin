"""The one-page /assure summary: assembled from the reports, never from new facts."""

import copy
import json
from pathlib import Path

import pytest
import yaml

from schemas.loader import load_cost_model, load_yaml
from schemas.registry import load_registry
from scripts import decision_tree as dt
from scripts import red_flags as rf
from scripts import summary

ROOT = Path(__file__).resolve().parent.parent
RECORD = ROOT / "examples" / "kestrel" / "decision.yaml"
PROGRAM = RECORD.parent / "costs" / "program.yaml"


def verdict(claim_id: str, label: str, status: str, **extra) -> dict:
    base = {"claim_id": claim_id, "verdict": label, "rationale": "EXAMPLE rationale",
            "check_status": status}
    if label in ("Supported", "Partially supported", "Contradicted", "Outdated"):
        base.update(
            tier="T3", source_id="fedramp-notices", url="https://fedramp.gov/notices/0002",
            quote="EXAMPLE quote of fewer than twenty-five words",
            source_version="EXAMPLE version label", retrieved_at="2026-12-05T10:00:00Z",
        )
    base.update(extra)
    return base


def factcheck(verdicts: list[dict]) -> dict:
    return {"decision_id": "example-build-vs-buy", "as_of": "2026-12-05",
            "sources_checked_on": "2026-12-05", "verdicts": verdicts}


@pytest.fixture
def folder(tmp_path):
    target = tmp_path / "reports" / "example-build-vs-buy"
    dt.write_reports(dt.run(RECORD), target)
    return target


def write_factcheck(folder: Path, verdicts: list[dict]) -> None:
    (folder / "factcheck.json").write_text(json.dumps(factcheck(verdicts)))


# --- unanchored lines -------------------------------------------------------------


def test_example_has_no_unanchored_lines():
    assert summary.unanchored_lines(load_cost_model(PROGRAM), load_registry()) == []


def program_with(tmp_path, change) -> Path:
    data = load_yaml(PROGRAM)
    change(data)
    path = tmp_path / "program.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def reasons(path: Path) -> dict[str, str]:
    found = summary.unanchored_lines(load_cost_model(path), load_registry())
    return {item["line"]: item["reason"] for item in found}


def test_vendor_price_without_a_quote_is_unanchored(tmp_path):
    def change(data):
        for line in data["lines"]:
            if line["id"] == "PLAT":
                del line["quotes"]

    assert reasons(program_with(tmp_path, change)) == {
        "PLAT": "vendor price (EXAMPLE Platform Vendor) with no written quote"
    }


def test_assumption_with_a_placeholder_owner_is_unanchored(tmp_path):
    def change(data):
        for assumption in data["assumptions"]:
            if assumption["id"] == "P-HOSTING":
                assumption["owner"] = "TBD"
                assumption["who_can_confirm"] = "unknown"

    found = summary.unanchored_lines(
        load_cost_model(program_with(tmp_path, change)), load_registry()
    )
    assert [(i["line"], i["reason"]) for i in found] == [
        ("HOST", "assumption P-HOSTING has no owner"),
        ("HOST", "assumption P-HOSTING has no who can confirm"),
    ]


def test_anchor_missing_from_the_registry_is_unanchored(tmp_path):
    def change(data):
        data["lines"][0]["anchor"] = "some-vendor-blog"

    assert reasons(program_with(tmp_path, change)) == {
        "RD": "anchor 'some-vendor-blog' is not in the source registry"
    }


def test_t5_anchor_is_unanchored():
    registry = load_registry()
    entry = registry.entries[0].model_copy(update={"id": "vendor-blog", "tier": "T5"})
    registry = registry.model_copy(update={"entries": [*registry.entries, entry]})
    model = load_cost_model(PROGRAM)
    lines = [model.lines[0].model_copy(update={"anchor": "vendor-blog"}), *model.lines[1:]]
    found = summary.unanchored_lines(model.model_copy(update={"lines": lines}), registry)
    assert found == [
        {"model": "program", "line": "RD", "reason": "anchor 'vendor-blog' is an industry (T5) source"}
    ]


def test_placeholder_discount_rate_owner_is_unanchored(tmp_path):
    def change(data):
        data["assumptions"][0]["basis"] = "n/a"

    assert reasons(program_with(tmp_path, change)) == {
        "discount rate": "assumption P-DR has no basis"
    }


# --- collecting -----------------------------------------------------------------


def test_cost_model_paths_are_distinct_and_ordered():
    from schemas.loader import load_decision_record

    paths = summary.cost_model_paths(load_decision_record(RECORD), RECORD)
    assert [p.name for p in paths] == ["program.yaml", "defer.yaml"]


def test_collect_needs_the_engine_output_first(tmp_path):
    with pytest.raises(FileNotFoundError, match="run scripts.decision_tree"):
        summary.collect(RECORD, tmp_path)


def test_collect_rejects_another_decisions_output(folder):
    data = json.loads((folder / "decision.json").read_text())
    data["decision_id"] = "something-else"
    (folder / "decision.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="not 'example-build-vs-buy'"):
        summary.collect(RECORD, folder)


def test_collect_sorts_verdicts_into_failed_unverifiable_and_log(folder):
    write_factcheck(folder, [
        verdict("C1", "Contradicted", "machine-checked"),
        verdict("C2", "Unverifiable", "needs user confirmation"),
    ])
    data = summary.collect(RECORD, folder, load_registry())
    assert [(i["claim"], i["verdict"]) for i in data["failed_claims"]] == [("C1", "Contradicted")]
    assert data["failed_claims"][0]["text"].startswith("EXAMPLE claim")
    assert [i["claim"] for i in data["unverifiable_claims"]] == ["C2"]
    assert data["verification_log"] == {
        "machine-checked": ["C1"],
        "needs user confirmation": ["C2"],
        "assumption": ["A1", "U1"],
    }
    assert data["claims_not_checked"] == []
    assert data["sources_checked_on"] == "2026-12-05"
    assert data["recommended"]["p50"] == "D"
    assert data["runner_up_row"]["option"] == "B"
    assert [q["uncertainty"] for q in data["questions"]] == ["U1"]


def test_do_nothing_model_raises_no_red_flags(folder):
    data = summary.collect(RECORD, folder, load_registry())
    assert {item["model"] for item in data["red_flags"]} == {"program"}
    # The overspend flag, then the integrity flags: each scenario that stops at the
    # gate is charged the whole reserve. The same list the cost report gives.
    assert [item["flag"] for item in data["red_flags"]] == [
        "revenue_before_authorization",
        "contingency_charged_in_full_at_stop_gate",
        "contingency_charged_in_full_at_stop_gate",
        "contingency_charged_in_full_at_stop_gate",
        "price_basis_unstated",                # program.yaml states no price year or rate basis
        "deadline_cleared_by_assumption",      # self-hosted options: authorization in month 16
        "deadline_cleared_by_assumption",      # the managed platform: month 10, one deadline fewer
    ]
    program = load_cost_model(RECORD.parent / "costs" / "program.yaml")
    assert [item["flag"] for item in data["red_flags"]] == [
        item["flag"] for item in rf.run_with_integrity(program, None, load_registry())]
    assert rf.run_all(load_cost_model(RECORD.parent / "costs" / "defer.yaml")) == []


# --- rendering --------------------------------------------------------------------


def test_summary_without_a_fact_check_says_so(folder):
    text = summary.render(summary.collect(RECORD, folder, load_registry()))
    assert "Sources not checked: no fact-check report was found for this run." in text
    assert "- Fact check not run. No claim in this record has been verified." in text
    assert "- not checked: 2 (C1, C2)" in text
    assert "FAST RUN" not in text


def test_summary_sections_and_content(folder):
    write_factcheck(folder, [
        verdict("C1", "Outdated", "machine-checked"),
        verdict("C2", "Disputed", "needs user confirmation", rechecked=True, recheck_agrees=False),
    ])
    text = summary.render(summary.collect(RECORD, folder, load_registry()))
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Recommendation", "## Ask first", "## Claims that failed",
        "## Unanchored cost lines", "## Red flags", "## Verification log",
    ]
    assert text.splitlines()[2].startswith("Sources checked on 2026-12-05. Decision `example-build-vs-buy`")
    assert "**D: EXAMPLE: do not pursue now; revisit at the next gate.** Expected value 0 at P50 cost" in text
    assert "Best option that spends (B): cost 9,296,883 (P50) to 9,506,916 (P80), peak 8.7 FTE" in text
    assert "Downside: 65% chance of NPV -2,544,752." in text
    assert "Changes to C if U1 reaches p = 0.51 (assumed now: 0.35)." in text
    assert "1. **U1** " in text and "Ask EXAMPLE agency contracting officer" in text
    assert "- **C1 Outdated**: EXAMPLE claim" in text
    assert "- **C2 Disputed**: EXAMPLE claim" in text
    assert "- None. Every line has a registry anchor or an owned assumption." in text
    assert "- `program` **revenue_before_authorization**:" in text
    assert "- machine-checked: 1 (C1)" in text
    assert "- needs user confirmation: 1 (C2)" in text
    assert "- assumption: 2 (A1, U1)" in text


def test_fast_banner(folder):
    text = summary.render(summary.collect(RECORD, folder, load_registry(), fast=True))
    assert text.splitlines()[2] == summary.FAST_BANNER
    # Code review 0.4: Monte Carlo runs only when asked for, so a fast run did not "skip" it.
    assert "the independent re-check was skipped, and no Monte Carlo was run." in summary.FAST_BANNER


def test_summary_stays_on_one_page_when_everything_goes_wrong(folder):
    data = summary.collect(RECORD, folder, load_registry())
    data = copy.deepcopy(data)
    data["fast"] = True
    data["failed_claims"] = [
        {"claim": f"C{i}", "verdict": "Contradicted", "text": "x " * 200,
         "source": "fedramp-notices", "source_version": "v " * 50}
        for i in range(30)
    ]
    data["factcheck_present"] = True
    data["unverifiable_claims"] = [{"claim": f"X{i}"} for i in range(5)]
    data["unanchored"] = [{"model": "m", "line": f"L{i}", "reason": "r " * 100} for i in range(40)]
    data["red_flags"] = [{"model": "m", "flag": f"f{i}", "evidence": "e " * 200, "fix": ""} for i in range(40)]
    data["verification_log"]["machine-checked"] = [f"C{i}" for i in range(100)]
    text = summary.render(data)
    lines = text.splitlines()
    assert len(lines) <= summary.MAX_LINES
    assert max(len(line) for line in lines) < 400
    assert "- …and 24 more in `factcheck.md`." in text
    assert "- …and 35 more in `cost-roi.md`." in text
    assert "- …and 34 more in `cost-roi.md`." in text
    assert "+88 more" in text


def test_unstable_recommendation_is_stated(folder):
    data = summary.collect(RECORD, folder, load_registry())
    data["recommended"] = {"p50": "D", "p80": "B", "stable": False, "ev_p50": 0.0, "ev_p80": 5.0}
    assert "**No stable answer.** D is best at P50 cost (EV 0); B is best at P80 cost (EV 5)." in (
        summary.render(data)
    )


# --- CLI --------------------------------------------------------------------------


def test_cli_writes_summary(folder, capsys):
    assert summary.main([str(RECORD), str(folder), "--fast"]) == 0
    assert "summary.md" in capsys.readouterr().out
    assert "FAST RUN" in (folder / "summary.md").read_text()


def test_cli_unanchored_and_errors(tmp_path, capsys):
    assert summary.main([str(RECORD), "--unanchored"]) == 0
    assert "0 unanchored line(s)" in capsys.readouterr().out
    assert summary.main([str(RECORD), str(tmp_path)]) == 1
    assert "run scripts.decision_tree" in capsys.readouterr().err
