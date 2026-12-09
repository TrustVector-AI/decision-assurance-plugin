# How the plugin learns

The plugin does not get better by guessing. It learns from two things: its own
self-checks, and your corrections. Nothing it learns takes effect until you approve
it: that holds for every lesson, whether it only adds a caution or changes the
method.

## 1. It reads its lessons first

Each skill starts by running `scripts.learn brief <skill>`, which lists the lessons in
force for that skill (the ones you have approved) and, separately, every lesson that
is not in force: the ones still waiting for you, and any lesson the lessons file marks
approved under a name that is not a person's, which the skill reports to you. The
skill applies only the lessons in force. A lesson is a mistake
made before, with the rule that prevents it. A new install has no lessons; each user
builds their own.

## 2. It checks its output before you see it

Before handing over, each skill runs `scripts.selfcheck` on what it wrote. The checks
are mechanical, for example:

- every quote appears in the page saved during the run;
- every figure in a report is one the engine or the inputs produced;
- the recommended option is the one the engine found;
- every failed claim from the fact check is named in the decision report;
- a verdict on a copy you supplied is marked as waiting for you.

The skill fixes what it can, at most twice. Anything still wrong goes at the top of
the report under **Self-check problems**, and is the first thing it tells you.

## 3. It records your corrections

When you correct a result, the skill records why the report misled you
(`scripts.learn correct`) and may propose a lesson. The record carries your own name:
if you have not set one, the skill asks for it and does not make one up. A proposed lesson is recorded
and waits: it changes nothing until you approve it. Over time, patterns appear: the
same self-check failing, the same kind of claim going wrong.

## 4. You review and approve

`/decision-assurance:learn-review` shows the eval score trend, recurring self-check
problems, your corrections, and the forecast track record, then proposes lessons,
eval cases and skill edits. It changes nothing by itself. A lesson takes effect only
when a person approves it by name. You run the command yourself, from the plugin
folder; the skills are told never to run it for you:

```bash
uv run python -m scripts.learn approve L-001 --approved-by "<your name>"
uv run python -m scripts.learn retire L-001 --approved-by "<your name>"   # withdraw a lesson
```

Replace `<your name>` with your own name. A placeholder, "the user" or the name of an
assistant or a tool is refused.

## Evals

`evals/` holds cases with answer keys: claims whose right verdict is known, cost
models with known red flags. They measure whether a change to a skill made it better
or worse. Answer keys, like lessons, change only with your approval.

The detailed rules are in [references/learning.md](../../references/learning.md).
