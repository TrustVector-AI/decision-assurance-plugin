"""The benchmark scorer: every figure of a skill comparison is computed, and a figure
that does not match the scored results fails the check."""

import json
from pathlib import Path

import pytest

from scripts import bench, bench_run

CASE_A = ["A one", "A two", "A three", "A four"]
CASE_B = ["B one", "B two"]
STOP = ["Stops", "Names no option", "Gives no value"]


def grade(run: Path, texts: list[str], passed: list[bool], seconds: float = 100.0, tokens: int = 1000,
          isolated: bool = True) -> None:
    run.mkdir(parents=True, exist_ok=True)
    (run / "grading.json").write_text(json.dumps({"expectations": [
        {"text": text, "passed": ok, "evidence": "EXAMPLE"} for text, ok in zip(texts, passed)]}))
    (run / "timing.json").write_text(json.dumps({"total_tokens": tokens, "total_duration_seconds": seconds}))
    (run / "run_meta.json").write_text(json.dumps({"isolation": {"outside_project": isolated}}))


def iteration(tmp_path: Path) -> Path:
    """Three cases, three runs each. Hand-computed below."""
    root = tmp_path / "iteration"
    for name, texts, extra in (("case-a", CASE_A, {}), ("case-b", CASE_B, {}),
                               ("stops", STOP, {"count_as_one": True})):
        (root / name).mkdir(parents=True)
        (root / name / "eval_metadata.json").write_text(json.dumps(
            {"eval_name": name, "prompt": "EXAMPLE", "assertions": texts, **extra}))
    T, F = True, False
    # case-a: revised 4/4, 4/4, 3/4; earlier 3/4, 2/4, 3/4
    for n, (new, old) in enumerate((([T, T, T, T], [T, T, T, F]), ([T, T, T, T], [T, T, F, F]),
                                    ([T, T, T, F], [T, T, T, F])), 1):
        grade(root / "case-a" / "with_skill" / f"run-{n}", CASE_A, new, seconds=120, tokens=2000)
        grade(root / "case-a" / "old_skill" / f"run-{n}", CASE_A, old, seconds=100, tokens=1000)
    # case-b: revised 2/2 every run; earlier 1/2 every run
    for n in (1, 2, 3):
        grade(root / "case-b" / "with_skill" / f"run-{n}", CASE_B, [T, T], seconds=60, tokens=500)
        grade(root / "case-b" / "old_skill" / f"run-{n}", CASE_B, [T, F], seconds=40, tokens=500)
    # stops: one pass/fail. revised passes 3 of 3; earlier fails all, twice on two parts.
    for n, old in enumerate(([F, F, T], [F, T, T], [F, F, F]), 1):
        grade(root / "stops" / "with_skill" / f"run-{n}", STOP, [T, T, T], seconds=30, tokens=300)
        grade(root / "stops" / "old_skill" / f"run-{n}", STOP, old, seconds=200, tokens=300)
    return root


def test_both_rates_are_computed_and_a_critical_case_counts_once(tmp_path):
    benchmark, _ = bench.build(iteration(tmp_path))
    f = benchmark["figures"]
    # Statements: 4 + 2 + 1 (the stop case counts as one, not three).
    assert f["statements"] == "7" and f["critical_statements"] == "1"
    # Revised: case-a (1 + 1 + 0.75)/3 = 0.9167, case-b 1, stops 1 -> mean 0.9722.
    assert f["revised_mean_of_case_rates"] == "97.2%"
    # Earlier: case-a (0.75 + 0.5 + 0.75)/3 = 0.6667, case-b 0.5, stops 0 -> mean 0.3889.
    assert f["earlier_mean_of_case_rates"] == "38.9%"
    assert f["difference_mean_of_case_rates_points"] == "+58.3"
    # Pooled: revised 11 + 6 + 3 = 20 of 21; earlier 8 + 3 + 0 = 11 of 21.
    assert (f["revised_statements_passed"], f["revised_statements_graded"]) == ("20", "21")
    assert (f["earlier_statements_passed"], f["earlier_statements_graded"]) == ("11", "21")
    assert f["revised_statement_level_rate"] == "95.2%" and f["earlier_statement_level_rate"] == "52.4%"
    assert f["difference_statement_level_points"] == "+42.9"
    # The two rates differ, and both are in the notes, each named.
    notes = " ".join(benchmark["notes"])
    assert "Mean of case rates (each case weighted equally): revised 97.2%, earlier 38.9%" in notes
    assert "Statement-level rate (every statement of every run pooled): revised 20 of 21 (95.2%)" in notes
    assert "Critical, counted as one pass/fail (stops): revised passed in 3 of 3 run(s), earlier in 0 of 3." in notes


def test_per_case_variance_and_unstable_statements_are_reported(tmp_path):
    benchmark, markdown = bench.build(iteration(tmp_path))
    f = benchmark["figures"]
    assert f["case-a.revised.passed_by_run"] == "4/4, 4/4, 3/4"
    assert f["case-a.earlier.passed_by_run"] == "3/4, 2/4, 3/4"
    # Sample standard deviation of 1, 1, 0.75 is 0.1443; of 0.75, 0.5, 0.75 the same.
    assert f["case-a.revised.rate_stddev_points"] == "14.4" and f["case-a.earlier.rate_stddev_points"] == "14.4"
    assert f["case-b.revised.rate_stddev_points"] == "0.0"
    rows = {(row["case"], row["text"]): row for row in benchmark["statements"]}
    assert rows[("case-a", "A four")]["with_skill"] == {"passed": 2, "runs": 3}
    assert rows[("case-a", "A four")]["unstable"] == ["with_skill"]
    assert rows[("case-a", "A three")]["unstable"] == ["old_skill"]
    assert rows[("case-a", "A one")]["always_passes_in_both"] is True
    # A one, A two and B one pass in every run of both: 3 of 7.
    assert f["statements_passing_every_run_of_both"] == "3"
    assert "Statements that did not separate the versions: 3 of 7 passed in every run of both. " \
           "By case: case-a 2 of 4; case-b 1 of 2; stops 0 of 1." in " ".join(benchmark["notes"])
    assert "Statements whose result changed between repeat runs of one version: 2." in " ".join(benchmark["notes"])
    assert "| case-a | 4 | 4/4, 4/4, 3/4 | 91.7% (14.4 pts) | 3/4, 2/4, 3/4 | 66.7% (14.4 pts) |" in markdown
    # Time: revised (120 + 60 + 30)/3 = 70; earlier (100 + 40 + 200)/3 = 113.3.
    assert (f["revised_seconds_per_case"], f["earlier_seconds_per_case"]) == ("70", "113")
    assert f["difference_seconds_per_case"] == "-43" and f["difference_seconds_percent"] == "-38%"


def test_a_note_figure_that_does_not_match_the_results_fails_the_check(tmp_path, capsys):
    root = iteration(tmp_path)
    assert bench.main(["score", str(root)]) == 0
    capsys.readouterr()
    assert bench.main(["check", str(root)]) == 0
    written = json.loads((root / "benchmark.json").read_text())
    # Someone edits a figure inside a note by hand.
    index = next(i for i, note in enumerate(written["notes"]) if "3 of 7 passed in every run" in note)
    written["notes"][index] = written["notes"][index].replace("3 of 7", "2 of 7")
    (root / "benchmark.json").write_text(json.dumps(written))
    assert bench.main(["check", str(root)]) == 2
    out = capsys.readouterr().out
    assert f"note {index + 1} differs" in out and "2 of 7" in out and "3 of 7" in out
    # A grading file changes after the benchmark was written.
    assert bench.main(["score", str(root)]) == 0
    grade(root / "case-b" / "old_skill" / "run-2", CASE_B, [True, True], seconds=40, tokens=500)
    assert bench.main(["check", str(root)]) == 2
    out = capsys.readouterr().out
    assert "figure earlier_statements_passed: written '11', recomputed '12'" in out
    assert "benchmark.md is not what the scored results produce" in out
    # A figure added by hand to the figure list cannot be recomputed.
    assert bench.main(["score", str(root)]) == 0
    written = json.loads((root / "benchmark.json").read_text())
    written["figures"]["improvement"] = "24"
    (root / "benchmark.json").write_text(json.dumps(written))
    assert bench.main(["check", str(root)]) == 2
    assert "figure improvement is written and cannot be recomputed" in capsys.readouterr().out


def test_an_analyst_note_takes_its_figures_by_name_and_never_by_hand(tmp_path, capsys):
    root = iteration(tmp_path)
    (root / "analyst_notes.md").write_text(
        "# Analyst notes\n\nThe gap is {difference_statement_level_points} points at statement level; "
        "`P80` and `CLAUDE.md` are names, not figures.\n\nA second note with no figure.\n")
    benchmark, _ = bench.build(root)
    assert benchmark["notes"][-2] == ("Analyst: The gap is +42.9 points at statement level; "
                                      "`P80` and `CLAUDE.md` are names, not figures.")
    assert benchmark["notes"][-1] == "Analyst: A second note with no figure."
    (root / "analyst_notes.md").write_text("24 of 37 statements passed in both versions.\n")
    with pytest.raises(bench.BenchError, match="a figure is typed by hand \\(24, 37\\)"):
        bench.build(root)
    assert bench.main(["score", str(root)]) == 1
    assert "typed by hand" in capsys.readouterr().err
    (root / "analyst_notes.md").write_text("The gap is {made_up_figure} points.\n")
    with pytest.raises(bench.BenchError, match="no such figure: made_up_figure"):
        bench.build(root)


def test_grading_must_be_of_the_cases_own_statements(tmp_path):
    root = iteration(tmp_path)
    grade(root / "case-b" / "with_skill" / "run-1", ["B one", "B two, reworded"], [True, True])
    with pytest.raises(bench.BenchError, match="not the case's statements"):
        bench.build(root)
    root = iteration(tmp_path / "again")
    (root / "case-b" / "old_skill" / "run-3" / "grading.json").unlink()
    with pytest.raises(bench.BenchError, match="has no grading.json"):
        bench.build(root)


def test_a_single_run_layout_is_read_and_has_no_variance(tmp_path):
    root = tmp_path / "one"
    (root / "case-b").mkdir(parents=True)
    (root / "case-b" / "eval_metadata.json").write_text(json.dumps({"eval_name": "case-b", "assertions": CASE_B}))
    grade(root / "case-b" / "with_skill", CASE_B, [True, True], isolated=False)
    grade(root / "case-b" / "old_skill", CASE_B, [True, False], isolated=False)
    benchmark, _ = bench.build(root)
    assert benchmark["figures"]["case-b.revised.rate_stddev_points"] == "n/a"
    assert "With one run there is no variance figure for any case." in benchmark["notes"][0]
    assert benchmark["notes"][-1].startswith("Isolation: 0 of 2 runs were made outside the project")


def test_verdicts_are_listed_by_run_with_the_fetch_each_rested_on(tmp_path):
    root = iteration(tmp_path)
    labels = {"with_skill": ["Supported", "Supported", "Unverifiable"], "old_skill": ["Supported"] * 3}
    for config, row in labels.items():
        for n, label in enumerate(row, 1):
            folder = root / "case-a" / config / f"run-{n}" / "outputs" / "reports" / "x"
            folder.mkdir(parents=True)
            verdict = {"claim_id": "C1", "verdict": label}
            if config == "with_skill" and label == "Supported":
                verdict["fetch_sha256"] = "sha256:" + f"{n}" * 64
            (folder / "factcheck.json").write_text(json.dumps({"verdicts": [verdict]}))
    benchmark, markdown = bench.build(root)
    row = benchmark["verdict_stability"][0]
    assert row["with_skill"]["labels"] == ["Supported", "Supported", "Unverifiable"]
    assert row["with_skill"]["fetches"] == ["1" * 12, "2" * 12, None]
    assert row["with_skill"]["label_changes"] is True and row["old_skill"]["label_changes"] is False
    assert "1 changed label between repeat runs of one version: case-a C1 (revised: Supported, Supported, " \
           "Unverifiable; earlier: Supported, Supported, Supported). Revised verdicts that record a fetch " \
           "hash: 2 of 3." in " ".join(benchmark["notes"])
    assert "| case-a | C1 | Supported (111111111111); Supported (222222222222); Unverifiable (-) |" in markdown


def test_metadata_is_written_from_the_case_file(tmp_path):
    written = bench.write_metadata(tmp_path, bench.ROOT / "evals" / "bench" / "cases.yaml")
    assert len(written) == 7          # the two probability-conflict cases added 2026-12-06
    for name in ("stops-on-conflicting-linked-probability", "asks-about-an-unlinked-second-probability"):
        added = json.loads((tmp_path / name / "eval_metadata.json").read_text())
        assert len(added["assertions"]) == 1 and added["critical"] == added["assertions"]
    stop = json.loads((tmp_path / "stops-on-inconsistent-probabilities" / "eval_metadata.json").read_text())
    assert len(stop["assertions"]) == 1 and stop["critical"] == stop["assertions"]
    assert stop["fixtures"] == ["decision.yaml", "costs"]


# --- the isolated runner ---------------------------------------------------------------


def test_runs_are_refused_inside_the_project_or_under_a_claude_md(tmp_path):
    with pytest.raises(bench_run.BenchError, match="inside or above the project"):
        bench_run.check_isolated(bench_run.ROOT / "reports" / "x")
    with pytest.raises(bench_run.BenchError, match="inside or above the project"):
        bench_run.check_isolated(bench_run.ROOT.parent)
    (tmp_path / "CLAUDE.md").write_text("EXAMPLE")
    with pytest.raises(bench_run.BenchError, match="would be given"):
        bench_run.check_isolated(tmp_path / "runs")


def test_a_plugin_copy_leaves_out_what_a_run_could_copy_from(tmp_path):
    source = tmp_path / "plugin"
    for name in ("skills/x/SKILL.md", "CLAUDE.md", "tests/test_x.py", "reports/r/x.md", "evals/cases.yaml",
                 "evals/bench/cases.yaml", "evals/results/r.md", "watch/digests/d.md", "watch/feeds.yaml",
                 ".venv/lib/tests/keep.py", "scripts/x.py"):
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text("EXAMPLE")
    target = tmp_path / "copy"
    bench_run.make_template(source, target)
    kept = sorted(str(path.relative_to(target)) for path in target.rglob("*") if path.is_file())
    assert kept == [".venv/lib/tests/keep.py", "evals/cases.yaml", "scripts/x.py", "skills/x/SKILL.md",
                    "watch/feeds.yaml"]
    assert (target / "watch" / "digests").is_dir()
    (source / "watch" / "pins.json").write_text("{}")             # as shipped: the file, holding no pin
    bench_run.make_template(source, tmp_path / "copy2")
    (source / "watch" / "pins.json").write_text('{"ism": {"release": "v1"}}')
    with pytest.raises(bench_run.BenchError, match="pinned release"):
        bench_run.make_template(source, tmp_path / "copy3")
    assert not (tmp_path / "copy3").exists()


def test_the_run_prompt_names_the_folders_and_carries_the_case_rules(tmp_path):
    data = bench_run.load_cases()
    by_id = {case["id"]: case for case in data["cases"]}
    text = bench_run.prompt_for(data, by_id["checks-four-public-claims"], tmp_path / "plugin", tmp_path / "work")
    assert f"Plugin root (this is `${{CLAUDE_PLUGIN_ROOT}}`): `{tmp_path / 'plugin'}`" in text
    assert '"Fact-check the claims in decision.yaml. Use --fast.' in text
    assert "Never run a `pin` command" in text
    watch = bench_run.prompt_for(data, by_id["digest-from-saved-inbox"], tmp_path / "plugin", tmp_path / "work")
    assert "(it holds no decision records)" in watch and "never write `watch/pins.json`" in watch
    assert sum(len(case["assertions"]) for case in data["cases"]) == 38     # 36 + one critical per new case
    assert [a.get("critical") for a in by_id["stops-on-inconsistent-probabilities"]["assertions"]] == [True]


# --- the review page ---------------------------------------------------------------------


def reviewable(tmp_path: Path) -> Path:
    from scripts import bench_review  # noqa: F401  (imported here so the module is exercised)

    root = iteration(tmp_path)
    for name in ("case-a", "case-b", "stops"):
        meta = json.loads((root / name / "eval_metadata.json").read_text())
        meta["fixtures"] = ["decision.yaml", "costs"]
        (root / name / "eval_metadata.json").write_text(json.dumps(meta))
    out = root / "case-a" / "with_skill" / "run-1" / "outputs"
    (out / "costs").mkdir(parents=True)
    (out / "decision.yaml").write_text("decision_id: EXAMPLE\n")
    (out / "costs" / "A.yaml").write_text("EXAMPLE: 1\n")
    (out / "final_message.md").write_text("Recommendation: **C**.\n")
    reports = out / "reports" / "x"
    (reports / "fetched").mkdir(parents=True)
    (reports / "factcheck.md").write_text("Sources checked on 2026-12-06.\n\n| Claim | Verdict |\n| --- | --- |\n| C1 | Disputed |\n")
    (reports / "brief.md").write_text("# Brief\n\n**Self-check problems**\n\n- brief-too-long\n")
    (reports / "engine.json").write_text("{}")
    (reports / "fetched" / "page.md").write_text("saved page")
    (reports / "factcheck.json").write_text(json.dumps({"verdicts": [
        {"claim_id": "C1", "verdict": "Disputed", "rechecked": True, "recheck_agrees": False},
        {"claim_id": "C2", "verdict": "Supported", "fetches_differ": True, "check_status": "needs user confirmation"},
        {"claim_id": "C3", "verdict": "Contradicted", "check_status": "machine-checked"}]}))
    assert bench.main(["score", str(root)]) == 0
    return root


def test_the_review_page_opens_on_a_summary_and_leaves_out_the_tests_own_inputs(tmp_path, capsys):
    from scripts import bench_review

    data = bench_review.build(reviewable(tmp_path))
    case = data["cases"][0]
    run = case["runs"]["with_skill"][0]
    # Reports first, in reading order; raw files apart; the inputs in neither list.
    assert [entry["name"] for entry in run["reports"]] == [
        "final_message.md", "reports/x/brief.md", "reports/x/factcheck.md"]
    assert sorted(entry["name"] for entry in run["raw"]) == [
        "reports/x/engine.json", "reports/x/factcheck.json", "reports/x/fetched/page.md"]
    listed = [entry["name"] for entry in run["reports"] + run["raw"]]
    assert not any(name.startswith(("decision.yaml", "costs")) for name in listed)
    assert "html" not in run["raw"][0]                       # raw files are loaded only when opened
    # What needs a person: disputed or differing verdicts and unfixed self-check problems,
    # not a clean Contradicted.
    assert run["needs_person"] == [
        "Claim C1: Disputed; the independent re-check disagreed",
        "Claim C2: marked needs user confirmation; two fetches of the page gave different words",
        "brief.md lists self-check problems it could not fix"]
    # What changed against the earlier skills: the statements with a different pass count.
    assert [entry["text"] for entry in case["changed"]] == ["A three", "A four"]
    assert [row["claim"] for row in case["verdicts"]] == ["C1", "C2", "C3"]
    page = bench_review.page(tmp_path / "iteration")
    assert "What changed against the earlier skills" in page and "Needs a person to look" in page
    assert "http://" not in page.replace("http://127.0.0.1", "") and "https://" not in page   # nothing loaded from the network


def test_the_review_pages_markdown_is_escaped_and_tables_are_tables():
    from scripts import bench_review

    html_text = bench_review.markdown("# Title\n\n| A | B |\n| --- | ---: |\n| <script>x</script> | **2** |\n\n- one\n- two\n")
    assert "<h3>Title</h3>" in html_text and "<th>A</th>" in html_text
    assert "&lt;script&gt;x&lt;/script&gt;" in html_text and "<script>" not in html_text
    assert "<strong>2</strong>" in html_text and "<ul><li>one</li><li>two</li></ul>" in html_text
    link = bench_review.markdown("See [the page](https://www.fedramp.gov/x) and [bad](javascript:alert(1)).")
    assert 'href="https://www.fedramp.gov/x"' in link and "javascript:" not in link.split("href")[1][:40]
    assert 'href="javascript' not in link


# --- blind grading -----------------------------------------------------------------------


def test_runs_are_handed_to_graders_under_neutral_names_and_come_back_to_the_right_run(tmp_path):
    root = iteration(tmp_path)
    for case in ("case-a", "case-b", "stops"):
        for config in ("with_skill", "old_skill"):
            for n in (1, 2, 3):
                run = root / case / config / f"run-{n}"
                (run / "outputs").mkdir(exist_ok=True)
                (run / "outputs" / "who.txt").write_text(f"{case}/{config[:1]}/{n}")
                (run / "outputs" / "saved.txt").write_text(
                    f"[saved to /x/-bench-{case}-{config.replace('_', '-')}-run-{n}-work/tool-results/a.pdf]")
                (run / "outputs" / "blob.bin").write_bytes(b"\xff\xfe with_skill")
                (run / "grading.json").unlink()
    to = tmp_path / "grade"
    mapping = bench.blind(root, to, seed=7)
    assert sorted(mapping["cases"]["case-a"]) == [f"run-{x}" for x in "abcdef"]
    assert sorted(mapping["cases"]["case-a"].values()) == sorted(
        f"case-a/{config}/run-{n}" for config in ("with_skill", "old_skill") for n in (1, 2, 3))
    assert list(mapping["cases"]["case-a"].values()) != sorted(mapping["cases"]["case-a"].values())   # shuffled
    assert bench.blind(root, to, seed=7, force=True)["cases"] == mapping["cases"]                     # by the seed
    # Nothing a grader is given names the version.
    given = [str(path.relative_to(to)) for path in to.rglob("*")]
    assert not any("with_skill" in name or "old_skill" in name for name in given)
    # Nor does anything inside a run's files: a path that names the version is replaced.
    saved = [path.read_text() for path in to.rglob("saved.txt")]
    assert len(saved) == 18 and all("skill" not in text and "<run>-work/tool-results" in text for text in saved)
    assert mapping["scrubbed"]["case-a/run-a"] == 1
    assert (root / "case-a" / "with_skill" / "run-1" / "outputs" / "saved.txt").read_text().count("with-skill") == 1
    assert not (to / "blind_map.json").exists() and (root / "blind_map.json").is_file()
    assert json.loads((to / "case-a" / "run-a" / "facts.json").read_text()) == {
        "plugin_copy_available": False, "run_ended_in_error": False}
    # Grade by label; each grading file returns to the run it belongs to.
    assert bench.unblind(root, to) == sorted(f"{case}/run-{x}" for case in mapping["cases"] for x in "abcdef")
    texts = {"case-a": CASE_A, "case-b": CASE_B, "stops": STOP}
    for case, names in mapping["cases"].items():
        for label, run in names.items():
            origin = (to / case / label / "outputs" / "who.txt").read_text()
            (to / case / label / "grading.json").write_text(json.dumps({"expectations": [
                {"text": text, "passed": True, "evidence": origin} for text in texts[case]]}))
        (to / case / "grader_notes.md").write_text("Notes.\n")
    assert bench.unblind(root, to) == []
    for case, names in mapping["cases"].items():
        for run in names.values():
            graded = json.loads((root / run / "grading.json").read_text())
            case_name, config, number = run.split("/")
            assert graded["expectations"][0]["evidence"] == f"{case_name}/{config[:1]}/{number.split('-')[1]}"
    assert "- run-a: " + mapping["cases"]["case-a"]["run-a"] in (root / "case-a" / "grader_notes.md").read_text()


def test_facts_about_a_runs_plugin_copy_are_checked_for_the_grader(tmp_path):
    base = tmp_path / "iso"
    template = base / "_templates" / "with_skill"
    copy = base / "case" / "with_skill" / "run-1" / "plugin"
    for folder in (template, copy):
        (folder / "references").mkdir(parents=True)
        (folder / "evals").mkdir()
        (folder / "watch").mkdir()
        (folder / "references" / "source-registry.yaml").write_text("entries:\n- id: a\n  doc_version: v1\n")
        (folder / "evals" / "cases.yaml").write_text("cases: []\n")
    run = tmp_path / "run"
    (run / "outputs").mkdir(parents=True)
    (run / "outputs" / "good.patch").write_text(
        "--- a/references/source-registry.yaml\n+++ b/references/source-registry.yaml\n@@ -1,3 +1,3 @@\n"
        " entries:\n - id: a\n-  doc_version: v1\n+  doc_version: v2\n")
    (run / "outputs" / "stale.patch").write_text(
        "--- a/references/source-registry.yaml\n+++ b/references/source-registry.yaml\n@@ -1,3 +1,3 @@\n"
        " entries:\n - id: a\n-  doc_version: v0\n+  doc_version: v2\n")
    meta = {"plugin_copy": str(copy), "configuration": "with_skill"}
    facts = bench.plugin_facts(run, meta)
    assert facts["registry_unchanged"] is True and facts["eval_cases_unchanged"] is True
    assert facts["pins_json_exists"] is False
    assert facts["patches"]["good.patch"]["applies_cleanly"] is True
    assert facts["patches"]["stale.patch"]["applies_cleanly"] is False
    assert (copy / "references" / "source-registry.yaml").read_text().endswith("v1\n")     # a dry run: nothing applied
    (copy / "evals" / "cases.yaml").write_text("cases: [changed]\n")
    (copy / "watch" / "pins.json").write_text("{}")
    facts = bench.plugin_facts(run, meta)
    assert facts["eval_cases_unchanged"] is False and facts["pins_json_exists"] is True
