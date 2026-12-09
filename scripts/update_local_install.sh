#!/bin/sh
# Refresh the installed copy of this plugin from this repo (local marketplace).
# Bump the version in .claude-plugin/plugin.json and commit first: the installed copy is
# keyed by version. Then run:  sh scripts/update_local_install.sh  (from any folder)
# The installer copies the whole folder, so this removes the copied state and reports:
# the installed copy reads and writes state where DA_STATE_DIR points.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
VERSION=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['version'])" "$HERE/.claude-plugin/plugin.json")
claude plugin marketplace update decision-assurance
claude plugin update decision-assurance@decision-assurance
COPY="$HOME/.claude/plugins/cache/decision-assurance/decision-assurance/$VERSION"
if [ -d "$COPY" ]; then
  rm -rf "$COPY/.state" "$COPY/reports" "$COPY/.pytest_cache"
  echo "installed copy: $COPY (state, reports and caches removed)"
else
  echo "installed copy not found at $COPY: nothing was removed. If the plugin is installed"
  echo "under another marketplace name or version, remove .state and reports from that copy by hand."
fi
echo "state folder: ${DA_STATE_DIR:-not set; set DA_STATE_DIR in ~/.claude/settings.json env}"
echo "Restart Claude Code to load the new version."
