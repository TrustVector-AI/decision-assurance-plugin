# Getting started

## What you need

- [Claude Code](https://claude.com/claude-code).
- Python 3.13 and [`uv`](https://docs.astral.sh/uv/). The plugin's Python runs with
  `uv run`, which creates the environment the first time, so `uv` must be installed
  before your first run. There is no separate `uv sync` step for an installed copy.
- Optional: the GitHub CLI (`gh`), signed in, if you want the Regulatory Watch to read
  issues on FedRAMP's public repositories.

## Install

### From the marketplace (recommended)

In Claude Code:

```text
/plugin marketplace add TrustVector-AI/decision-assurance-plugin
/plugin install decision-assurance@decision-assurance
```

Restart Claude Code. The plugin now loads in every session. The first command that
needs Python creates its environment with `uv run`; that first run takes a little
longer.

To find the installed plugin folder (the examples are in it), run
`claude plugin list --json` in a terminal and read the `installPath` of
`decision-assurance@decision-assurance`. The folder is replaced on every update, so
keep nothing of your own in it. To run the scripts from a terminal, a clone is the
better place.

### From a clone

```bash
git clone https://github.com/TrustVector-AI/decision-assurance-plugin.git
cd decision-assurance-plugin
uv sync
uv run pytest -q          # optional: the test suite, about two minutes
claude --plugin-dir "$PWD"
```

`--plugin-dir` loads the plugin for that session only. To load a clone in every
session, add the clone as a marketplace and install from it instead:

```text
/plugin marketplace add /path/to/decision-assurance-plugin
/plugin install decision-assurance@decision-assurance
```

## Choose where your history is kept

The plugin keeps what it learns: lessons you approve, a log of its self-checks, eval
history, and Regulatory Watch state. That goes in a **state folder**.

An installed copy is replaced on every update, so tell the plugin where to keep its
state. Add this to `~/.claude/settings.json` (create the folder first):

```json
{
  "env": {
    "DA_STATE_DIR": "/absolute/path/to/decision-assurance-state"
  }
}
```

`DA_STATE_DIR` must be an absolute path (`~` is expanded) to a folder outside the
installed copy. Until a state folder is set, an installed copy does not write the
learning log or the review note at all.

In a clone you can skip this: create a `.state/` folder inside the clone and the
plugin uses it automatically. `.state/` is git-ignored, so your history is never
committed. [Privacy and state](concepts/privacy-and-state.md) has the details.

## Run setup

```text
/decision-assurance:setup
```

Setup:

1. **Checks the machine** (`uv`, the Python packages, the state folder) and prints
   the fix for anything missing. It installs nothing itself.
2. **Asks what to call you.** The skills ask "the user" to approve pins and lessons
   and to confirm some verdicts. You can keep "the user" or give your name. Change it
   later with `/decision-assurance:setup <name>`, or reset it with
   `/decision-assurance:setup clear`. Either way, approving a pin or a lesson and
   confirming a correction take your own name on the command: a placeholder, "the
   user" or the name of an assistant or a tool is refused there.
3. **Offers the add-on libraries** (SOC 2, ISO, privacy law, EU AI Act and others).
   All are off until you choose. See [Add-on libraries](libraries.md).

## Your first run

The quickstart record is the smallest complete example: two options, two cost models
and two claims, all placeholders. From the folder where you want the reports:

```text
/decision-assurance:assure /full/path/to/examples/quickstart/decision.yaml --fast
```

`--fast` skips the independent re-check, so the run takes a few minutes. Sources are
still fetched live. (The Monte Carlo simulation is separate: it runs only when you
ask for it, and never with `--fast`.)

The run writes `reports/example-sprint/` in your working folder:

| File | What it is |
| --- | --- |
| `summary.md` | One page: the recommendation, the questions worth asking first, failed claims, unanchored costs, red flags |
| `brief.md` | A CFO brief of up to 1,500 words, assembled only from the reports below |
| `factcheck.md`, `factcheck.json` | One verdict per claim, with source, date and quote |
| `cost-roi.md` | The cost and ROI check, per option |
| `decision.md`, `decision.json` | Expected value, value of information, switch points, options matrix |
| `fetched/` | The official pages as fetched in this run, which the quotes come from |

Because the quickstart record is all placeholders, its two claims come back
*Unverifiable* and every figure is an example. That is the expected result. The
[walkthroughs](walkthroughs/README.md) show richer records.

## Write your own record

Copy `examples/quickstart/` and replace every `EXAMPLE` value. Check it as you go,
from the plugin folder (a clone, or the installed folder), with the full path of
your record:

```bash
cd /path/to/decision-assurance-plugin
uv run python -m schemas.validate decision /full/path/to/your/decision.yaml
```

Or ask Claude to "validate this decision record", and it runs the same check.

Leave a value `null` when you do not know it yet. The run then stops before any
math, says exactly what is missing, and still fact-checks the claims. See
[Decision records](concepts/decision-records.md) and
[Cost models](concepts/cost-models.md).

## Keep it up to date

```text
/plugin marketplace update decision-assurance
/plugin update decision-assurance@decision-assurance
```

From a terminal the same two steps are `claude plugin marketplace update
decision-assurance` and `claude plugin update decision-assurance@decision-assurance`.

Restart Claude Code after an update. Your state folder and your settings are outside
the plugin, so an update never touches them. Two things inside the plugin folder do
not carry over: the Python environment, which `uv run` creates again on the next
run, and the path in a launchd job you filled in from `watch/launchd/`, which you
fill in again. If you have run `/registry-refresh`, your state folder holds its own
copy of the source registry and that copy stays in use after an update; see
[Privacy and state](concepts/privacy-and-state.md).
