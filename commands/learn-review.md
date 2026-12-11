---
description: Review what the skills have learned. Shows the eval score trend, recurring self-check problems, corrections, lessons waiting for approval and the forecast track record, then proposes lessons, eval cases and skill edits for the user to approve. Changes nothing by itself.
---

# /learn-review

Read `references/learning.md` first. This command measures and proposes. It never
edits a skill, an answer key, the registry, a pin or a lesson's status. Never run
`scripts.learn approve` or `scripts.learn retire` yourself, and never edit `lessons.yaml`
or `pins.json` or call the functions behind those commands: show the command and the
user runs it in their own terminal, where it asks them to type a confirmation phrase
(`approve <id>` or `retire <id>`). Without a terminal it refuses to run, and the
plugin's hook blocks Claude from running it. No lesson is in force until they have.

Run from the plugin root (`cd "${CLAUDE_PLUGIN_ROOT}"`). Lessons, the learning log and the eval
history are read from the state folder: run `python3 -m scripts.state` first and, if it exits
2, use the prefix in `references/state.md` on every command. A review of an installed copy
with no state folder shows nothing learned; say so rather than report a clean slate.

1. **Gather.**
   ```
   uv run python -m scripts.learn review --reports <absolute path of the user's reports folder>
   uv run python -m schemas.validate registry "$(python3 -m scripts.state --dir)/references/source-registry.yaml"
   ```
   `--reports` is the `reports` folder in the folder the session started in: without
   it the script looks inside the plugin and finds no recorded outcomes. The first
   command writes `reports/_learning/review-<today>.md` in the state folder. The
   second checks the registry the skills read; leave it out when the state folder
   has no registry of its own (the file does not exist), because the one the plugin
   ships is then in use. If the registry does not validate, say so first and stop:
   nothing else in the review can be trusted until it does. In a clone of the
   repository that has the test suite, also run `uv run pytest -q` and stop the same
   way if it fails; an installed copy is not a place to run the tests.

2. **Read the score trend.** If `scripts.learn trend` reports a regression, find the
   change that caused it: the history line holds the version hash of each run, and
   in a clone `git log` between the two versions shows what changed. In an installed
   copy, name the two versions and say that the cause has to be found in a clone.
   Propose reverting or fixing it. Do not explain a
   regression away as noise unless both runs were made with the same version.

3. **For each candidate lesson**, find the cause before writing anything. The review
   lists as candidates only problems attributed to the agent or the spec, counted over
   production runs (`--include-eval` adds eval runs; it says how many events of each other
   kind it set aside). Items under "Bug tickets, not lessons" are fixes to a script, and
   items under "Source availability, not lessons" are the site's doing: report them, do not
   turn them into lessons. Read the
   runs it names (`reports/_learning/events.jsonl` has the report path for each
   event). A cause is something the skill text, a script or the registry does or
   fails to say. "The model made a mistake" is not a cause. Then record it with
   `scripts.learn propose`, in general terms, with a guard.

4. **For each lesson with no guard, or a guard that is failing or missing**, draft
   what is needed:
   - an eval case: the input, the expected result, and the official source and quote
     that prove the expected result. Write the draft to
     `reports/_learning/proposed-cases/<today>-<n>.yaml`. The user confirms the key and adds
     it to `evals/cases.yaml`;
   - or a test in `tests/`, when the rule is mechanical.

5. **For each approved lesson not yet in the skill text**, write the edit as a patch
   file, `reports/_learning/skill-edits-<today>.patch`, with the lesson id in a
   comment above each hunk. Keep the skill short: fold the rule into the step it
   belongs to, and remove wording it replaces. Do not apply the patch.

6. **Check the proposal against the evals.** If the user approves an edit, apply exactly
   that edit, run the evals as `evals/run_evals.md` describes, and score them with
   `--history`. Keep the edit only if no case that passed before fails now. Report
   the scores before and after. An edit to a skill belongs in a clone of the
   repository: an installed copy is replaced on every update, so there say that the
   patch waits to be applied in a clone. An approved registry change goes in the
   state folder's copy (`<state>/references/source-registry.yaml`), as
   `/registry-refresh` describes. If the session cannot ask (a scheduled or
   unattended run), apply nothing: the review file and the proposals are the result.

7. **Tell the user**, in this order:
   1. anything failing: tests, regressions, broken guards;
   2. the score now and the change since the last run;
   3. the track record of forecasts against actuals, or that none is recorded;
   4. each candidate lesson with its cause and proposed rule;
   5. each lesson waiting for their decision, with the command that approves it,
      for them to run in their own terminal (do not run it yourself):
      `uv run python -m scripts.learn approve <id> --approved-by "<your name>"`
      (they put their own name in place of `<your name>`; a placeholder, "the user"
      or the name of an assistant or a tool is refused). It asks them to type
      `approve <id>` to confirm, and changes nothing otherwise. The review also lists any
      lesson marked approved under a name that is not a person's: it is not in
      force, and the user approves it again by name or retires it;
   6. the paths of the proposed cases and the proposed skill edits.
