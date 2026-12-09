"""Setup check: is this machine ready to run the plugin? Standard library only, so it
runs before the dependencies are installed.

    python3 -m scripts.doctor          # human-readable; exit 0 ready, 1 not ready
    python3 -m scripts.doctor --json

It checks the Python version, `uv`, the packages, the state folder and the approver
setting, and says how to fix each problem. It installs and changes nothing.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = (3, 13)
PACKAGES = {"pydantic": "pydantic", "yaml": "PyYAML", "openpyxl": "openpyxl"}


def _venv_python() -> Path | None:
    for candidate in (ROOT / ".venv" / "bin" / "python", ROOT / ".venv" / "Scripts" / "python.exe"):
        if candidate.exists():
            return candidate
    return None


def _missing_in(python: Path) -> list[str] | None:
    code = ("import importlib.util,json;print(json.dumps([m for m in %r "
            "if importlib.util.find_spec(m) is None]))" % list(PACKAGES))
    try:
        out = subprocess.run([str(python), "-c", code], capture_output=True, text=True, timeout=60)
        return json.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def checks() -> list[dict]:
    found = []
    uv = shutil.which("uv")
    found.append({"check": "uv", "ok": bool(uv), "detail": uv or "not found",
                  "fix": None if uv else "Install uv: https://docs.astral.sh/uv/getting-started/installation/"})

    venv = _venv_python()
    if venv is not None:
        missing = _missing_in(venv)
        ok = missing == []
        found.append({"check": "packages (.venv)", "ok": ok,
                      "detail": "all installed" if ok else f"missing: {', '.join(PACKAGES[m] for m in missing or [])}"
                      if missing is not None else "the .venv Python did not run",
                      "fix": None if ok else f'cd "{ROOT}" && uv sync'})
    else:
        here = sys.version_info[:2]
        found.append({"check": "Python", "ok": here == PYTHON,
                      "detail": f"{here[0]}.{here[1]} (this shell); the plugin needs {PYTHON[0]}.{PYTHON[1]}",
                      "fix": None if here == PYTHON else f'cd "{ROOT}" && uv sync   (uv fetches Python {PYTHON[0]}.{PYTHON[1]})'})
        missing = [m for m in PACKAGES if importlib.util.find_spec(m) is None]
        found.append({"check": "packages", "ok": not missing,
                      "detail": "all installed" if not missing else f"no .venv; missing: {', '.join(PACKAGES[m] for m in missing)}",
                      "fix": None if not missing else f'cd "{ROOT}" && uv sync'})


    try:
        code = subprocess.run([sys.executable, "-m", "scripts.state"], cwd=ROOT,
                              capture_output=True, text=True, timeout=60)
        report = json.loads(code.stdout)
        ok = code.returncode == 0
        detail = f"{report['state_dir']} ({report['set_by']})"
        if report.get("problems"):
            detail += "; " + "; ".join(report["problems"])
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        ok, detail = False, f"could not run scripts.state: {exc}"
    found.append({"check": "state folder", "ok": ok, "detail": detail,
                  "fix": None if ok else "Set DA_STATE_DIR as references/state.md says."})

    from scripts import approver
    now = approver.state()
    found.append({"check": "approver", "ok": True,
                  "detail": (f"{now['name']}" if now["set"] else
                             "'the user' (" + ("kept by choice" if now["asked"] else "not asked yet") + ")"),
                  "fix": None if now["asked"] else
                  'Optional: python3 -m scripts.approver set "<your name>", or keep-default'})
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts.doctor", description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    found = checks()
    ready = all(item["ok"] for item in found)
    if args.json:
        print(json.dumps({"ready": ready, "plugin_root": str(ROOT), "checks": found}))
    else:
        print(f"decision-assurance at {ROOT}: {'ready' if ready else 'NOT ready'}")
        for item in found:
            print(f"  [{'ok' if item['ok'] else '!!'}] {item['check']}: {item['detail']}")
            if item["fix"]:
                print(f"       fix: {item['fix']}")
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
