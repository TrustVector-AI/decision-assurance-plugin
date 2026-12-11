# The state folder

What the plugin learns and what the watch has seen must outlast the session. The
scripts write all of it to one folder, the **state folder** (`scripts/state.py`). It
has the plugin's layout:

| What | Where in the state folder |
|---|---|
| Lessons, proposed and approved | `references/lessons.yaml` |
| Learning log and review notes | `reports/_learning/` |
| Eval score history | `evals/history.jsonl` |
| Per-lesson ablation (eval runs with and without each lesson) | `evals/ablation.jsonl` |
| Re-verified source registry | `references/source-registry.yaml` |
| Watch state, inbox, downloaded releases, diffs, digests, pins | `watch/` |
| Which add-on libraries are on, personal libraries, supplied copies | `libraries.yaml`, `my-libraries/`, `library-copies/` |

## Which folder it is

The scripts pick the state folder in this order:

1. the folder named by the environment variable `DA_STATE_DIR`, when it is set;
2. otherwise a `.state/` folder inside the plugin folder, when there is one (it is
   git-ignored, so a clone keeps its own state there);
3. otherwise the plugin folder itself.

`python3 -m scripts.state` reports which one is in use; `python3 -m scripts.state --dir`
prints only its path.

`DA_STATE_DIR` must be an absolute path (`~` is expanded). A relative path, a file, or
a folder inside an installed copy of the plugin is reported as a problem (exit 2).
`DA_NO_LOCAL_STATE` set to `1`, `true`, `yes` or `on`, in any case, ignores `.state/`.
Until a state folder is set, an installed copy does not write the learning log or the
review note at all.

An installed copy of the plugin is replaced on every update and may be read-only, so
anything saved inside it is lost. That is why the third case is safe only in a clone
of the repository, and why an installed copy needs `DA_STATE_DIR`.

## Before the first script of a run

1. From the plugin root, run `python3 -m scripts.state`.
   - **Exit 0**: the state will be kept. Carry on.
   - **Exit 2**: it would not be kept (an installed copy with `DA_STATE_DIR` unset; a
     `DA_STATE_DIR` that is a relative path, a file or a folder inside an installed
     copy; or a state folder that is missing or read-only). Go to step 2.
2. **Use the folder the user names.** If the user has said in this conversation where
   the plugin's state should go, use that folder. It must exist and be writable; if
   it is missing, ask before creating it. Start every command of this run with:

   ```
   DA_STATE_DIR=<that folder, as an absolute path>
   ```

   Each shell call starts fresh, so the prefix goes on every command. Run
   `python3 -m scripts.state` once with it to confirm exit 0.
3. **If the user has named no folder**, do not choose one for them, and never point
   `DA_STATE_DIR` at a temporary folder. Tell them, in one or two lines:
   - that this run's lessons and watch state are not kept, and its learning log is
     not written;
   - how to fix it for every session: create a folder, name it in
     `~/.claude/settings.json`, and restart Claude Code:

     ```json
     { "env": { "DA_STATE_DIR": "/absolute/path/to/decision-assurance-state" } }
     ```

   Then:
   - A fact check, a cost check, a decision tree and `/assure` carry on. Their reports
     go to the user's working folder as always; only the learning log of this run is
     not written.
   - Regulatory Watch, `/registry-refresh` and `/learn-review` produce nothing but
     state, and without a state folder it would be saved inside the installed copy.
     Do not run them: stop and say why.
4. If the plugin folder is read-only, `uv run` cannot create its environment there.
   Add `UV_PROJECT_ENVIRONMENT="$HOME/.cache/decision-assurance-venv"` to the same
   prefix: it keeps uv's environment outside the plugin folder.

## Where the digest and patch go

Regulatory Watch writes the digest and patch to `<state>/watch/digests/`, where
`<state>` is what `python3 -m scripts.state --dir` prints (with the same prefix).

## What does not move

Decision reports still go to `reports/<decision_id>/` in the folder the user is working in.
Shipped files that use does not change (skills, schemas, eval cases) are read
from the plugin. Lessons, pins, the registry and the feeds are read from the state
folder when it has its own copy, else from the plugin, and are always written to the
state folder.

**The registry in the state folder takes the place of the shipped one.** Once
`/registry-refresh` has written `<state>/references/source-registry.yaml`, every
skill reads that copy, including after the plugin is updated with a newer registry.
To go back to the registry the plugin ships, the user deletes (or renames) that
file; the next refresh writes a new copy from the shipped one.
