# Script reference

The skills run these scripts for you; you can also run them yourself, from the plugin
folder (a clone is the easiest place: `cd` into it first). Scripts marked "standard
library only" also run with plain `python3 -m ...`; the rest need the project
environment, so run them with `uv run python -m ...`.
Only `watch_fetch`, `rules_diff` and `ism_diff` use the network (HTTPS GET to the hosts
in `watch/feeds.yaml` `allowed_hosts`). Paths below use the EXAMPLE records in
`examples/`; give a report or output path in full when you want it outside the plugin
folder. The scripts on this page accept `--help`, except `scripts.state`.

Three maintenance scripts are not on this page: `scripts.sync_guardrails`,
`scripts.sync_readme` and `schemas.export` rewrite files when run with no arguments.
`--check` reports without writing, `--help` prints usage and any other argument is
an error (exit 2); none of those writes anything
([CONTRIBUTING.md](../CONTRIBUTING.md)).

Some commands below take a person's name. Replace `<your name>` with your own name. A
placeholder, "the user" or the name of an assistant or a tool is refused.

## schemas.validate

Checks a file against one of the schemas: a decision record, a cost model, a fact-check
report or the source registry.

```bash
uv run python -m schemas.validate decision examples/kestrel/decision.yaml
uv run python -m schemas.validate cost examples/quickstart/costs/A.yaml --decision examples/quickstart/decision.yaml
uv run python -m schemas.validate factcheck reports/<decision_id>/factcheck.json
uv run python -m schemas.validate registry references/source-registry.yaml
```

`--decision` is only for `cost`; give it when the model names the record's assumptions
or uncertainties by id.
Exit codes: 0 valid; 1 invalid or unreadable; 3 inputs left null (each listed as
Unanchored or Missing, nothing filled in). For a decision record with nulls, the
listing ends with the schema check of everything that is not null.

## schemas.intake

Lists what a decision record and its cost models still lack, before any math, under
Unanchored, Missing, File problems, Also needed and Left open.

```bash
uv run python -m schemas.intake examples/fernhill/decision.yaml          # add --json for JSON
uv run python -m schemas.intake examples/quarry/decision.yaml --claims
```

`--claims` prints the claims to fact-check as JSON, with one extra claim (`LS1`,
`LS2`, ...) per leveraged service, and each record claim's `text_sha256`. It works on
a record with nulls. Every null in the record is listed. A claim, option, ask or
evidence entry cut at an unquoted comma is reported under File problems, and
`--claims` gives the claim whole.
Exit codes: 0 nothing missing; 3 inputs missing; 1 the file could not be read.

## scripts.cost_engine

Computes cost at P50 and P80, NPV, payback, break-even customers, cost by year,
staffing, tornado, risk and cost of delay for a cost model. No network access.

```bash
uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml
uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml --scenario npv_if_U1 --json
uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml --scenario npv_if_U1 --by-year
uv run python -m scripts.cost_engine examples/kestrel/costs/program.yaml --compare
uv run python -m scripts.cost_engine examples/quickstart/costs/A.yaml --json \
    --option-value npv_if_U1 npv_if_not_U1 stop_at_gate --p-favorable 0.30
uv run python -m scripts.cost_engine <A.yaml> --decision <decision.yaml> --break-even <B.yaml> --json
```

| Option | Effect |
| --- | --- |
| `--scenario ID`, `--by-year`, `--json` | One scenario (default: all); the cost-by-year table; JSON output |
| `--compare` | One row per scenario; the options matrix for build versus buy |
| `--monte-carlo` | Adds triangular-sampling P50 and P80 (not comparable with the analytic ones) |
| `--option-value FAV UNFAV STOP` | Stage-gate option value; needs `--p-favorable` |
| `--p-favorable P` | Probability of the favourable outcome, from the decision record. The tool never supplies it |
| `--decision PATH` | The record whose assumptions and uncertainties the model names by id |
| `--break-even OTHER_MODEL` | The ARR at which this model and another have the same NPV |
| `--arr-max N` | Upper bound of the break-even search |

Exit codes: 0 done; 1 error, including a model with null inputs (the message lists
them and says nothing was computed).

## scripts.red_flags

Runs the overspend checks and the integrity checks (inputs the engine would drop or
hold, values that disagree with the assumption they cite, contingency charged in full
at a stop gate, an unstated price basis or a nominal rate on constant dollars, checks
that could not run) on a cost model.

```bash
uv run python -m scripts.red_flags examples/quickstart/costs/A.yaml
uv run python -m scripts.red_flags examples/kestrel/costs/program.yaml --decision examples/kestrel/decision.yaml --json
```

Options: `--decision PATH`, `--registry PATH`, `--json`. A missing registry is itself a
finding (`registry_not_loaded`): the deadline and anchor checks are never skipped
silently.
Exit codes: 0 done (findings or none); 1 the model or record could not be read.

## scripts.decision_tree

Rolls back the tree at P50 and P80 cost, and computes value of information, switch
points, zero crossings, the options matrix and the gate check.

```bash
uv run python -m scripts.decision_tree examples/quickstart/decision.yaml
uv run python -m scripts.decision_tree examples/kestrel/decision.yaml --markdown
uv run python -m scripts.decision_tree examples/kestrel/decision.yaml --out reports/example-build-vs-buy
```

`--out` writes `decision.json` and `decision.md` into the folder. `decision.json`
carries a hash of the record and of each cost model, so the summary can refuse a stale
result. If the folder holds `factcheck.json` (or `--factcheck PATH` names one), a
probability whose basis names a source is shown as sourced only when a verdict there
supports it. Other options: `--json`, `--registry PATH`.
Exit codes: 0 done; 1 validation failed or an internal error (the run stops and every
problem is listed; with `--out`, a `stopped.md` is written).

## scripts.summary

Writes `summary.md`, the one-page result of `/assure`, from what the earlier steps
wrote. It adds nothing of its own.

```bash
uv run python -m scripts.summary examples/kestrel/decision.yaml reports/example-build-vs-buy
uv run python -m scripts.summary examples/kestrel/decision.yaml --unanchored
```

`--fast` adds the fast-run banner. `--unanchored` only lists the cost lines a script
can see are unanchored (no folder needed). Other options: `--registry PATH`, `--json`.
It runs the registry checks on `factcheck.json` itself: when they find problems the
summary opens with a "Fact-check problems" block and the affected claims are not
counted as machine-checked. A claim reworded since its verdict is listed as not
checked. When inputs are null it writes a stopped summary and `missing-inputs.md`. It refuses to
run when `decision.json` no longer matches its inputs or `factcheck.json` belongs to
another decision.
Exit codes: 0 done; 1 error or refusal.

## scripts.xlsx_export

Exports one cost model scenario to a workbook with live formulas.

```bash
uv run python -m scripts.xlsx_export examples/quickstart/costs/A.yaml reports/example-sprint/cost_model.xlsx
uv run python -m scripts.xlsx_export examples/kestrel/costs/program.yaml reports/example-build-vs-buy/cost_model.xlsx --scenario platform_vendor_sponsor
```

Without `--scenario` it exports `base`, or the first scenario when none is called
`base`, and prints which. `--decision PATH` is needed when the model names the record's
assumptions by id. Cells marked "for reference only" are read by no formula: change the
YAML and export again.
Exit codes: 0 written; 1 error or unknown scenario.

## scripts.selfcheck

The mechanical checks a skill runs on its own output before you see it. Each problem
is listed with a code, a place and what to do.

```bash
uv run python -m scripts.selfcheck factcheck reports/<id>/factcheck.json --decision <record.yaml> [--fetched <dir>] [--fast]
uv run python -m scripts.selfcheck cost reports/<id>/cost-roi.md --against <cost.yaml> [<decision.yaml>]
uv run python -m scripts.selfcheck decision reports/<id>/decision.md --against <decision.yaml> <cost.yaml> ...
uv run python -m scripts.selfcheck brief reports/<id>/brief.md --against <decision.yaml> <cost.yaml> ...
uv run python -m scripts.selfcheck digest watch/digests/<date>.md --patch watch/digests/<date>.patch --against watch/fedramp-rules-diff watch/ism-diff
uv run python -m scripts.selfcheck numbers <report.md> --skill <skill> --against <files>
uv run python -m scripts.selfcheck pages reports/<id>/fetched
```

`pages` lists each saved page with its hash. `cost` and `decision` take figures only
from the result files in the report's folder and from `--against`; a number on a page
saved under `fetched/` does not vouch for a figure. For `cost` and `brief`, neither
does a month-by-month series; a figure under a label (P50, P80, NPV, expected value,
payback, break-even, FTE, IRR, ROI) must be that field's value
(`number-label-mismatch`); a negative figure written without its sign or a loss word
is listed (`npv-sign-missing`, `number-sign-missing`); and "6 months" or "10 FTE" is
checked like any figure. For `digest`, an `--against`
folder that does not exist is skipped with a note, and the digest is checked against
the rest. Global options (before the subcommand):
`--json`, `--no-log` (do not write to the learning log), `--registry PATH`,
`--events PATH`. Every run is otherwise logged.
Exit codes: 0 clean; 2 problems found; 1 could not run.

## scripts.learn

Lessons, the learning log, eval history and forecast calibration. It records, measures
and proposes; it never edits a skill, an answer key, the registry or a pin.

```bash
uv run python -m scripts.learn brief fact-check
uv run python -m scripts.learn log --skill fact-check --check fetch --result fail --cause timeout --detail "<host> <what happened>"
uv run python -m scripts.learn correct --skill fact-check --ref C1 --was "<old>" --should-be "<new>" --because "<why>" --confirmed-by "<your name>"
uv run python -m scripts.learn propose --skill fact-check --observed "..." --evidence "..." --cause "..." --rule "..." --effect tighten
uv run python -m scripts.learn approve L-001 --approved-by "<your name>"
uv run python -m scripts.learn retire L-001 --approved-by "<your name>" --reason "..."
uv run python -m scripts.learn review --reports /full/path/to/your/reports [--include-eval]
uv run python -m scripts.learn trend
uv run python -m scripts.learn calibration --reports /full/path/to/your/reports
```

Skills are `fact-check`, `cost-roi-verify`, `decision-tree` and `regulatory-watch`.
`--result` is `pass`, `fail` or `corrected`. `propose` also takes `--guard-kind`
(`eval-case`, `test`, `selfcheck`, `none`) and `--guard-ref`; `--effect` is `tighten`
(adds a check or caution) or `change` (changes the method), a label that describes
the lesson and does not decide when it applies. `brief` lists approved lessons as in
force (`IN FORCE`) and every other lesson separately as not in force (`NOT IN
FORCE`): the proposed ones, which wait for you, and any lesson the file marks
approved under a name that is not a person's, which is reported so that you can
approve it again by name or retire it. `review` writes
`reports/_learning/review-<date>.md` in the state folder. `calibration` compares
forecasts with actuals recorded in `reports/<decision_id>/outcomes.yaml`. Both take
`--reports <folder>`, the `reports` folder that holds your decisions' folders; the
default is `reports` under the folder the command runs in, which from the plugin
folder is not where your reports are, so give the full path. When `--reports` is not
given and there is no `reports` folder where the command runs, the output says
`no reports folder given; pass --reports <absolute path>` in place of the track
record. The calibration report reads the P80 on the side it was forecast: for a cost
or a date it counts the actuals that came in at or under the P80, and for a value
where higher is better, such as NPV, it says "at or over the P80". `approve` and
`retire` are typed by a person: no lesson is in force until it is approved.
`correct` needs `--confirmed-by` with your own name.

Every logged event records where it came from. `log` takes `--cause` (for a fetch
problem: `refused`, `not-found`, `timeout`, `empty`, `not-allowed`, `error`,
`network-disabled` for a run that was offline on purpose, `extractor-bug` for one of the
plugin's own scripts mis-reading a page; `other` for anything else; an unknown cause is
refused), `--run-kind` (`production`, `eval`, `test`, `bench`, `synthetic`), `--model`,
`--cli-version` and `--case-id`. Without a flag the value comes from the environment:
`DA_RUN_KIND` (else `production`), `DA_MODEL`, `DA_CLI_VERSION`, `DA_CASE_ID`. Each event
also records `skill_hash`, the same hash of the skills, scripts and lessons as the eval
history. Events logged before these fields existed are not rewritten: when read, their run
kind is inferred (`eval` for a run or detail under `reports/evals/` or naming an eval run,
`test` for a scratchpad, `/tmp/` or pytest path, otherwise `unknown`), and so is the cause
of a failed fetch when the detail names exactly one (an extractor bug or an offline run
is named even beside other causes); each inferred value is marked `..._inferred`.

`review` counts recurrence only over production events, and over eval events too with
`--include-eval`; test, bench, synthetic and unknown events are set aside, and the review
says how many of each. Fetch problems are grouped by host and cause. Each group is
attributed: `instrumentation` (a script of the plugin failed: listed under "Bug tickets,
not lessons", from every run and the first time it is seen), `environment` (refused,
timed out, not found, empty, or offline: "Source availability, not lessons"),
`model_change` (seen only on some of the models recorded), `spec` (for example a host
outside `allowed_hosts`) or `agent`. Only `agent` and `spec` groups are candidate lessons.
Under "Lessons on file" the review shows, per lesson and per model, the eval runs
recorded with and without it in `evals/ablation.jsonl` in the state folder (written by
`scripts.learn.record_ablation`, never in the lessons file), or "not measured".
`--ablation PATH` reads another file.
In an installed copy with no state folder set, the learning log and the review note
are not written; the script says so once on stderr, and `review` prints the note
instead of saving it.
Exit codes: 0 ok; 1 error; 3 `trend` found a case that used to pass and now fails.

## scripts.libraries

Lists the add-on source libraries, turns them on or off, and shows which supplied
copies are in place. It needs the project environment (`uv run python`).

```bash
uv run python -m scripts.libraries list          # add --json for JSON
uv run python -m scripts.libraries show soc2
uv run python -m scripts.libraries enable soc2 iso-27001 gdpr eu-ai-act
uv run python -m scripts.libraries disable all
uv run python -m scripts.libraries copies soc2
```

`enable` and `disable` take library ids or `all`. See [Add-on libraries](libraries.md).
Exit codes: 0 done; 1 error.

## scripts.approver

Prints or sets the name the skills use for the person who approves. The setting lives
in `~/.config/decision-assurance/settings.json` (`DA_CONFIG_DIR` overrides the folder).
Standard library only.

```bash
python3 -m scripts.approver
python3 -m scripts.approver --json
python3 -m scripts.approver set "<your name>"
python3 -m scripts.approver keep-default
python3 -m scripts.approver clear
```

`set` refuses a placeholder, "the user" (use `keep-default` for that) and a name that
describes an assistant or a tool. The name approves nothing by itself.
Exit codes: 0 done; 1 error or refused name.

## scripts.doctor

Checks that the machine is ready: Python version, `uv`, the packages, the state folder
and the approver setting. It prints a fix for each problem and changes nothing.
Standard library only.

```bash
python3 -m scripts.doctor          # add --json for JSON
```

Exit codes: 0 ready; 1 not ready.

## scripts.rules_diff

Downloads FedRAMP Consolidated Rules releases, diffs them by identifier, and reads one
rule record for the fact checker. Standard library only; network (HTTPS GET to
`allowed_hosts`).

```bash
python3 -m scripts.rules_diff latest
python3 -m scripts.rules_diff fetch <tag> [--refresh]
python3 -m scripts.rules_diff diff <old-tag> <new-tag>
python3 -m scripts.rules_diff run [--old <tag>] [--new <tag>]
python3 -m scripts.rules_diff related <tag> [--refresh]
python3 -m scripts.rules_diff show <RULE-ID>
python3 -m scripts.rules_diff lookup <RULE-ID> [--type 20x|rev5 --class a|b|c|d] [--path Program|Agency] [--party Providers] [--as-of YYYY-MM-DD] [--save <folder>]
python3 -m scripts.rules_diff find "<words of a claim>" [--type 20x|rev5 --class a|b|c|d] [--limit N]
python3 -m scripts.rules_diff term "<a FedRAMP-sounding phrase>" [--limit N] [--save <folder>]
python3 -m scripts.rules_diff pin <tag> --approved-by "<your name>" [--accept-unchecked-schema]
```

`run` never moves the pin; only `pin`, typed by a person, does. `lookup` also takes
`--narrative-file` and `--narrative-url` to compare a saved narrative page with the
record. `find` and `term` help locate a rule; they are not evidence. Diffs go to
`watch/fedramp-rules-diff/`.
With a pinned release, `lookup` and `term` are unusable, with the reason, when the
complete rules fedramp.gov serves are not the pinned bytes (same release label, other
sha256). `fetch` records a release whose tag has no schema file as "not checked";
`pin --accept-unchecked-schema` is for that case.
Exit codes: 0 no differences or nothing to do; 10 differences written, or `latest`
found a release newer than the pinned one or nothing pinned; 1 error, or a record
that `show`, `lookup`, `find` or `term` could not use.

## scripts.ism_diff

Downloads ASD ISM OSCAL releases, diffs them by control id, and reads one control for
the fact checker. cyber.gov.au is the authoritative source; ASD's GitHub repository is
a mirror. Standard library only; network (HTTPS GET to `allowed_hosts`).

```bash
python3 -m scripts.ism_diff latest
python3 -m scripts.ism_diff fetch <version> [--mirror]
python3 -m scripts.ism_diff diff <old> <new>
python3 -m scripts.ism_diff run [--old <version>] [--new <version>] [--mirror]
python3 -m scripts.ism_diff show ISM-<number>
python3 -m scripts.ism_diff pin <version> --approved-by "<your name>" [--from-mirror]
```

A diff made from the mirror says so on its first line. `show` uses the mirror only
when cyber.gov.au cannot be read, and the verdict then waits on the user's
confirmation. Diffs go to `watch/ism-diff/`.
Exit codes: 0 no differences or nothing to do; 10 differences written; 1 error
(including a release that repeats a control id or a JSON key).

## scripts.watch_fetch

Polls the official feeds and pages in `watch/feeds.yaml` for news. New items go to
`watch/inbox/YYYY-MM-DD.json`; what has been seen is kept in `watch/state.json`.
Standard library only; network (HTTPS GET to `allowed_hosts`).

```bash
python3 -m scripts.watch_fetch
python3 -m scripts.watch_fetch --no-gh
python3 -m scripts.watch_fetch --check
python3 -m scripts.watch_fetch --baseline
```

`--no-gh` skips the optional read-only GitHub issue listing (which uses your `gh`
sign-in, for github.com only). `--check` only reports whether each URL responds.
`--baseline` marks everything as seen and writes no inbox. Other options: `--config`,
`--state`, `--inbox`, `--json`.
The first line of output names the feeds file that was read, and says so when it is
not the plugin's own (`--json` gives `feeds_file` and `feeds_file_is_the_plugins_own`).
Exit codes: 0 no news; 10 news found; 1 error, including a `gh` page that could not be
read (news found before the error is still written).

## scripts.registry_update

Sets `last_verified` to the given date for registry entries whose re-fetched text is
unchanged, and for nothing else. It never changes a hash, quote, version label, URL or
access value. Used by `/registry-refresh`. No network access.

```bash
uv run python -m scripts.registry_update /full/path/to/reports/_refresh/<date>/fetched --date 2026-12-08
```

The argument is a folder of `<id>.txt` files or a JSON file mapping id to text.
`--date` defaults to today and may not be in the future. `--registry PATH` names
another registry. The default registry is written to the state folder
(`references/source-registry.yaml` there), and that copy is the one the skills read
from then on.
Exit codes: 0 every fetched entry unchanged; 10 an entry needs review (unchanged ones
are still marked); 1 error.

## scripts.registry_check

Compares freshly fetched source text with the registry: hashes, pinned quotes and
version labels. It never fetches. Used by the fact check and by `/registry-refresh`.

```bash
uv run python -m scripts.registry_check /full/path/to/fetched            # every entry
uv run python -m scripts.registry_check /full/path/to/fetched --only-fetched
```

The argument is a folder of `<id>.txt` files or a JSON file mapping id to text.
`--only-fetched` reports only the entries whose text was supplied (use it during a
fact check). Other options: `--registry PATH`, `--json`, `--print-hashes`.
Exit codes: 0 nothing to review; 10 something needs review (a result, not a failure);
1 error.

## scripts.extract_text

Takes the text out of a PDF or a workbook that a fetch saved as a binary. It never
fetches. The fact check uses it so that the independent re-check of an *Outdated*
verdict can read a file it cannot fetch as text.

```bash
uv run python -m scripts.extract_text /full/path/to/download.xlsx \
    --out /full/path/to/reports/d1/fetched/doc-moderate-controls.txt --url https://...
```

It writes three files side by side: `doc-<name>.txt` (the file's own words, nothing
added), a copy of the file as `doc-<name>.<ext>`, and `doc-<name>.extract.json` (the
address, both hashes and the extractor). The self-check takes the text out of the copy
again and compares: `extracted-text-differs` when the text was changed,
`extracted-text-unverified` when it cannot be checked. PDFs need `pdftotext` (poppler);
workbooks use openpyxl. Exit codes: 0 written; 2 the file cannot be read this way (a
scanned image, a damaged file), so no verdict rests on its text; 1 error.

## scripts.rate_check

Compares one of your rates with a figure fetched from a rate source, so that the
percentage is worked out by a script. No network access.

```bash
uv run python -m scripts.rate_check --line L01 --model <model_id> --yours 95 --fetched 88 --source gsa-calc --url <page> --out /full/path/to/rate_checks.json
```

`--model` names the cost model the line is in: line ids repeat between models, and a
comparison replaces only the saved one for the same model and line. `--burden` multiplies the fetched figure (a wage) before comparing; `--threshold`
changes the 20% at which a difference is flagged. `--out` adds the comparison to a
JSON file the cost self-check reads.
Exit codes: 0 compared; 1 could not compare.

## scripts.watch_map

Lists what rests on a registry entry: the dated deadlines read from it, the eval
cases that name it, and the verdicts, cost lines and decision records in a folder
that cite it. Used by the Regulatory Watch. No network access.

```bash
uv run python -m scripts.watch_map --registry-ids fedramp-cr26 fedramp-deadlines --folder /full/path/to/your/work
uv run python -m scripts.watch_map --suggest <state folder>/watch/inbox/<date>.json
```

`--folder` is required with `--registry-ids`; there is no default. `--suggest` prints
a first guess at registry ids for each inbox item. `--json` prints JSON.
Exit codes: 0 done; 1 a file that had to be read could not be.

## scripts.eval_score

Scores a folder of fact-check reports from an eval run against `evals/cases.yaml`.
For people changing the plugin; see `evals/run_evals.md`.

```bash
uv run python -m scripts.eval_score <run folder> --history
```

`--history` appends the run to `evals/history.jsonl` in the state folder and prints
the change from the run before. Other options: `--date`, `--cases`, `--registry`,
`--out`, `--json`, `--produced-by`, `--note`. `--registry PATH` must name a file: a
path that is not a file is an error (exit 1), not a run scored without the registry.
Exit codes: 0 both targets met; 2 not met; 1 error.

## scripts.state

Reports which folder holds the plugin's state, and whether it will last. Standard
library only.

```bash
python3 -m scripts.state          # the state folder and how it was chosen
python3 -m scripts.state --dir    # only its path
```

Exit codes: 0 state will be kept; 2 it would not be (an installed copy with
`DA_STATE_DIR` unset; a `DA_STATE_DIR` that is a relative path, a file or a folder
inside an installed copy; or a folder that is missing or read-only); 1 any other
argument (it prints its usage). See
[Privacy and state](concepts/privacy-and-state.md).

## scripts.fetch_page

Reads one page on an `allowed_hosts` host with a plain HTTPS GET and saves its own
text (`<name>.txt`), its raw bytes (`<name>.raw/<n>.*.raw`) and a sidecar
(`<name>.fetch.json`: status, content type, sha256 of bytes and text, extractor
version). PDFs and workbooks are saved as served for `scripts.extract_text`. Retries
429/503 and timeouts with backoff, honouring Retry-After. Environment: `DA_NO_NETWORK=1`
(no request), `DA_REPLAY_DIR` (serve approved snapshot pages only), `DA_HOST_HEALTH`
(fail fast on a host down earlier in the run). `--snapshot <url> --into <dir>` captures
a page for a replay snapshot, unapproved. Exit 0 read, 2 failed (`failure` printed).

## scripts.status_rule

The fact-check status table (step 6b): `--status`, `--claim`, `[--effective]`,
`--as-of` print the row (T1–T6), the verdict and whether the user must confirm.

## scripts.eval_run

Runs the agent-run eval cases in isolated `claude -p` processes, k trials each, on a
pinned `--model`; see `evals/run_evals.md`.

## scripts.eval_trials

Scores a k-trial run (pass@1 with a Wilson interval, pass^k, stable/flaky classes,
outcome classes); `matrix` compares runs by model; `ablation` compares a run with
lessons left out against a baseline and `--record`s it.

## scripts.eval_agree

Where runs' verdicts part, claim by claim, with each run's self-agreement over its
trials as the noise baseline. Reads no answer key.
