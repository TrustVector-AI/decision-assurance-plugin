---
description: Check this machine is ready to run decision-assurance, and set (or change, or clear) the name approvals are recorded under. Run once after install; run again any time to change the name.
argument-hint: [name | keep-default | clear | libraries]
---

# /setup

Arguments: `$ARGUMENTS`

1. **Check the machine.** Run
   `cd "${CLAUDE_PLUGIN_ROOT}" && python3 -m scripts.doctor`
   and show the user its output as printed. For each line marked `!!`, give the fix it
   prints. Do not install anything yourself: show the command and let the user run it
   (they can type `! <command>` to run it here). If they run one, run the check again.

2. **Who approves.** By default the skills say "the user". Run
   `cd "${CLAUDE_PLUGIN_ROOT}" && python3 -m scripts.approver --json`.
   - If the argument was `libraries`, skip to step 3.
   - If an argument was given, use it: a name runs
     `python3 -m scripts.approver set "<the name, exactly as given>"`; `keep-default`
     runs `python3 -m scripts.approver keep-default`; `clear` runs
     `python3 -m scripts.approver clear`.
   - Otherwise ask with AskUserQuestion: "What name should the plugin use for you when it
     asks for approvals and records them?", with two choices: "Keep 'the user'" and
     "Ask me later". The user types a name in the free-text answer. A name runs
     `set`, "Keep 'the user'" runs `keep-default`, and "Ask me later" changes nothing
     (the next `/assure` asks again).
   - If the session cannot ask (a scheduled or unattended run, or no AskUserQuestion
     tool), change nothing, as for "Ask me later", and say so in step 4.
   Never guess or fill in a name. If `set` refuses a name, show its message and ask again.

3. **Add-on libraries.** These commands need the project environment, so they run
   with `uv run python`, not plain `python3`; if step 1 reported that `uv` or the
   packages are missing, skip this step and say so. Run
   `cd "${CLAUDE_PLUGIN_ROOT}" && uv run python -m scripts.libraries list` and show it. Ask
   with AskUserQuestion (multiSelect) which to turn on, listing the libraries that are
   off (up to four per question; ask again for the rest), with "None for now". If the
   session cannot ask, turn nothing on and say which libraries are off. Run
   `uv run python -m scripts.libraries enable <ids>` for the chosen ones. If the argument was
   `libraries`, do only this step. Then run `uv run python -m scripts.libraries copies` and,
   for each enabled library with a missing copy, say which file goes where, and that a
   copy must be one the user is entitled to. Never fetch or download a paid standard.

4. **Tell the user** in two or three lines: ready or not, and what to fix first; the
   name now in use and where it is stored (the `path` in the JSON); and that
   `/decision-assurance:setup <name>` changes it at any time, and
   `/decision-assurance:setup clear` resets it.

The name is only how the plugin addresses the user and what it suggests for
`--approved-by`. It approves nothing: pins and lessons are still approved by the person,
typing the command. Never type it for them. When "the user" is kept, those commands
and a correction's `--confirmed-by` still take the person's own name: "the user", a
placeholder and the name of an assistant or a tool are refused there.
