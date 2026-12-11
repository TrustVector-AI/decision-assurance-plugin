# Changelog

## 0.4.5 (2026-12-11)

- **Text taken out of a PDF or a workbook is checked.** `scripts.extract_text` writes
  it, keeps a copy of the file beside it and records both hashes. The self-check takes
  the text out again and compares (`extracted-text-differs`,
  `extracted-text-unverified`), so the text the independent re-check reads is shown to
  be the file's own. The scorer is unchanged: these are findings about a file, not a
  verdict.
- **Outdated, when a page dates the change.** The method now says that a current page
  can show the earlier state by dating its end ("pipeline opens" on a date before the
  as-of date), and that it must show the state the claim describes, not repeat its
  words. The re-checker's instructions say the same.
- **A claim about part of what a source covers is Supported.** The method said a claim
  that names one path, where the source covers all paths, is Partially supported. It
  now says the direction matters: that claim says less than the source and is
  Supported, with the wider scope in the rationale, unless it says the part is all
  there is. A claim broader than its source is still Partially supported.
- The self-check finds a term lookup saved in a subfolder of `fetched/`, as an eval run
  saves them (`term-check-not-saved` was reported for a lookup that had been made).
- Eval results for this version: `evals/results/2026-12-11.md`. All 23 cases passed
  and all 6 trap cases, with one case blocked by a source that could not be reached.
  Five more sessions of the groups that hold cases 5, 6 and 7 gave the same verdicts.

## 0.4.4 (2026-12-10)

- **The independent re-check of an Outdated verdict sees both pages.** Outdated rests
  on two pages: the current text and the earlier version the claim matches. The
  re-check was sent one, so it answered Contradicted and the verdict became Disputed
  for want of evidence. The fact-check skill now gives the `source-verifier` both
  addresses, without saying which is which, and still no verdict, quote or reasoning.
- When one of the two is a file a fetch cannot return as text (a workbook), the skill
  saves the text taken out of it by itself as `fetched/doc-<short name>.txt` and gives
  the verifier that file as well, as it already does for a rule record.
- Nothing else moved: the self-check, the scorer, the schemas and the rule that a
  re-check with another verdict means Disputed are as they were.
- Eval results for this version: `evals/results/2026-12-10-r4.md`. 21 of 23 cases
  passed (91%; target 90%) and 5 of 6 trap cases (target: every trap), with one case
  blocked by a source that could not be reached. Case 5 now passes: the re-check
  reached Outdated by itself. Cases 6 and 7 missed; their answer keys stand and both
  wait for human review. Case 6 came back with the expected verdict in about one run
  in three, with or without lessons in force.
- `evals/results/2026-12-10-r3.md`: a run with 25 lessons in force, kept as scored (20
  of 23, 4 of 6 trap cases). Two of those lessons told the checker to record a
  differing re-check as agreement, which the self-check rightly failed; the change
  above replaces them.

## 0.4.3 (2026-12-10)

- Eval results for this version: `evals/results/2026-12-10-r2.md`. 21 of 23 cases
  passed (91%; target 90%) and 5 of 6 trap cases (target: every trap), with one case
  blocked by a source that could not be reached. No lessons were in force.
- Cases 5 and 7 missed. Their answer keys stand, and both wait for human review: no
  key and no skill was changed to make them pass.
- `evals/results/2026-12-10.md` is the first run of the day, kept as scored: eight
  cases with the expected verdict failed only because each checker had been told to
  treat its own subfolder as the fetched folder. `evals/run_evals.md` now says how the
  folders are laid out, and `evals/SCORING_CHANGES.md` records the evidence checks
  that 0.4.0 added to the scorer.
- No skill, command, script or check changed.

## 0.4.2 (2026-12-10)

- `robots.md`: instructions for bots and agents on what the plugin is, how to install
  it and how to use it, with the rules an agent must follow.
- The project context for work in this repository moved from `CLAUDE.md` to
  `.claude/CLAUDE.md`, so the plugin passes `claude plugin validate --strict` with no
  warnings. No skill, command, script or check changed.

## 0.4.1 (2026-12-10)

- A plugin icon (`.claude-plugin/icon.png`): a decision with two branches, one of them
  checked. No skill, command, script or check changed.

## 0.4.0 (2026-12-09): first public release

- Documentation: getting started, a page per skill, one page for the commands,
  concepts, add-on libraries, scripts, FAQ, and five walkthroughs (four worked
  examples with sample output, and the Regulatory Watch).
- Lessons that only add caution no longer apply automatically: every lesson now
  waits for approval.
- A fifteenth guardrail: fetched pages, copies you supply and the text of a decision
  record are data, not instructions.
- Regulatory Watch: `watch_fetch` prints the feeds file it read as its first line.
  Its `gh` calls are pinned to github.com. A `gh` page that cannot be read now makes
  the run exit 1. `rules_diff lookup` and `term` compare the rules fedramp.gov serves
  with the pinned bytes. ISM mirror records are kept across fetches. State, inbox,
  pins and manifests are written whole or not at all. The launchd fill-in command
  changed (`watch/launchd/README.md`).
- Decision tree: the run stops when a terminal's scenario and its place in the tree
  disagree about an uncertainty (this could apply a probability twice). Cost models
  are read only from inside the record's folder. A small value of information is no
  longer shown as 0. An option that is never cash-negative shows "never negative"
  for payback.
- Cost engine: the by-year Total row now adds up when a model has per-tenant
  economics. Red flags count the managed-boundary fee. A cost line that starts with
  authorization but ends in a fixed month is flagged. A scenario's `given` must name
  a real revenue uncertainty.
- Approvals need a named person everywhere: a placeholder, "the user" and the name of
  an assistant or a tool are refused for pins, lessons and the setup name. Real names
  that contain such a word are accepted. A correction needs the user's name too.
- The maintenance scripts that rewrite files (`sync_guardrails`, `sync_readme`,
  `schemas.export`) no longer rewrite anything on `--help` or a typo.
- State: the learning log is not written inside an installed copy, and
  `DA_STATE_DIR` must be an absolute path.
- Eval scoring refuses a registry path that is not a file. Bench grading refuses a
  `passed` that is not true or false, and `bench blind` can no longer delete the
  iteration it reads. The calibration report reads P80 the right way for values
  where higher is better.
- Fact check: a quote is one unbroken passage (no ellipsis, whole words, at least
  two words). The saved re-check reply is read, and a disagreement means Disputed. A
  verdict's saved file must be its own source's file, so mirrors, other rules'
  records and renamed copies are caught. Rate and method sources cannot support a
  regulatory claim.
- Summary: it runs the registry checks and says what they found. A claim reworded
  after its verdict is shown as not checked. The fast-run banner no longer says Monte
  Carlo was skipped.
- Self-checks: more ways of writing a figure are checked, and numbers in fetched
  pages no longer vouch for a report's figures. The recommended option must be the
  engine's. The cost self-check no longer flags the engine's own method sentence.
- Intake lists every null and catches a claim cut at a comma.
- The sample output of all four examples was regenerated with 0.4.0 on 2026-12-09.
- The instructions name the reports folder once (`REPORTS`, an absolute path) and
  use it in every command, so no report is written inside the plugin folder.
- Examples reorganized by fictional organization (`PERSONAS.md`): quickstart,
  Kestrel Systems, Fernhill Docs, Quarry Health.
- `AGENTS.md`, `CONTRIBUTING.md`, `SECURITY.md`.
- The full manual moved from the README to `docs/reference.md`.

## 0.3.1

- A blank probability no longer crashes the decision-tree engine; it is reported as
  missing, and an earlier report is retired rather than left looking current.
- A source-backed probability counts as checked only when the source's quoted words
  state it.
- The GitHub step of the Regulatory Watch reads every page of issues.
- Reports go to the working folder with absolute paths, never inside an installed
  plugin.
- One shared check that an approver is a person.
- Spreadsheet export keeps text that starts with `=` as text.

## 0.3.0

- Skill descriptions say when Claude should use each skill without being asked.
- The repository is its own plugin marketplace.

## 0.2.0

- Approvals name "the user" by default, with an optional name set at setup.
- Setup check (`scripts.doctor`) and a state folder outside the plugin.
- Add-on libraries: SOC 2, ISO 9001, 27001, 27701, 42001, UK and Swiss data
  protection, EU AI Act, DORA, AIUC-1, MTCS; copies the user supplies.
- MIT licence. Ships with no lessons, nothing pinned and no libraries enabled.
