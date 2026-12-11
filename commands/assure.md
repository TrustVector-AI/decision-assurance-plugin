---
description: Run the full decision assurance check on a decision record. Fact-checks claims, verifies costs and ROI, evaluates the decision tree, and writes a one-page summary plus a CFO brief.
argument-hint: <path-to-decision.yaml> [--fast]
---

# /assure

Arguments: `$ARGUMENTS`

The first argument is the path to a decision record (YAML). `--fast` is optional.
If no path was given, ask the user for one and stop. Do not invent a record.

The scripts run on this machine and send nothing from the record anywhere. Reports
go to `reports/<decision_id>/` in the folder the
user is working in (the folder the session started in), never inside the plugin:
an installed copy is replaced on every update, and reports written there are lost.
**REPORTS** is the absolute path of that folder, and `$REPORTS` stands for it in
every command below.
Every command below starts with `cd "${CLAUDE_PLUGIN_ROOT}"`, so resolve that
folder to an **absolute path** before the first command and give every record,
cost model, report and folder argument as an absolute path; a relative one would
land inside the plugin. A shell variable does not last from one command to the
next: begin each command with `REPORTS="<that absolute path>"`, or write the path
out in full. Only official source URLs are fetched, and nothing from the
record goes into a search query, except the public names of the providers,
services and occupations it lists. Do not publish, upload or share any report.
Before the first script, run `python3 -m scripts.state` from the plugin root; if it
exits 2, use the prefix in `references/state.md` on every command so the learning
log is kept.

## Steps

0. **First run: who approves.** Run
   `cd "${CLAUDE_PLUGIN_ROOT}" && python3 -m scripts.approver --json`. If `asked` is
   false, ask once, with AskUserQuestion: "What name should the plugin use for you when
   it asks for approvals and records them?", choices "Keep 'the user'" and "Ask me
   later". A typed name runs `python3 -m scripts.approver set "<name>"`; "Keep 'the
   user'" runs `keep-default`; "Ask me later" changes nothing. Then carry on. If
   `asked` is true, do not ask. Either way, address the user by the `name` it prints.
   `/decision-assurance:setup` changes it at any time.
   If the session cannot ask (a scheduled or unattended run, or no AskUserQuestion
   tool), change nothing, as for "Ask me later", and carry on.
   Never guess or fill in a name. If `set` refuses the name, show its message, change
   nothing and carry on.

   **Ask who can confirm.** Run
   `cd "${CLAUDE_PLUGIN_ROOT}" && uv run python -m schemas.intake <absolute record path> --json`
   and take every item in `missing` whose `kind` is `confirmer`: an assumption or
   uncertainty, in the record or a cost model, with no `who_can_confirm`. Who can
   confirm something depends on the scenario, so it is asked, never guessed. Ask the user
   with AskUserQuestion, up to four items per call. For each item, quote its text,
   name its owner if it has one, and offer "Leave open" as a choice. The user types the
   name or role in the free-text answer. Write each answer, word for word, into that
   item's `who_can_confirm` in the file it came from. Show the user the lines you changed.
   An item left open stays null, and the run then stops before any math, as below.
   If the session cannot ask, write nothing into any file: every such item stays
   open, the run stops before any math as below, and your answer says that these
   items wait for the user.
   If there are no such items, go straight to step 1.

1. **Run the `decision-tree` skill on the record.** It validates the record, runs the
   `fact-check` skill on the claims and the `cost-roi-verify` skill on each cost
   model, then runs the engine. When it finishes, `reports/<decision_id>/` holds
   `factcheck.md`, `factcheck.json`, `cost-roi.md`, `decision.md` and `decision.json`.
   If validation stops the run because the record is invalid, report the problems
   and stop here. Do not write a summary for a run that did not complete.

   **If it stops because inputs were left null** (`schemas.validate` exits 3), the
   fact check still runs, including the Marketplace check of every entry in
   `leveraged_services`. The cost and decision-tree math does not: there
   is no `cost-roi.md`, `decision.md` or `brief.md`, and no figure is written
   anywhere. Go to step 3: the summary script then writes a summary that says the
   run stopped, counts what is missing, reports what the fact check found, and writes
   the full listing to `missing-inputs.md`. Then give the user, in this order: that the
   run stopped before any math; the Unanchored lines per option and the Missing
   probabilities and assumptions; the fact-check results; the leveraged services
   whose scope is not confirmed. Never fill a null in, and skip steps 4 and 5.

2. **With `--fast`:** skip the independent `source-verifier` re-check in the fact
   check and do not run Monte Carlo. Everything else runs as normal: sources are
   still fetched live and a verdict still needs a fetched page. Say in
   `factcheck.md` that the re-check was skipped. (Without `--fast`, Monte Carlo
   still runs only when the user asks for it; the re-check runs for every numeric,
   date or high-stakes claim whose verdict rests on a fetched page.)

3. **Write the one-page summary.**
   ```
   cd "${CLAUDE_PLUGIN_ROOT}" && uv run python -m scripts.summary <absolute decision.yaml> "$REPORTS"
   ```
   Add `--fast` if the user passed it; the summary then opens with a banner saying the
   re-check was skipped and no Monte Carlo was run. The script writes
   `reports/<decision_id>/summary.md` with: the decision, the recommended option with
   its expected value at P50 and P80 cost, the top three value-of-information
   questions with who can confirm each, every Contradicted, Outdated or Disputed
   claim, the leveraged services whose authorization scope is not confirmed,
   unanchored cost lines, red flags, and the verification log. It keeps the
   file under one page and points to the detailed report when a list is cut.
   Do not edit the figures in `summary.md`, and do not add a section to it.
   The script refuses to write a summary when the record or a cost model changed
   after the engine ran, when `factcheck.json` belongs to another decision, or when
   `decision.json` was written before the fact check that covers a sourced
   probability. Run `scripts.decision_tree --out` again and then the summary. Do not
   edit `decision.json`.
   If the summary says "Best on the numbers, not yet safe to act on", carry that
   line into the brief and into your answer unchanged.

4. **Write the CFO brief**, `reports/<decision_id>/brief.md`, for the CFO and
   executive leadership. Assemble it from the reports already written. Copy figures
   exactly from `cost-roi.md`, `decision.md` and `decision.json`; do not recompute,
   round differently or add a number that is not in them. Two to three pages, plain
   words: **at most 1,500 words** (table cells count; the tree diagram does not).
   This is a limit, not a target, and the self-check below fails a longer brief. To
   stay inside it, keep every section and give each one its few deciding rows (the
   total, and the rows that move the answer), then name the report and part that
   holds the full table. Do not repeat a table in sentences. In this order:
   1. **The decision and the ask**: what is being decided, the recommendation, and
      what leadership is asked to approve now (often: fund to the next gate).
   2. **What we know and what we are assuming**: one short table. Checked facts with
      their source and date; assumptions with their owner and who can confirm.
      Customer intent is an assumption until there is a signed document.
   3. **Options matrix**: from `decision.md`. One row per option: expected value,
      full-program cost at P50 and P80, vendor and labor spend at P50 (their P80 is only a
      share of the total P80: label it so, or leave it out), peak and steady-state
      headcount, months to authorization, payback, downside and its probability.
   4. **Budget**: cost by element (one-time and recurring) and by year (the
      engine's `by_year` table, as `cost-roi.md` gives it), at P50 and P80, for the
      recommended option and the best alternative; the estimate class and its
      range; and how the P80 was made, in the cost report's words.
   5. **Staffing**: peak FTE and when, steady-state FTE, FTE-months by element, and
      which roles are new hires according to the model's assumptions.
   6. **Build versus buy**: for each choice group, what buying costs and saves
      against building: money, people, months, and risk. State which vendor prices
      rest on written quotes and which do not. When the decision is a self-owned
      boundary against a managed one, give from the cost report's "Managed vs
      self-owned" section: the fee structure, margin per tenant for each option,
      the break-even ARR at P50 and P80 cost, and the cost to leave with its
      stress-case NPV.
   7. **ROI**: NPV at P50 and P80, payback (the month, or the engine's note when
      there is none), break-even customers, and the cost of a 3, 6 and 12 month
      delay.
   8. **Risk matrix**: each risk with probability, impact, delay, owner; expected
      risk cost against contingency; then the red flags.
   9. **Decision tree**: the tree, the switch point at P50 and at P80 cost ("we
      proceed if the chance of a confirmed sponsor is above X; we assume Y today"),
      and the question worth the most to answer, with who can answer it. If the
      engine reports a tie, name every tied option and recommend none. When the
      record has qualitative criteria, give each option's total score and the
      engine's Tension note unchanged; scores are never turned into money.
   10. **Gates**: what must be true to proceed and what triggers a pause, with dates
       and owners.
   11. **What was verified**: the verification log, and the sentence that no
       official FedRAMP cost benchmark exists, with its two sources.
   Mark every assumption as an assumption. If the fact check found a claim
   Contradicted, Outdated or Disputed, it appears in section 1, not only in an
   appendix. If the run was `--fast`, repeat the banner at the top of the brief.
   Then check it:
   ```
   cd "${CLAUDE_PLUGIN_ROOT}" && uv run python -m scripts.selfcheck brief "$REPORTS/brief.md" --against <absolute decision.yaml> <each cost model>
   ```
   It fails a brief over 1,500 words and lists any figure that is in none of the
   reports and script output beside it. Month-by-month series do not vouch for a
   figure. A figure under a label (P50 or P80, NPV, expected value, payback,
   break-even, FTE, IRR, ROI), in its sentence or its table column or row, must
   match that field (`number-label-mismatch`); a negative figure written without
   its sign or a loss word is listed (`npv-sign-missing`, `number-sign-missing`);
   and "6 months", "10 FTE" are checked like any figure. Cut or correct the brief
   and run it again, twice at most. Never make room by dropping a failed claim, a red flag, or who
   owns an assumption. Whatever is still listed goes at the top of the brief under
   **Self-check problems** and into your answer.

5. **Tell the user the result** in a few lines: the recommendation with its expected value
   at P50 and P80; anything Contradicted, Outdated or Disputed; the number of
   unanchored lines and red flags; the first question to ask and whom to ask; and
   the paths of `summary.md` and `brief.md`.
