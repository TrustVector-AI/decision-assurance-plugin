"""Checks on a whole fact-check report that need the source registry.

The Verdict schema checks one verdict's own fields. These checks ask whether the
source a verdict names is one it may rest on: a registry entry, on that entry's host,
at the tier the registry gives it, not a mirror, not a superseded page.

Each problem is {"code", "where", "message"}.
"""

from __future__ import annotations

import posixpath
from urllib.parse import unquote, urlsplit

from schemas.registry import NEVER_CITED, SourceRegistry
from schemas.verdict import EVIDENCE_VERDICTS, FactCheckReport, VerdictLabel, url_host

VERDICT_TIERS = {"T1", "T2", "T3", "T4", "T5"}
NEEDS_USER = (VerdictLabel.DISPUTED, VerdictLabel.UNVERIFIABLE, VerdictLabel.PARTIALLY_SUPPORTED)
# Entries that support a rate or an estimating method, never a requirement. A numeric or
# methodology claim may rest on one, and its verdict then carries this tier: like T4 it
# is evidence for a finding, not for a requirement.
RATE_OR_METHOD = ("rate-anchor", "method")
RATE_OR_METHOD_TIER = "T4"
NUMBER_CLAIMS = ("numeric", "methodology")


# A user-supplied copy of a source (scripts/libraries.py) is saved for a run as
# fetched/<entry-id>.user-copy.<ext> (.txt as the skill writes it).
USER_COPY_SUFFIX = ".user-copy.txt"
USER_COPY_MARK = ".user-copy."

def problem(code: str, where: str, message: str) -> dict:
    return {"code": code, "where": where, "message": message}


def host(url: str) -> str:
    name = url_host(url)
    return name[4:] if name.startswith("www.") else name


def _key(url: str) -> str:
    """A URL reduced to host and path, for prefix comparison: the host as a browser
    reads it (no port, no user name, no `www.`), the path with `//`, `/./` and `/../`
    resolved. A GitHub repository is one place whether it is read at github.com or at
    raw.githubusercontent.com, and its owner and name are not case-sensitive."""
    try:
        parts = urlsplit(url.strip())
        name = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    name = name[4:] if name.startswith("www.") else name
    path = posixpath.normpath("/" + unquote(parts.path).lstrip("/")).strip("/")
    if name in ("github.com", "raw.githubusercontent.com"):
        name, path = "github.com", path.lower()
    return f"{name}/{path}" if path else name


def under(url: str, base: str) -> bool:
    mine, theirs = _key(url), _key(base)
    return bool(theirs) and (mine == theirs or mine.startswith(theirs + "/"))


def part_of(url: str, entry) -> bool:
    """The page is at, or below, one of the entry's own addresses."""
    return any(under(url, base) for base in [entry.url, *entry.other_urls])


def registry_hosts(registry: SourceRegistry) -> dict[str, set[str]]:
    return {entry.id: {host(url) for url in [entry.url, *entry.other_urls]}
            for entry in registry.entries}


def report_problems(report: FactCheckReport, registry: SourceRegistry,
                    claim_types: dict[str, str] | None = None) -> list[dict]:
    """`claim_types` is each record claim's type by id, when the record is at hand."""
    found: list[dict] = []
    hosts = registry_hosts(registry)
    every_host = set().union(*hosts.values()) if hosts else set()
    never = [entry for entry in registry.entries if entry.tier in NEVER_CITED]
    for verdict in report.verdicts:
        where = f"claim {verdict.claim_id}"
        entry = (registry.entry(verdict.source_id)
                 if verdict.source_id and registry.has(verdict.source_id) else None)

        if entry is not None and entry.tier in NEVER_CITED:
            found.append(problem(
                "never-cited", where,
                f"claim {verdict.claim_id}: registry entry {entry.id} {NEVER_CITED[entry.tier]}"))
        elif verdict.url:
            for other in never:
                if part_of(verdict.url, other):
                    found.append(problem(
                        "never-cited", where,
                        f"claim {verdict.claim_id}: the page is part of registry entry "
                        f"{other.id}, which {NEVER_CITED[other.tier]}"))
                    break

        # A stand-in is a stand-in by where the page is, whatever source_id says.
        stand_in = entry if entry is not None and entry.fallback_for else next(
            (other for other in registry.entries
             if other.fallback_for and verdict.url and part_of(verdict.url, other)), None)
        if stand_in is not None and verdict.check_status != "needs user confirmation":
            found.append(problem(
                "fallback-unconfirmed", where,
                f"registry entry {stand_in.id} stands in for {stand_in.fallback_for} "
                "when that source cannot be reached, so the verdict waits on the user's confirmation "
                "(check_status: needs user confirmation)"))

        from_copy = USER_COPY_MARK in str(verdict.fetch_file or "").replace("\\", "/").rsplit("/", 1)[-1]
        if (entry is not None and verdict.verdict in EVIDENCE_VERDICTS
                and (from_copy or (entry.user_copy and entry.access != "ok"))
                and verdict.check_status != "needs user confirmation"):
            found.append(problem(
                "user-copy-unconfirmed", where,
                f"the verdict rests on the user's own copy of {entry.id} (its full text is not "
                "public, or the site cannot be read by a fetch), so it waits on the user's "
                "confirmation (check_status: needs user confirmation)"))

        if verdict.verdict in EVIDENCE_VERDICTS:
            name = host(verdict.url)
            if not verdict.source_id:
                found.append(problem("no-source-id", where,
                                     "An evidence verdict names the registry entry it rests on."))
            elif entry is None:
                found.append(problem("unknown-source-id", where,
                                     f"'{verdict.source_id}' is not a registry id."))
            else:
                if name not in hosts[entry.id]:
                    code = "host-of-another-entry" if name in every_host else "host-not-in-registry"
                    found.append(problem(
                        code, where,
                        f"{name} is not a host of registry entry {entry.id}. A verdict rests "
                        "on an official registry source, named correctly, or it is "
                        "Unverifiable."))
                elif not part_of(verdict.url, entry):
                    owner = next((other for other in registry.entries
                                  if other.id != entry.id and part_of(verdict.url, other)), None)
                    if owner is not None:
                        found.append(problem(
                            "url-of-another-entry", where,
                            f"The page is not under any address of registry entry {entry.id}; it is "
                            f"part of registry entry {owner.id}. Name the entry the page belongs "
                            "to, with that entry's tier."))
                if entry.tier in VERDICT_TIERS and verdict.tier != entry.tier:
                    found.append(problem(
                        "tier-mismatch", where,
                        f"The verdict says tier {verdict.tier}; the registry gives {entry.id} "
                        f"tier {entry.tier}. The tier comes from the registry."))
                elif entry.tier in RATE_OR_METHOD:
                    kind = (claim_types or {}).get(verdict.claim_id)
                    if kind is not None and kind not in NUMBER_CLAIMS:
                        found.append(problem(
                            "rate-or-method-source", where,
                            f"Registry entry {entry.id} is a {entry.tier} entry: it supports a rate "
                            f"or an estimating method, not a requirement. A {kind} claim cannot "
                            "rest on it. Find the official source that states the requirement, or "
                            "the verdict is Unverifiable."))
                    elif kind is None or verdict.tier != RATE_OR_METHOD_TIER:
                        found.append(problem(
                            "tier-mismatch", where,
                            f"The verdict says tier {verdict.tier}; the registry gives {entry.id} "
                            f"the kind {entry.tier}, which is not one of the tiers T1 to T5. "
                            + ("Only a numeric or methodology claim can rest on such an entry, and "
                               "this report does not say what kind of claim this is: check it with "
                               "the record (`selfcheck factcheck --decision <record>`)."
                               if kind is None else
                               f"A {kind} claim that rests on one records tier {RATE_OR_METHOD_TIER}.")))
            gap = abs((verdict.retrieved_at.date() - report.sources_checked_on).days)
            if gap > 1:
                found.append(problem(
                    "retrieved-not-this-run", where,
                    f"retrieved_at is {verdict.retrieved_at.date()}, but the report says "
                    f"sources were checked on {report.sources_checked_on}. A verdict needs "
                    "a page fetched in this run: fetch it again."))
            if verdict.verdict in (VerdictLabel.SUPPORTED, VerdictLabel.PARTIALLY_SUPPORTED):
                for other in registry.entries:
                    if any(under(verdict.url, old) for old in other.supersedes):
                        found.append(problem(
                            "superseded-page", where,
                            f"The page is one that registry entry {other.id} supersedes. A "
                            "claim that matches only a superseded page is Outdated."))
                        break

        status = verdict.check_status
        if status == "machine-checked" and (verdict.verdict in NEEDS_USER or verdict.source_changed
                                            or verdict.verdict == VerdictLabel.ASSUMPTION_OWNED):
            found.append(problem(
                "status-mismatch", where,
                f"check_status is machine-checked, but '{verdict.verdict.value}'"
                + (" with a changed source" if verdict.source_changed else "")
                + " is not a machine-checked result."))
        if status == "assumption" and verdict.verdict in EVIDENCE_VERDICTS:
            found.append(problem("status-mismatch", where,
                                 "check_status is 'assumption' on a verdict about a source."))
        if verdict.verdict == VerdictLabel.ASSUMPTION_OWNED and status == "needs user confirmation":
            found.append(problem("status-mismatch", where,
                                 "An Assumption-owned verdict has check_status 'assumption'."))
    return found
