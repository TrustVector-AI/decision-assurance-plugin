# Running the Regulatory Watch every day (macOS launchd)

`regulatory-watch.plist.template` runs `scripts/watch_fetch.py` once a day at
06:47 local time. The job is **not** loaded by the build. Loading it is your decision.

What the job does: polls the feeds and pages in `watch/feeds.yaml`, by HTTPS GET, to
the hosts in `allowed_hosts` only. It writes new items to `watch/inbox/YYYY-MM-DD.json`
and its state to `watch/state.json`, both in the state folder, and its two log files
to `watch/logs/` in the plugin folder. It changes nothing else: no registry entry, no
pinned release, no eval answer key. Reading the inbox and deciding what it means is
the `/regulatory-watch` command, which you run yourself.

The first line of every run in `watch.out.log` names the feeds file that was read. If
your state folder has its own `watch/feeds.yaml`, that file is the one used, and the
line says it is not the plugin's own: its `allowed_hosts` decide which hosts are
contacted.

## Load it

The plist is a template: fill in the plugin folder, then load it. From the plugin
folder, write the plist (this works for any folder name, including one with `&`, `|`
or spaces in it):

```bash
/usr/bin/python3 - > ~/Library/LaunchAgents/local.decision-assurance.regulatory-watch.plist <<'PY'
import os
from xml.sax.saxutils import escape
with open("watch/launchd/regulatory-watch.plist.template", encoding="utf-8") as template:
    print(template.read().replace("__PLUGIN_ROOT__", escape(os.getcwd())), end="")
PY
```

Then load it:

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.decision-assurance.regulatory-watch.plist
```

If your state folder is set by `DA_STATE_DIR` rather than a `.state/` folder in the
plugin folder, add it to the plist under `EnvironmentVariables` before loading.

Run it once now, without waiting for 06:47:

```bash
launchctl kickstart gui/$(id -u)/local.decision-assurance.regulatory-watch
```

Check it:

```bash
launchctl print gui/$(id -u)/local.decision-assurance.regulatory-watch | grep -E "state|last exit code"
tail -n 20 watch/logs/watch.out.log      # from the plugin folder
```

Exit codes: `0` no news, `10` news found, `1` an error (see `watch.err.log`). launchd
reports any non-zero code as a failed run, so "last exit code = 10" means there is
news to read, not that the job is broken.

## Unload it

```bash
launchctl bootout gui/$(id -u)/local.decision-assurance.regulatory-watch
rm ~/Library/LaunchAgents/local.decision-assurance.regulatory-watch.plist
```

## Things to know

- **The copy in `~/Library/LaunchAgents` is the one launchd reads.** It is the only
  file this component puts outside the project folder, and only when you copy it
  there. If you change the plist, copy it again and bootout/bootstrap.
- **The folder must be there.** If the plugin lives on an external volume that is not
  mounted at 06:47 the run fails and nothing is lost; the next run
  picks up everything it missed, because the feeds keep their history.
- **macOS may ask for permission.** A background job reading a removable volume can
  be blocked by privacy controls. If `watch.err.log` shows "Operation not permitted",
  allow `/usr/bin/python3` under System Settings, Privacy & Security, Files and
  Folders (Removable Volumes), or Full Disk Access.
- **A missed day is caught up.** If the Mac is asleep at 06:47, launchd runs the job
  when it wakes.
- **The optional GitHub step is off under launchd by default.** launchd's PATH does
  not include Homebrew, so `gh` is not found and the step is skipped silently. Issues
  are still read whenever you run `/regulatory-watch` or the script from a terminal
  where `gh auth status` succeeds. That step uses your GitHub sign-in to read public
  issues; nothing is written. Both `gh` calls name github.com (`--hostname github.com`),
  so a sign-in to any other GitHub host is never used.
- **Python.** The job uses `/usr/bin/python3`. The script needs only the standard
  library, so it does not depend on the project's virtual environment.
