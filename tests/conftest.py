"""Test-wide settings: never read a person's own state or settings."""

import os
import tempfile

# A personal copy keeps its pins, lessons and history in .state/ (scripts/state.py), or
# wherever DA_STATE_DIR points (a user may set it for every session, in Claude Code's
# settings). The tests describe the plugin as shipped, so they ignore both; a test that
# needs a state folder sets DA_STATE_DIR itself.
os.environ["DA_NO_LOCAL_STATE"] = "1"
os.environ.pop("DA_STATE_DIR", None)
# The approver name lives in ~/.config/decision-assurance; point it at an empty folder.
os.environ["DA_CONFIG_DIR"] = tempfile.mkdtemp(prefix="da-test-config-")
