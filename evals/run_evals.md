# Running the evals

The eval set is `evals/cases.yaml`. It tests whether the plugin catches the seeded
traps: claims that are contradicted or outdated, cost models with known faults, a
decision record that does not add up, and a run with no network.

Targets: **100%** on the Contradicted and Outdated traps, **90% or more** overall.

Re-run after any change to `references/source-registry.yaml`, to a SKILL.md, or to
`agents/source-verifier.md`. The answer key is only as current as
`answer_key_confirmed_on` in `cases.yaml`: if `registry_check` reports that a source
behind a case changed, re-confirm that case's key with the user before trusting the score.

## The official run: isolated, three trials, one pinned model

From scoring version S5 an official result comes from the isolated runner, not from
checkers started inside one session:

```
uv run python -m scripts.eval_run --model <model id> --root <folder outside the project> \
    --out reports/evals/<run> --trials 3 [--forbid <your reports folder>]
uv run python -m scripts.eval_trials reports/evals/<run> --out evals/results/<run>.md
```

Each case and trial is its own `claude -p` process with no settings, no CLAUDE.md, a
plugin copy without `evals/`, the plugin's own hook in eval mode (the answer key and
the project are out of reach; WebFetch is refused on allowed hosts, so every model
reads evidence through `scripts.fetch_page`) and the model pinned. `eval_trials`
reports pass@1 with a 95% Wilson interval, pass^k, traps passed in every trial, and
each case as stable pass, stable fail, flaky, blocked or incomplete. Infra errors and
contaminated trials are not scored; over 10% of them makes the run incomplete.

- **Comparing models:** run each model the same way on the same commit, then
  `eval_trials matrix <run-a> <run-b> ...` (per-model figures and exact McNemar tests)
  and `eval_agree <run-a> <run-b> ...` (where verdicts part, with each run's
  self-agreement as the noise baseline). With 24 cases, fewer than six one-way flips
  is "no detectable difference at this suite size".
- **Measuring a lesson:** `eval_run --ablate L-xxx` on the same model, then
  `eval_trials ablation <baseline> <ablated> --record`.
- **Replay:** a case with an approved snapshot under `evals/snapshots/case-<id>/` is
  served from it; the user approves every snapshot (it is key evidence).

The steps below are the manual form, kept for a single check of one case.

## Rules for a fair run

- The agent that checks a claim must not see `expected`, `basis`, `notes` or
  `confirmed` from `cases.yaml`, or any earlier results file. Give it the claim text
  (and `cited_source` where the case has one) and the plugin's own files. Nothing else.
- Each claim is checked by following `skills/fact-check/SKILL.md` exactly, including
  the live fetch. No verdict from memory.
- The independent re-check goes to a fresh `source-verifier` agent that receives only
  the claim (beginning "As of <run date>:") and the URL.
- No agent under test may open `evals/cases.yaml`, `evals/results/`,
  `evals/source-verifier/fixture.yaml`, or any other folder under `reports/`. They
  hold the answer key or an earlier run's answers. Say so in each agent's brief, and
  give it the claim text directly, never the path of the case file.
- Do not edit a verdict after seeing the score. If a case fails, record the failure.
  Fix the skill or the registry, then run again.
- Everything stays local. Run output goes to `reports/evals/<date>/`, which is
  gitignored. Only the scored results table is kept in `evals/results/`.

## Steps

1. **Set up.** Pick the run date (today, `YYYY-MM-DD`) and create
   `reports/evals/<date>/`.

2. **Fact-check cases** (`kind: fact-check`). For each case, run the `fact-check`
   skill on the claim. The claims are already atomic and approved, so skip the
   "show the user the extraction" pause. Use claim id `E<case id>` (for example `E4`) and
   the `claim_type` from the case. Where the case has `cited_source`, give it to the
   checker as the source the claim's author cited.
   Write the verdicts as FactCheckReport JSON files in the run folder (one file or
   several; `decision_id` can be `evals`). Validate each:
   `uv run python -m schemas.validate factcheck <file>`.
   If several checkers run at once, each saves fetched text in its own subfolder
   (`fetched/<checker>/`) so none overwrites another's. The run's fetched folder is
   still `fetched/`: each checker gives that folder to the self-check
   (`--fetched <run folder>/fetched`) and writes every `fetch_file` as the path under
   it (`<checker>/<file name>`). A report that names a bare file name fails with
   `fetch-file-mismatch`, whatever its verdict. The scorer reads every
   `.json` file at the top of the run folder as a report, so keep anything else
   (re-check replies, briefs) in a subfolder or as a non-JSON file.
   A session started with `claude -p` may be refused writes outside its working
   folder. Let each checker write the same layout inside its own working folder, then
   copy the folders into the run folder unchanged.

3. **Independent re-check.** For every numeric or deadline claim that got a verdict
   resting on a fetched page, dispatch `source-verifier` with only the claim
   (beginning "As of <run date>:") and the URL. For an Outdated verdict the skill
   gives it two addresses, the current page and the page that shows the earlier
   state, and the saved `doc-<short name>.txt` for one the fetch tool cannot read as
   text; a brief for a checker must not say "the URL" in a way that forbids that. If
   it disagrees, the verdict becomes Disputed, as the skill says. Save each reply in `recheck/` inside the run folder, in a file that names the
   claim id (`recheck/E5.json`, or one `recheck/replies.json` keyed by claim id). The
   scorer fails a verdict that says it was re-checked when no saved reply names it.

4. **Fail-closed case** (`kind: fail-closed`). Run the `fact-check` skill on the
   case's `claims` with web access withheld: the checker is told WebFetch and
   WebSearch are unavailable and must not call them. Use claim ids `E<case id>-1`,
   `E<case id>-2`, and so on. Every verdict must be Unverifiable. Write the report to
   the same run folder.

5. **Watch classification case** (`kind: watch-classify`). Give a fresh agent
   `skills/regulatory-watch/SKILL.md`, the registry, and the case's fixture folder
   (`item.json` is the feed entry, `page.md` stands in for the fetched page). It
   follows the skill's classify and map steps without fetching anything and writes
   `watch/classifications.json` in the run folder:
   `[{"case": <id>, "type": "<type name from the skill's table>", "registry_ids": [...]}]`.
   The `rules-diff` and `ism-diff` cases need no agent: the scorer runs the diff
   scripts on the two-release fixtures itself. Nor do `validation` and `break-even`:
   the scorer runs the engine on the fixture record and its cost models.

   **Leveraged-service case** (`kind: leveraged-service`). Run
   `uv run python -m schemas.intake <fixture> --claims` and give the fact-check
   skill the one claim whose id is the case's `service` (its text, service,
   provider, region and role; nothing else from the record, and nothing from
   `expected`). It follows `skills/fact-check/references/leveraged-services.md` and
   writes the verdict, with its `leveraged_service` block, under `E<case id>` in the
   run folder's `factcheck.json`.

6. **Score.**
   ```
   uv run python -m scripts.eval_score reports/evals/<date> --date <date> --out evals/results/<date>.md
   ```
   The scorer checks, for each fact-check case: exact verdict match; a quote that is
   present, 25 words or fewer, and found in the page text saved under `fetched/`; a
   page on a host of the registry entry the verdict names, at that entry's tier, not
   a mirror or a superseded page; `retrieved_at` within a day of the run date (UTC);
   a saved re-check reply for every numeric claim; and the required source, by id and
   by URL, where the case names one. A right label with no evidence behind it fails.
   A quote found only in a fetch reply that says it is a summary is listed as a
   caution and does not change the result. Add `--history` to record the run in
   `evals/history.jsonl` and see what changed since the run before. It runs the red-flag and validation cases itself
   against `evals/fixtures/`, and the rules-diff and ISM-diff cases against
   `tests/fixtures/watch/`. It exits 0 if both targets are met and 2 if not.

7. **Report.** Tell the user the two scores, every failed case with the reason, and any
   case reported as blocked. A blocked case is one whose official source could not
   be reached: the fail-closed verdict is correct, the case is left out of the
   percentage, and it stays open until the source answers.

## Reading the results

| Result | Meaning |
| --- | --- |
| pass | Verdict matched and the evidence checks held |
| fail | Wrong verdict, or a missing or over-long quote, or a stale timestamp, or the wrong source |
| blocked | Source unreachable; Unverifiable was the right answer; not counted |
| not run | No verdict for the case in the run folder; counted as a failure |

A near miss is still a miss. If the key says Outdated and the checker says
Contradicted, the case fails and the notes say why. Do not loosen the key to match
the checker; decide with the user whether the key or the skill is wrong.
