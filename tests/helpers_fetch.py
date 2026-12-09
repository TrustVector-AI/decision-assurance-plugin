"""Test helper: give each verdict the hash of the saved file its quote is in, as a
skill does when it writes a report."""

from pathlib import Path

from schemas.verdict import EVIDENCE_VERDICTS
from scripts import selfcheck

_LABELS = {label.value for label in EVIDENCE_VERDICTS}


def stamp(fetched: Path, verdicts: list[dict]) -> list[dict]:
    """Fill fetch_file and fetch_sha256 where a verdict has a quote that is in a saved
    file and says nothing about its fetch. A verdict that sets either key is left alone."""
    pages = selfcheck.read_pages(fetched) if fetched.is_dir() else []
    for verdict in verdicts:
        if verdict.get("verdict") not in _LABELS or not verdict.get("quote"):
            continue
        if "fetch_sha256" in verdict or "fetch_file" in verdict:
            continue
        holders = selfcheck.pages_with(verdict["quote"], pages)
        if holders:
            verdict["fetch_file"] = str(holders[0].path.relative_to(fetched))
            verdict["fetch_sha256"] = selfcheck.file_hash(holders[0].path)
    return verdicts
