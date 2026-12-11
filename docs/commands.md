# Slash commands

The plugin adds five slash commands. In Claude Code they are namespaced by the plugin
name, so `/assure` is typed as `/decision-assurance:assure`. Each section below gives
the arguments, what the command does, and what it writes.

| Command | Arguments | Purpose |
| --- | --- | --- |
| [/assure](#assure) | `<path-to-decision.yaml> [--fast]` | Full check of one decision record |
| [/setup](#setup) | `[name \| keep-default \| clear \| libraries]` | Check the machine, set the approver name, turn on libraries |
| [/registry-refresh](#registry-refresh) | `[entry-id ...]` | Re-fetch every registry source and report changes |
| [/regulatory-watch](#regulatory-watch) | `[--no-fetch] [--since YYYY-MM-DD]` | FedRAMP and ISM news, release diffs, digest and patch |
| [/learn-review](#learn-review) | none | Review what the skills have learned and propose changes |

## /assure

```
/decision-assurance:assure /full/path/to/examples/kestrel/decision.yaml
/decision-assurance:assure /full/path/to/examples/quickstart/decision.yaml --fast
```

Give the full path of the record. The examples are in the plugin folder, not in your
working folder.

Runs the full decision assurance check on one decision record. If no path is given,
Claude asks for one. It never invents a record.

Steps:

1. **First run.** If no approver name has been asked for yet, Claude asks once what
   name to use for you (`scripts.approver`). It then runs `schemas.intake --json` and
   asks you who can confirm each assumption or uncertainty that has no
   `who_can_confirm`, up to four per question. Your answer is written into the file
   word for word. "Leave open" keeps it null. In a session that cannot ask (a
   scheduled or unattended run), nothing is written and those items stay open.
2. **Decision tree.** Runs the [decision-tree](skills/decision-tree.md) skill, which
   runs [fact-check](skills/fact-check.md) on the claims and
   [cost-roi-verify](skills/cost-roi-verify.md) on each cost model, then the engine.
3. **Summary.** Runs `scripts.summary` to write `summary.md`.
4. **CFO brief.** Claude writes `brief.md` from the reports already written, then runs
   `scripts.selfcheck brief`.
5. **Answer.** Claude tells you the recommendation with its expected value at P50 and
   P80, anything Contradicted, Outdated or Disputed, the number of Unanchored lines and
   red flags, the first question to ask and whom to ask, and the paths of
   `summary.md` and `brief.md`.

`--fast` skips the independent `source-verifier` re-check. Sources are still fetched
live, and the summary and brief open with a banner saying the re-check was skipped
and no Monte Carlo was run. Monte Carlo is separate: it runs only when you ask for
it, and never in a fast run.

Output, in `reports/<decision_id>/` in the folder you started Claude Code from:

| File | What it holds |
| --- | --- |
| `summary.md` | One page: the recommendation with expected value at P50 and P80, the top three value-of-information questions and who can answer them, failed claims, leveraged services whose scope is not confirmed, Unanchored lines, red flags, the verification log |
| `brief.md` | At most 1,500 words for the CFO and leadership: the decision and the ask, what is known and assumed, options matrix, budget, staffing, build versus buy, ROI, risk matrix, decision tree, gates, what was verified |
| `factcheck.md`, `factcheck.json` | From the fact check |
| `cost-roi.md` and script output | From the cost check |
| `decision.md`, `decision.json` | From the decision tree |
| `missing-inputs.md` | Only when inputs were left null |
| `fetched/`, `recheck/` | Source text and re-check replies |

**When inputs are null** (for example `examples/fernhill/decision.yaml`), the fact
check still runs, including the Marketplace check of each leveraged service. No cost,
NPV or expected value is computed, and no `cost-roi.md`, `decision.md` or `brief.md`
is written. The summary says the run stopped and `missing-inputs.md` lists every
Unanchored line and Missing value.

**When the record is invalid**, the run stops and Claude lists the problems. No
summary is written.

The summary script refuses to run when the record or a cost model changed after the
engine ran, or when `factcheck.json` belongs to another decision. Run the engine again,
then the summary.

## /setup

```
/decision-assurance:setup
/decision-assurance:setup "<your name>"
/decision-assurance:setup keep-default
/decision-assurance:setup clear
/decision-assurance:setup libraries
```

Run once after install, and again any time to change the approver name or libraries.
Replace `<your name>` with your own name. A placeholder, "the user" or the name of an
assistant or a tool is refused.

1. **Check the machine.** Runs `scripts.doctor` and shows its output. For each line
   marked `!!`, Claude shows the fix. It installs nothing itself.
2. **Who approves.** By default the skills say "the user". A name argument runs
   `scripts.approver set`; `keep-default` and `clear` run those subcommands. With no
   argument, Claude asks. Claude never guesses or fills in a name.
3. **Add-on libraries.** Runs `scripts.libraries list` and asks which to turn on, then
   `scripts.libraries enable <ids>`. It then runs `scripts.libraries copies` and says
   which supplied copy goes where. It never downloads a paid standard. With the
   `libraries` argument, only this step runs.
4. **Report.** Ready or not, the name in use and where it is stored.

The name is only how the plugin addresses you and what it suggests for
`--approved-by`. It approves nothing by itself. If you keep "the user", a pin, a
lesson and a correction still take your own name on the command. See [Add-on libraries](libraries.md).

## /registry-refresh

```
/decision-assurance:registry-refresh
/decision-assurance:registry-refresh gao-cost-guide fedramp-notices
```

Re-fetches every official source in `references/source-registry.yaml` (or only the
entry ids given), reports what changed or broke, and marks the unchanged entries as
verified today. A changed source is never accepted automatically.

1. Creates `reports/_refresh/<date>/fetched/` in the folder you are working in.
2. Fetches each entry's `url` and any `other_urls`, verbatim, and saves the text as
   `<id>.txt`. Entries marked `restricted` or `unreachable` are tried too. A failed
   fetch writes no file.
3. Runs `scripts.registry_check <fetched folder>`. Each entry gets a status:
   `unchanged`, `hash-changed`, `quote-missing`, `version-not-seen`, `new-text`,
   `not-fetched` or `no-baseline`. Exit 10 means something needs review.
4. Runs `scripts.registry_update <fetched folder> --date <date>`, which sets
   `last_verified` on `unchanged` entries only.
5. Shows a table of every entry that is not `unchanged`, with what you would need to
   approve for each. It waits for your decision.
6. Runs `uv run pytest -q` and shows `git diff --stat` for the registry. It does not
   commit.

Run it weekly and before any decision that will be briefed. A scheduled run still
stops at step 5. Marked dates are written to the registry in the state folder, never
into an installed copy.

## /regulatory-watch

```
/decision-assurance:regulatory-watch
/decision-assurance:regulatory-watch --no-fetch
/decision-assurance:regulatory-watch --since 2026-11-01
```

This is the [regulatory-watch](skills/regulatory-watch.md) skill itself, called by name;
there is no separate command file with the same name.

- With no arguments: fetches the feeds, checks for a new FedRAMP rules release and a
  new ISM release, classifies what is new, and writes `watch/digests/<today>.md` and
  `watch/digests/<today>.patch` in the state folder.
- `--no-fetch`: skips the fetch and works from the newest file in `watch/inbox/`.
- `--since YYYY-MM-DD`: also classifies inbox items published on or after that date.

The digest and patch are proposals. Claude does not apply the patch, edit the registry
or eval cases, or run `rules_diff pin` or `ism_diff pin`. A daily fetch can run on its
own through launchd (`watch/launchd/README.md`); that job only fetches.

## /learn-review

```
/decision-assurance:learn-review
```

Reviews what the skills have learned and proposes changes. It changes nothing by
itself: no skill, answer key, registry entry, pin or lesson status. It takes no
arguments.

1. Runs `scripts.learn review` (writes `reports/_learning/review-<today>.md` in the
   state folder) and checks that the registry in use still validates. In a clone it
   also runs the test suite. If either fails, it says so first and stops.
2. Reads the eval score trend (`scripts.learn trend`) and, on a regression, looks for
   the change that caused it (in a clone; an installed copy has no history to read).
3. For each candidate lesson, finds the cause in the skill text, a script or the
   registry, and records it with `scripts.learn propose`. Candidates are counted over
   production runs only, and only problems attributed to the agent or the spec are
   candidates: a script's bug is listed as a bug ticket, and a site that refused, timed
   out or was empty as source availability.
4. For each lesson with no guard, drafts an eval case in
   `reports/_learning/proposed-cases/` or a test.
5. For each approved lesson not yet in the skill text, writes the edit as
   `reports/_learning/skill-edits-<today>.patch`. It does not apply it.
6. If you approve an edit, applies exactly that edit, runs the evals, and keeps it only
   if no case that passed before now fails.
7. Tells you: anything failing, the score and its change, the forecast track record,
   each candidate lesson, each lesson waiting for you with the command that approves
   it, any lesson marked approved under a name that is not a person's (it is not in
   force until you approve it again by name), and the paths of the proposals.

No lesson takes effect until you approve it, whether it only adds a caution or
changes the method. A lesson is approved only by a person typing the command, from
the plugin folder; Claude shows the command and never runs it:

```bash
uv run python -m scripts.learn approve L-001 --approved-by "<your name>"
```

See [How the skills learn](concepts/learning.md).
