"""Self-checks: mechanical tests a skill runs on its own output before the user sees it.

    uv run python -m scripts.selfcheck factcheck reports/<id>/factcheck.json \
        [--decision <record.yaml>] [--fetched <dir>] [--fast]
    uv run python -m scripts.selfcheck cost reports/<id>/cost-roi.md --against <cost.yaml>
    uv run python -m scripts.selfcheck decision reports/<id>/decision.md \
        --against <decision.yaml> <cost.yaml> ...
    uv run python -m scripts.selfcheck digest watch/digests/<date>.md \
        --patch watch/digests/<date>.patch --against watch/fedramp-rules-diff watch/ism-diff
    uv run python -m scripts.selfcheck numbers <report.md> --skill <skill> --against <files>
    uv run python -m scripts.selfcheck brief reports/<id>/brief.md --against <decision.yaml> <cost.yaml>
    uv run python -m scripts.selfcheck pages reports/<id>/fetched

Length limits are checks, not guidance: the CFO brief is at most 1,500 words and the
executive summary of cost-roi.md at most 350 words and 47 figures.

`cost` and `decision` read every result file saved beside the report (the JSON, YAML
and text files in the report's folder) and whatever `--against` adds. Figures in the
report must come from one of them. Saved pages under fetched/ are not among them: a
number on a fetched page does not vouch for a figure in a report.

Each one lists problems with a code, a place and what to do. A problem is fixed in the
output (fetch again, quote again, take the figure from the engine, or fall back to the
cautious result) and the check is run again. It is never fixed by loosening a result.

Every run is written to the event log so recurring problems can become lessons.
No network access. Exit codes: 0 clean, 2 problems found, 1 could not run.
"""

from __future__ import annotations

import argparse
import datetime
import glob
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import yaml

from schemas import yamlsafe
from pydantic import ValidationError

from schemas.registry import DEFAULT_REGISTRY, SourceRegistry, load_registry
from schemas.report_checks import host, registry_hosts, report_problems
from schemas.verdict import EVIDENCE_VERDICTS, FactCheckReport, VerdictLabel, url_host, word_count
from scripts import extract_text, learn, status_rule

ROOT = Path(__file__).resolve().parent.parent
SKILL_OF = {"factcheck": "fact-check", "cost": "cost-roi-verify", "decision": "decision-tree",
            "digest": "regulatory-watch", "brief": "decision-tree", "pages": "fact-check"}
# Length limits. A report over a limit fails its self-check; it is cut, not excused.
BRIEF_MAX_WORDS = 1500        # the CFO brief: three pages at about 500 words a page
SUMMARY_MAX_WORDS = 350       # the executive summary of cost-roi.md
SUMMARY_MAX_FIGURES = 47
WATCH_TYPES = ("Rule or control change", "Deadline/date change", "Open RFC", "RFC outcome",
               "Program change", "Informational")
TEXT_SUFFIXES = {".txt", ".md", ".json", ".html", ".htm", ".xml", ".yaml", ".yml", ".csv", ""}
MAX_FILE_BYTES = 20_000_000
FIRST_LINE = re.compile(r"^Sources checked on \d{4}-\d{2}-\d{2}\.$")


def problem(code: str, where: str, message: str) -> dict:
    return {"code": code, "where": where, "message": message}


# ---------------------------------------------------------------- text helpers

_PUNCT = str.maketrans({"‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"', "„": '"',
                        "–": "-", "—": "-", "‐": "-", "‑": "-", "−": "-", "­": None})


# The one normaliser a quote and a saved page both go through before they are compared.
# Change NORMALISER_VERSION whenever what it does changes.
NORMALISER_VERSION = "selfcheck-normalise/2"
_INVISIBLE = {ord(char): None for char in "\u200b\u200c\u200d\u2060\ufeff"}
_INVISIBLE[0xA0] = " "      # NFKC already makes a no-break space a space; kept explicit
_MD_LINK = re.compile(r"\[([^\]\n]*)\]\([^)\s]*\)")       # [text](url) -> text
_MD_MARKS = re.compile(r"\*\*|__|`")                        # bold, and code marks
_MD_LINE_START = re.compile(r"^[ \t]*(?:#{1,6}[ \t]+|(?:>[ \t]?)+|[-*+][ \t]+)", re.M)
_HYPHEN_BREAK = re.compile(r"(\w)-[ \t]*\n\s*(\w)")


def _clean(text: str) -> str:
    """Characters and markdown, line breaks kept: NFKC; curly quotes and dashes to ASCII;
    zero-width characters dropped and a no-break space made a space; `**`, `__` and
    backticks dropped, a heading, quote or list mark at the start of a line dropped,
    and a [text](url) link read as its text."""
    text = unicodedata.normalize("NFKC", text).translate(_PUNCT).translate(_INVISIBLE)
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_MARKS.sub("", text)
    return _MD_LINE_START.sub("", text)


def _flat(text: str) -> str:
    """Every run of whitespace one space, and case folded."""
    return " ".join(text.split()).casefold()


def squash(text: str) -> str:
    """Normalise the things that differ between a page and a copy of it (version
    NORMALISER_VERSION): unicode forms, curly quotes, dash variants, invisible
    characters, markdown marks, every run of whitespace, and case."""
    return _flat(_clean(text))


def page_variants(text: str) -> tuple[str, str]:
    """The page through the same normaliser as squash. A word broken over a line as
    'certifi-<newline>cation' may be one word or a real hyphen: try both readings."""
    text = _clean(text)
    return _flat(_HYPHEN_BREAK.sub(r"\1\2", text)), _flat(_HYPHEN_BREAK.sub(r"\1-\2", text))


# A quote is one unbroken passage. An ellipsis lets two true fragments be joined into a
# sentence the page never wrote, so a quote that has one is refused (check_factcheck).
_ELLIPSIS = re.compile(r"\.\s?\.\s?\.|…")
MIN_QUOTE_WORDS = 2      # a listing's status ("<Program> Certified") is two words
MIN_QUOTE_CHARS = 12
_WORD_CHAR = re.compile(r"\w")


def has_ellipsis(quote: str) -> bool:
    return bool(_ELLIPSIS.search(quote) or _ELLIPSIS.search(squash(quote)))


def quote_segments(quote: str) -> list[str]:
    """The passage to look for: the whole quote, never parts of it."""
    whole = squash(quote).strip(" \"'")
    return [whole] if whole else []


def find_whole(text: str, passage: str, start: int = 0) -> int:
    """Where the passage occurs with a word edge at both ends, or -1. 'authorized' is
    not found in 'unauthorized', nor 'annual' in 'annually'."""
    at = text.find(passage, start)
    while at >= 0:
        end = at + len(passage)
        cut_before = at > 0 and _WORD_CHAR.match(text[at - 1]) and _WORD_CHAR.match(passage[0])
        cut_after = end < len(text) and _WORD_CHAR.match(text[end]) and _WORD_CHAR.match(passage[-1])
        if not cut_before and not cut_after:
            return at
        at = text.find(passage, at + 1)
    return -1


# What a fetch tool writes when it answers with its own account of a page instead of
# the page's words. A quote found only in such a reply has not been shown to be verbatim.
_SUMMARY = re.compile(
    r"(?:can(?:'|no)t|unable to|not (?:able|permitted|allowed) to) "
    r"(?:reproduce|provide|share|quote|return|give|display|output|copy|repeat) "
    r"(?:you )?(?:the |this |its )?(?:full|entire|whole|complete|page|content|text|document|"
    r"notice|article|verbatim)|condensed version|truncated to fit|"
    # The reply speaks about itself: "here is a brief summary", "I can give a summary",
    # "I've paraphrased". A page that has the word summary or paraphrase in it does not.
    r"(?:here(?: is|'s)|below is|following is|what follows is|"
    r"\bI (?:can|could|will)(?: only)? (?:give|provide|offer|share)(?: you)?|"
    r"\bI(?:'ve| have) (?:given|provided|prepared|written)(?: you)?) "
    r"(?:a|an|the|my) (?:\w+ ){0,2}summary|"
    r"summar(?:y|ised|ized) (?:version|of the page)|\bparaphrased\b|"
    r"\bI(?:'ve|'ll|'m| have| will| am| can| can't| cannot| won't| will not)\b[^.\n]{0,40}\bparaphras",
    re.I)


class Page:
    def __init__(self, path: Path, text: str):
        self.path = path
        self.paths = [path]          # every file that holds this same text
        self.variants = page_variants(text)
        self.is_summary = bool(_SUMMARY.search(text.translate(_PUNCT)))


def pages_with(quote: str, pages: list[Page]) -> list[Page]:
    """The saved pages in which every part of the quote occurs, in order."""
    segments = quote_segments(quote)
    if not segments:
        return []
    found = []
    for page in pages:
        for text in page.variants:
            position = 0
            for segment in segments:
                at = find_whole(text, segment, position)
                if at < 0:
                    break
                position = at + len(segment)
            else:
                found.append(page)
                break
    return found


NEAR_MATCH_RATIO = 0.95       # shown to a human as a hint; the quote still fails
_NEAR_ANCHORS = 3             # rarest words of the quote looked up on the page
_NEAR_PLACES = 200            # places on the page tried for each of those words
_NEAR_SHIFTS = (-8, -4, 0, 4, 8)
_NEAR_WORD = re.compile(r"\w{3,}")


def near_match(quote: str, pages: list[Page]) -> tuple[float, str, Page] | None:
    """The passage of a saved page closest to a quote that is not on it, as (ratio,
    passage, page), when difflib's ratio reaches NEAR_MATCH_RATIO; else None.

    Only windows around the quote's rarest words are compared, so a 500 KB page costs
    a few hundred comparisons, not one for each character."""
    import difflib
    wanted = " ".join(quote_segments(quote))
    if not wanted:
        return None
    size = len(wanted)
    matcher = difflib.SequenceMatcher(None, autojunk=False)
    matcher.set_seq2(wanted)
    best = None
    for page in pages:
        for text in page.variants:
            words = {match.group(): match.start() for match in reversed(list(_NEAR_WORD.finditer(wanted)))}
            counted = sorted((text.count(word), word) for word in words)
            anchors = [word for count, word in counted if count][:_NEAR_ANCHORS]
            tried = set()
            for word in anchors:
                at, places = text.find(word), 0
                while at >= 0 and places < _NEAR_PLACES:
                    places += 1
                    for shift in _NEAR_SHIFTS:
                        for stretch in _NEAR_SHIFTS:
                            start = max(0, at - words[word] + shift)
                            end = min(len(text), start + size + stretch)
                            if (start, end) in tried or end <= start:
                                continue
                            tried.add((start, end))
                            matcher.set_seq1(text[start:end])
                            if matcher.real_quick_ratio() < NEAR_MATCH_RATIO or matcher.quick_ratio() < NEAR_MATCH_RATIO:
                                continue
                            ratio = matcher.ratio()
                            if ratio >= NEAR_MATCH_RATIO and (best is None or ratio > best[0]):
                                best = (ratio, _whole_words(text, start, end), page)
                    at = text.find(word, at + 1)
    return best


def _whole_words(text: str, start: int, end: int) -> str:
    """text[start:end] widened to whole words at both ends."""
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    while end < len(text) and not text[end].isspace():
        end += 1
    return text[start:end].strip()


def read_pages(folder: Path) -> list[Page]:
    """Saved page text under the folder. A copy of a file already read is not a second
    page, so the same reply saved twice never counts as two replies; the page keeps
    the path of every copy (`paths`)."""
    pages, seen = [], {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        key = squash(text)
        if key in seen:
            seen[key].paths.append(path)
            continue
        seen[key] = Page(path, text)
        pages.append(seen[key])
    return pages


def file_hash(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def saved_files(folder: Path) -> list[Path]:
    """Every saved text file under the folder, copies included."""
    if not folder.is_dir():
        return []
    return [path for path in sorted(folder.rglob("*"))
            if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES
            and path.stat().st_size <= MAX_FILE_BYTES]


def replies_for(source_id: str | None, pages: list[Page]) -> list[Page]:
    """The saved replies for one registry entry: `<id>.txt` and any other file of that
    name in a subfolder (`second/<id>.txt`). A text saved twice is one reply (read_pages)."""
    if not source_id:
        return []
    return [page for page in pages if any(path.stem == source_id for path in page.paths)]


_MONTHS = {name: number for number, names in enumerate(
    ("january jan", "february feb", "march mar", "april apr", "may", "june jun", "july jul",
     "august aug", "september sep sept", "october oct", "november nov", "december dec"), 1)
    for name in names.split()}
_MONTH_WORD = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(
    rf"\b(?P<m1>{_MONTH_WORD})\.?\s+(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y1>\d{{4}})\b"
    rf"|\b(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<m2>{_MONTH_WORD})\.?,?\s+(?P<y2>\d{{4}})\b"
    r"|\b(?P<y3>\d{4})-(?P<m3>\d{2})-(?P<d3>\d{2})\b", re.I)
_MENTIONS_DATE = re.compile(rf"\b(?:{_MONTH_WORD})\b\.?\s+\d|\b(?:19|20)\d{{2}}\b|\bFY\s?\d{{2,4}}\b", re.I)


def dates_in(text: str) -> set[datetime.date]:
    """Full dates (day, month and year) written in the text."""
    found = set()
    for match in _DATE.finditer(text):
        parts = match.groupdict()
        try:
            if parts["y1"]:
                found.add(datetime.date(int(parts["y1"]), _MONTHS[parts["m1"].lower()], int(parts["d1"])))
            elif parts["y2"]:
                found.add(datetime.date(int(parts["y2"]), _MONTHS[parts["m2"].lower()], int(parts["d2"])))
            else:
                found.add(datetime.date(int(parts["y3"]), int(parts["m3"]), int(parts["d3"])))
        except ValueError:
            continue
    return found


# A page served from an approved replay snapshot says so after the closing dashes.
_URL_LINE = re.compile(r"^-{3}\s*(https?://\S+?)\s*-{3}(?:\s*\(replayed snapshot captured [^)]*\))?\s*$", re.M)


def _same_url(a: str, b: str) -> bool:
    def norm(url: str) -> str:
        url = re.sub(r"^https?://(www\.)?", "", url.strip().lower())
        return url.split("#")[0].rstrip("/")
    return norm(a) == norm(b)


def url_sections(path: Path) -> list[tuple[str | None, Page | None]]:
    """A saved file split at its `--- <url> ---` lines: (url, text) per page fetched.
    A file with no such line is one section with no url."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    marks = list(_URL_LINE.finditer(text))
    if not marks:
        return [(None, None)]
    sections = []
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        sections.append((mark.group(1), Page(path, text[mark.end():end])))
    return sections


def _holds_url(path: Path, url: str) -> bool:
    """The saved file holds the page at `url`, or does not say which page it holds."""
    sections = url_sections(path)
    return sections[0][0] is None or any(mark and _same_url(mark, url) for mark, _ in sections)


# A copy the user supplied is saved as <entry-id>.user-copy.<ext>. A file whose name
# says "user copy" in another spelling is still one.
USER_COPY_MARK = ".user-copy"
_USER_COPY_NAME = re.compile(r"user[-_. ]?copy", re.I)


def file_owner(stem: str, known_ids: set[str]) -> str | None:
    """The registry entry a saved file is named for: `<id>`, `<id>.user-copy` or
    `<id>-<anything>`. Where one id begins another (asd-ism, asd-ism-oscal,
    asd-ism-oscal-mirror) the longest id that fits owns the file."""
    fits = [identifier for identifier in known_ids
            if stem == identifier or stem == identifier + USER_COPY_MARK or stem.startswith(identifier + "-")]
    return max(fits, key=len) if fits else None


def named_for(verdict, stem: str, known_ids: set[str] | None = None) -> bool:
    """The file name says the file is this verdict's source. A verdict that cites a rule
    record rests on that record's file and no other. A rule or term record is otherwise
    a verdict's source only when the verdict names the rule or the term. A file named
    for a registry entry is never taken for a rule record (fedramp-rules-repo)."""
    registry_file = known_ids is not None and stem in known_ids
    if verdict.rule is not None:
        return stem == f"fedramp-rules-{verdict.rule.rule_id}" and not registry_file
    source = verdict.source_id
    if source and (stem == source or stem == source + USER_COPY_MARK or stem.startswith(source + "-")):
        return known_ids is None or source not in known_ids or file_owner(stem, known_ids) == source
    if registry_file or not _fedramp_host(verdict.url):
        return False
    records = {f"fedramp-rules-{item.rule_id}" for item in verdict.paraphrase_of}
    records |= {f"fedramp-terms-{term_slug(item.phrase)}" for item in verdict.terminology}
    return stem in records


def extracted_for(verdict, path: Path) -> bool:
    """A doc-<short name>.txt written by scripts.extract_text is the verdict's source when
    its record (<name>.extract.json) gives the verdict's URL as the address the file came
    from. Whether the text is really that file's is checked by extract_text.verify."""
    if verdict.rule is not None or not verdict.url or not extract_text.NAME.match(path.name):
        return False
    try:
        record = json.loads(extract_text.sidecar_for(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    address = record.get("address") if isinstance(record, dict) else None
    return isinstance(address, str) and bool(address) and _same_url(address, verdict.url)


def belongs_to(verdict, page: Page, known_ids: set[str] | None = None) -> bool:
    """The saved file is the verdict's own source: named for it (named_for), or text
    extracted from a file fetched from the verdict's URL (extracted_for); and, when the
    file marks which URL each part came from, the quote is in the part for the
    verdict's URL. A text saved under several names is tried under each."""
    for path in page.paths:
        if extracted_for(verdict, path):
            return True
        if not named_for(verdict, path.stem, known_ids):
            continue
        sections = url_sections(path)
        if sections[0][0] is None:
            return True
        if any(url and verdict.url and _same_url(url, verdict.url) and pages_with(verdict.quote, [part])
               for url, part in sections):
            return True
    return False


def check_quote_source(verdict, holders: list[Page], folder: Path,
                       known_ids: set[str] | None = None) -> list[dict]:
    """The quote must come from text saved for the source the verdict cites. Words that
    happen to occur in a page saved for another source are not evidence for this one."""
    if verdict.verdict not in EVIDENCE_VERDICTS or not holders or not verdict.source_id:
        return []           # a verdict with no source is reported as that
    if known_ids is not None and verdict.source_id not in known_ids:
        return []           # nor is one whose source the registry lacks
    if any(belongs_to(verdict, page, known_ids) for page in holders):
        return []
    named = ", ".join(str(page.path.relative_to(folder)) for page in holders[:3])
    return [problem(
        "quote-from-another-source", f"claim {verdict.claim_id}",
        f"The quote occurs only in {named}, which was not saved for {verdict.source_id} at "
        f"{verdict.url}. Quote the text saved for the source the verdict cites "
        f"(fetched/{verdict.source_id}.txt, and the part under `--- {verdict.url} ---` when the "
        "file holds several pages), or cite the source the quote really came from.")]


def check_fetch_record(verdict, pages: list[Page], folder: Path,
                       known_ids: set[str] | None = None) -> list[dict]:
    """The verdict names the saved text it rests on, by hash, and says so when the
    replies saved for its page do not agree."""
    if verdict.verdict not in EVIDENCE_VERDICTS:
        return []
    where = f"claim {verdict.claim_id}"
    found = []
    holders = pages_with(verdict.quote, pages) if verdict.quote else []
    if not holders:
        return []           # the quote itself is the problem, and is reported as one
    hashes: dict[str, list[Path]] = {}
    for path in saved_files(folder):
        hashes.setdefault(file_hash(path), []).append(path)
    hashed = hashes.get(verdict.fetch_sha256 or "", [])     # the file(s) the hash is of
    holding = {path for page in holders for path in page.paths}
    if verdict.fetch_sha256 is None:
        named = "; ".join(f"{page.path.relative_to(folder)} {file_hash(page.path)}" for page in holders[:3])
        found.append(problem(
            "fetch-hash-missing", where,
            "The verdict does not record which saved text it rests on. Set fetch_file and "
            "fetch_sha256 to the saved file the quote was taken from"
            + (f" ({named})." if named else ". Run `selfcheck pages` on the fetched folder to list them.")))
    elif not hashed:
        found.append(problem(
            "fetch-hash-mismatch", where,
            "fetch_sha256 is not the hash of any file saved in this run. The saved text was "
            "edited after it was hashed, or the hash was copied from another run. Saved text is "
            "never edited: hash the file as it is, and check the quote is still in it."))
    elif not holding.intersection(hashed):
        found.append(problem(
            "fetch-hash-mismatch", where,
            f"The quote is not in {hashed[0].relative_to(folder).as_posix()}, the file fetch_sha256 "
            "names. Record the file the quote was taken from."))
    else:
        names = [path.relative_to(folder).as_posix() for path in hashed]
        if verdict.fetch_file not in names:
            found.append(problem(
                "fetch-file-mismatch", where,
                f"fetch_file is {verdict.fetch_file!r}, but fetch_sha256 is the hash of {names[0]}. "
                "Set fetch_file to the file the hash is of, as a path under the fetched folder."))
        if verdict.source_id and (known_ids is None or verdict.source_id in known_ids) and not any(
                belongs_to(verdict, Page(path, path.read_text(encoding="utf-8", errors="ignore")), known_ids)
                for path in hashed):
            found.append(problem(
                "fetch-file-for-another-source", where,
                f"fetch_sha256 names {names[0]}, which was not "
                f"saved for {verdict.source_id} at {verdict.url}. A hash says which bytes were read, "
                "not where they came from: record the file saved for the cited source."))
        status = getattr(verdict.check_status, "value", verdict.check_status)
        copies = [name for name in names if _USER_COPY_NAME.search(Path(name).name)]
        if copies and status != "needs user confirmation":
            found.append(problem(
                "user-copy-unconfirmed", where,
                f"The verdict rests on {copies[0]}, a copy the user supplied. Nobody checked the "
                "copy against the publisher's text, so the verdict waits on the user's "
                "confirmation (check_status: needs user confirmation)."))
    # Replies for the verdict's own page only: a file saved for the same registry entry
    # that marks (by its `--- <url> ---` lines) only other pages of that entry, such as
    # another checker's fetch of the entry's home page, is not a second reply for this one.
    replies = [page for page in replies_for(verdict.source_id, pages)
               if not verdict.url or any(_holds_url(path, verdict.url) for path in page.paths)]
    if verdict.quote and len(replies) > 1 and not verdict.fetches_differ:
        without = [next(path for path in page.paths if path.stem == verdict.source_id)
                   for page in replies if page not in holders]
        if without and len(without) < len(replies):
            found.append(problem(
                "fetches-differ-not-flagged", where,
                "This run saved more than one reply for the page and the quote is not in "
                + ", ".join(str(path.relative_to(folder)) for path in without)
                + ". Set fetches_differ to true, set check_status to 'needs user confirmation', and "
                "say in the rationale 'Fetches differ:' and what each reply gave. If the quote "
                "is only in a reply that is a summary, the verdict is Unverifiable."))
    return found


def check_recheck(verdict, folder: Path) -> list[dict]:
    """A verdict that says it was re-checked has the verifier's reply saved beside the
    report as recheck/<claim_id>.json: a JSON object that names the claim and holds the
    reply (under `reply`, or at the top level). An eval run may keep every reply in one
    recheck/replies.json, keyed by claim id. A verdict that says the re-check agreed has
    a reply with the same verdict."""
    if not verdict.rechecked:
        return []
    where = f"claim {verdict.claim_id}"

    def load(name: str) -> object:
        try:
            return json.loads((folder / "recheck" / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    saved = load(f"{verdict.claim_id}.json") if Path(verdict.claim_id).name == verdict.claim_id else None
    if not isinstance(saved, dict) or saved.get("claim_id") != verdict.claim_id:
        together = load("replies.json")
        reply = together.get(verdict.claim_id) if isinstance(together, dict) else None
        saved = {"claim_id": verdict.claim_id, "reply": reply} if isinstance(reply, dict) else None
    if saved is None:
        return [problem(
            "recheck-reply-missing", where,
            "The verdict says it was re-checked, but the verifier's reply for "
            f"{verdict.claim_id} is not saved. Save it beside the report as "
            f"recheck/{verdict.claim_id}.json: a JSON object with `claim_id` "
            f"(\"{verdict.claim_id}\") and `reply` (the verifier's reply, unchanged).")]
    reply = saved["reply"] if isinstance(saved.get("reply"), dict) else saved
    said = " ".join(str(reply.get("verdict") or "").split())
    if verdict.recheck_agrees and said.casefold() != verdict.verdict.value.casefold():
        return [problem(
            "recheck-disagrees", where,
            f"recheck_agrees is true, but the saved reply's verdict is {said or 'not given'!r} "
            f"and this verdict is '{verdict.verdict.value}'. A re-check that reached another "
            "verdict means the verdict must be Disputed: set the verdict to Disputed and "
            "recheck_agrees to false, and put both readings in the rationale.")]
    return []


# ---------------------------------------------------------------- fact-check

# The obligation words of FedRAMP's rules, written in capitals as the rules write them.
_FORCE = re.compile(r"\b(?:MUST|SHOULD|MAY)(?: NOT)?\b")


def _fedramp_host(url: str | None) -> bool:
    name = url_host(url or "")
    return name == "fedramp.gov" or name.endswith(".fedramp.gov")


def saved_rule_record(folder: Path, rule_id: str) -> dict | None:
    """The output of `rules_diff lookup <rule_id> --save`, wherever it sits under the
    saved-pages folder, a usable one first. None when it was not saved or cannot be read."""
    if not folder.is_dir() or "/" in rule_id or "\\" in rule_id:
        return None
    first = None
    for path in sorted(folder.rglob(f"fedramp-rules-{glob.escape(rule_id)}.json")):
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(found, dict):
            # Checkers may each save into their own subfolder: one checker's failed lookup
            # must not hide another's usable one.
            if found.get("usable"):
                return found
            first = first or found
    return first


def check_rule_record(verdict, folder: Path, claim_text: str = "") -> list[dict]:
    """A FedRAMP rule obligation rests on a JSON record: the citation in the verdict
    must be the record the lookup saved, with every defined term it resolved; and a
    verdict that reads as a rule obligation may not rest on a narrative page alone."""
    where = f"claim {verdict.claim_id}"
    found = []
    if verdict.rule is None:
        reads_as_rule = _FORCE.search(verdict.quote or "") or _FORCE.search(claim_text)
        # A notice may say an obligation will not be adopted (fact-check step 6): a
        # Contradicted verdict resting on the notices entry takes an obligation away and
        # needs no record. A notice never establishes one.
        withdrawn = verdict.verdict == VerdictLabel.CONTRADICTED and verdict.source_id == "fedramp-notices"
        if (verdict.verdict in EVIDENCE_VERDICTS and _fedramp_host(verdict.url) and reads_as_rule
                and not withdrawn):
            found.append(problem(
                "obligation-without-rule-record", where,
                "This reads as a FedRAMP rule obligation (MUST, SHOULD or MAY) and rests on a "
                "page, not on a JSON record. Find the rule (`rules_diff find`), look it up "
                "(`rules_diff lookup <RULE-ID> --save <fetched folder>`), set `rule_obligation` "
                "and cite release, rule ID and JSON path. If no record states it, follow the "
                "table in fact-check step 6: Contradicted when a FedRAMP notice says it will "
                "not be adopted or required, otherwise Unverifiable. A narrative page alone "
                "cannot establish an obligation."))
        return found
    saved = saved_rule_record(folder, verdict.rule.rule_id)
    if saved is None or not saved.get("usable"):
        return [problem(
            "rule-record-not-saved", where,
            f"The verdict cites rule {verdict.rule.rule_id}, but no usable lookup for it is saved. "
            f"Run `python3 -m scripts.rules_diff lookup {verdict.rule.rule_id} --save <fetched folder>` "
            "in this run and cite what it prints. If it is not usable, the verdict is Unverifiable.")]
    said = {"release": verdict.rule.release, "last_updated": verdict.rule.last_updated.isoformat(),
            "json_path": verdict.rule.json_path, "file": verdict.rule.file,
            "retrieved": verdict.rule.retrieved.isoformat(), "url": verdict.url,
            "source_id": verdict.source_id, "tier": verdict.tier}
    record = {"release": saved.get("release"), "last_updated": saved.get("last_updated"),
              "json_path": saved.get("json_path"), "file": saved.get("file"),
              "retrieved": str(saved.get("retrieved_at", ""))[:10], "url": saved.get("url"),
              "source_id": saved.get("source_id"), "tier": saved.get("tier")}
    differing = [f"{key}: the verdict says {said[key]!r}, the saved lookup {record[key]!r}"
                 for key in said if said[key] != record[key]]
    if differing:
        found.append(problem(
            "rule-citation-mismatch", where,
            "The citation is not what the lookup printed (" + "; ".join(differing) + "). Copy the "
            "citation from the saved lookup."))
    status = getattr(verdict.check_status, "value", verdict.check_status)
    if (saved.get("pin_status") == "no release is pinned" and verdict.verdict in EVIDENCE_VERDICTS
            and status != "needs user confirmation"):     # the rationale is checked below
        found.append(problem(
            "rule-release-not-pinned", where,
            f"No FedRAMP rules release is pinned, so {saved.get('release')} is a preview of what "
            "fedramp.gov serves today, not an approved baseline. Keep the verdict, set check_status "
            "to 'needs user confirmation' and keep the lookup's note in the rationale. Do not pin it: "
            "that is the user's decision."))
    resolved = {term["id"]: term for term in saved.get("definitions") or []}
    cited = {term.id: term for term in verdict.rule.definitions}
    missing = sorted(set(resolved) - set(cited))
    if missing:
        found.append(problem(
            "defined-term-missing", where,
            f"The rule uses defined term(s) {missing} that the verdict does not show. Add each, "
            "with its definition from the saved lookup, to `rule.definitions` and name it in the "
            "rationale."))
    for identifier in sorted(set(cited) - set(resolved)):
        found.append(problem(
            "defined-term-not-from-release", where,
            f"{identifier} is not among the terms the lookup resolved from the same release's "
            "definitions file. Remove it or run the lookup again."))
    for identifier in sorted(set(cited) & set(resolved)):
        if " ".join(cited[identifier].definition.split()) != " ".join(str(resolved[identifier]["definition"]).split()):
            found.append(problem(
                "defined-term-altered", where,
                f"The definition shown for {identifier} is not the definitions file's own text. "
                "Copy it from the saved lookup."))
    if saved.get("terms_not_defined") and not any(
            name.lower() in verdict.rationale.lower() for name in saved["terms_not_defined"]):
        found.append(problem(
            "undefined-term-not-stated", where,
            f"The record lists term(s) {saved['terms_not_defined']} that the definitions file does "
            "not define. Say so in the rationale; do not supply a meaning."))
    for note in saved.get("notes") or []:
        if note.startswith("No FedRAMP rules release is pinned") and "pinned" not in verdict.rationale.lower():
            found.append(problem(
                "unpinned-release-not-stated", where,
                "No rules release is pinned, and the rationale does not say so. Add the lookup's "
                "note as written."))
    if verdict.narrative_json_difference is not None and not _fedramp_host(
            verdict.narrative_json_difference.page_url):
        found.append(problem(
            "difference-page-not-published", where,
            "The Narrative/JSON difference must name the published fedramp.gov page URL."))
    return found


def term_slug(phrase: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", phrase.lower()).strip("-")[:60] or "term"


def check_paraphrase_sources(verdict, folder: Path) -> list[dict]:
    """Each rule a Supported paraphrase names was looked up in this run, and the words
    given for it are that rule's own (in the saved record text)."""
    found = []
    for source in verdict.paraphrase_of:
        where = f"claim {verdict.claim_id}, paraphrase of {source.rule_id}"
        texts = [Page(path, path.read_text(encoding="utf-8", errors="ignore"))
                 for path in sorted(folder.rglob(f"fedramp-rules-{glob.escape(source.rule_id)}.txt"))
                 ] if folder.is_dir() and "/" not in source.rule_id and "\\" not in source.rule_id else []
        if not texts:
            found.append(problem(
                "paraphrase-rule-not-saved", where,
                f"No lookup of {source.rule_id} is saved in this run. Run `python3 -m scripts.rules_diff "
                f"lookup {source.rule_id} --save <fetched folder>` and quote its words."))
        elif not pages_with(source.quote, texts):
            found.append(problem(
                "paraphrase-quote-not-in-rule", where,
                f"The words given are not in the saved record of {source.rule_id}. Copy the rule's "
                "own words from fetched/fedramp-rules-<ID>.txt."))
    return found


def check_terminology(verdict, folder: Path) -> list[dict]:
    """A terminology finding is what `rules_diff term` saved in this run, not memory."""
    found = list(check_paraphrase_sources(verdict, folder))
    for check in verdict.terminology:
        where = f"claim {verdict.claim_id}, term '{check.phrase}'"
        path = folder / f"fedramp-terms-{term_slug(check.phrase)}.json"
        candidates = [path] if path.is_file() else []
        if folder.is_dir():
            # A run whose checkers each save into their own subfolder of fetched/: a usable
            # lookup anywhere counts, so one checker's failed lookup does not hide it.
            candidates += [item for item in sorted(folder.rglob(path.name)) if item != path]
        saved = None
        for candidate in candidates:
            try:
                loaded = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(loaded, dict) and (saved is None or (loaded.get("usable") and not saved.get("usable"))):
                saved = loaded
            if saved and saved.get("usable"):
                break
        if not saved or not saved.get("usable"):
            found.append(problem(
                "term-check-not-saved", where,
                f"No usable term lookup is saved as {path.name}. Run `python3 -m scripts.rules_diff "
                f"term \"{check.phrase}\" --save <fetched folder>` in this run. If it is not usable, "
                "drop the terminology entry and say the term could not be checked."))
            continue
        offered = {row["id"]: row for row in saved.get("closest") or []}
        differing = []
        if saved.get("release") != check.release:
            differing.append(f"release: the verdict says {check.release}, the saved lookup {saved.get('release')}")
        if bool(saved.get("is_defined")) != check.is_defined:
            differing.append(f"is_defined: the verdict says {check.is_defined}, the saved lookup {saved.get('is_defined')}")
        if bool(saved.get("is_used_in_the_rules")) != check.used_in_rules:
            differing.append(f"used_in_rules: the verdict says {check.used_in_rules}, "
                             f"the saved lookup {saved.get('is_used_in_the_rules')}")
        if check.defined is not None and (saved.get("defined") or {}).get("id") != check.defined.id:
            differing.append(f"defined term: the verdict says {check.defined.id}, "
                             f"the saved lookup {(saved.get('defined') or {}).get('id')}")
        for term in check.closest:
            if term.id not in offered:
                differing.append(f"{term.id} is not among the closest terms the lookup printed")
            elif " ".join(term.definition.split()) != " ".join(str(offered[term.id]["definition"]).split()):
                differing.append(f"the definition shown for {term.id} is not the definitions file's own text")
        if not check.is_defined and offered and check.closest and check.closest[0].id != next(iter(offered)):
            differing.append(f"the closest term the lookup printed first is {next(iter(offered))}")
        if differing:
            found.append(problem(
                "term-check-mismatch", where,
                "The terminology entry is not what the lookup printed (" + "; ".join(differing)
                + "). Copy it from the saved lookup."))
        for note in saved.get("notes") or []:
            if note.startswith("No FedRAMP rules release is pinned") and "pinned" not in verdict.rationale.lower():
                found.append(problem(
                    "unpinned-release-not-stated", where,
                    "No rules release is pinned, and the rationale does not say so. Add the lookup's "
                    "note as written."))
    return found


def check_leveraged_services(report, record: dict) -> list[dict]:
    """Every entry of the record's `leveraged_services` gets a verdict (LS1, LS2, ...)
    that says what the Marketplace listing shows."""
    found = []
    verdicts = {v.claim_id: v for v in report.verdicts}
    for index, entry in enumerate(record.get("leveraged_services") or []):
        claim_id = f"LS{index + 1}"
        name = entry.get("service") if isinstance(entry, dict) else None
        where = f"leveraged service {claim_id} ({name})"
        verdict = verdicts.get(claim_id)
        if verdict is None:
            found.append(problem(
                "leveraged-service-without-verdict", where,
                "The record lists this service and the report has no verdict for it. Look it up in "
                "the FedRAMP Marketplace and write the verdict under this id; if the Marketplace "
                "cannot be read the verdict is Unverifiable."))
        elif verdict.leveraged_service is None:
            found.append(problem(
                "leveraged-service-without-listing-fields", where,
                "The verdict has no `leveraged_service` block: listing found or not, certification "
                "type, class, path, status, and whether the region and role are in scope."))
        elif name and verdict.leveraged_service.service != name:
            found.append(problem(
                "leveraged-service-mismatch", where,
                f"The verdict is about '{verdict.leveraged_service.service}'. The ids follow the "
                "order of `leveraged_services` in the record."))
    return found


def check_factcheck(report_path: Path, decision_path: Path | None = None,
                    fetched: Path | None = None, fast: bool = False,
                    registry: SourceRegistry | None = None,
                    now: datetime.datetime | None = None) -> list[dict]:
    try:
        report = FactCheckReport.model_validate(json.loads(report_path.read_text("utf-8")))
    except ValidationError as error:
        return [problem("schema", ".".join(str(p) for p in item["loc"]) or "(root)", item["msg"])
                for item in error.errors()]
    registry = registry if registry is not None else load_registry()
    record = None
    if decision_path is not None:
        record = yamlsafe.load(decision_path.read_text(encoding="utf-8")) or {}
        if not isinstance(record, dict):
            raise ValueError(f"{decision_path}: the record is not a mapping")
    claims = {claim["id"]: claim for claim in (record or {}).get("claims") or []}
    found = report_problems(report, registry,
                            {key: claim.get("type") for key, claim in claims.items()} if record is not None else None)
    # Step 6b: a status read from the page is turned into the verdict by the table, not
    # by the checker (scripts/status_rule.py).
    for verdict in report.verdicts:
        for code, message in status_rule.check(verdict, report.as_of):
            found.append(problem(code, f"claim {verdict.claim_id}", message))
    if record is not None and record.get("decision_id") and str(record["decision_id"]) != report.decision_id:
        found.append(problem(
            "decision-id-mismatch", "decision_id",
            f"The report is for decision '{report.decision_id}' and the record is "
            f"'{record['decision_id']}'. Check the record this report was written for."))
    folder = fetched if fetched is not None else report_path.parent / "fetched"
    pages = read_pages(folder) if folder.is_dir() else []
    now = now or datetime.datetime.now(datetime.timezone.utc)

    # Text taken out of a PDF or a workbook goes to the independent re-check, so it must
    # be the file's own: scripts.extract_text takes it out again and compares.
    if folder.is_dir():
        for text_path in sorted(folder.rglob("doc-*.txt")):
            for code, message in extract_text.verify(text_path):
                found.append(problem(code, f"file {text_path.relative_to(folder)}", message))

    evidence = [v for v in report.verdicts if v.verdict in EVIDENCE_VERDICTS]
    if evidence and not pages:
        found.append(problem(
            "no-saved-pages", str(folder),
            "No saved page text was found, so no quote can be confirmed. Save what each "
            "fetch returned under fetched/ and run this again."))
    for verdict in report.verdicts:
        where = f"claim {verdict.claim_id}"
        stitched = bool(verdict.quote) and has_ellipsis(verdict.quote)
        if stitched:
            found.append(problem(
                "quote-has-ellipsis", where,
                "The quote contains an ellipsis. A quote is one unbroken passage copied from "
                "the saved text: nothing left out, nothing joined. Quote one passage of at most "
                "25 words; say anything else the page says in the rationale."))
        elif verdict.quote and (word_count(verdict.quote) < MIN_QUOTE_WORDS
                                or len(squash(verdict.quote)) < MIN_QUOTE_CHARS):
            found.append(problem(
                "quote-too-short", where,
                f"The quote is under {MIN_QUOTE_WORDS} words or {MIN_QUOTE_CHARS} characters. "
                "So few words can be found on almost any page: quote the passage that states "
                "the point, as one unbroken run of words."))
        if verdict.quote and pages:
            holders = pages_with(verdict.quote, pages)
            if stitched and not holders:
                pass                # already reported: the quote is not one passage
            elif not holders:
                message = ("The quote does not occur in any saved page. Copy the words from the saved "
                           "text exactly (one unbroken passage), or fetch the page again. If the text "
                           "cannot be shown, the verdict is Unverifiable.")
                near = near_match(verdict.quote, replies_for(verdict.source_id, pages) or pages)
                if near is not None:
                    ratio, passage, page = near
                    message += (f" The nearest text on the page (ratio {ratio:.2f}): '{passage}' "
                                f"(in {page.path.name}, as normalised). Check whether the quote "
                                "has a typo or the page says something different (\"should\" for "
                                "\"must\").")
                found.append(problem("quote-not-in-saved-page", where, message))
            else:
                found.extend(check_quote_source(verdict, holders, folder,
                                                {entry.id for entry in registry.entries}))
            if holders and all(page.is_summary for page in holders) and len(holders) < 2:
                found.append(problem(
                    "quote-seen-once-in-summary", where,
                    f"The quote was found only in {holders[0].path.name}, where the fetch "
                    "answered with a summary or said it could not reproduce the page. Ask for "
                    "the exact passage again in a separate request and save that reply as "
                    "fetched/second/<registry-id>.txt. Two separate replies with the same "
                    "words confirm it; otherwise the verdict is Unverifiable."))
        if verdict.verdict in EVIDENCE_VERDICTS:
            if verdict.retrieved_at > now + datetime.timedelta(minutes=10):
                found.append(problem(
                    "retrieved-in-future", where,
                    f"retrieved_at {verdict.retrieved_at.isoformat()} is in the future."))
        if pages:
            for item in check_fetch_record(verdict, pages, folder,
                                           {entry.id for entry in registry.entries}):
                if item not in found and not (item["code"] == "user-copy-unconfirmed" and any(
                        seen["code"] == item["code"] and seen["where"] == where for seen in found)):
                    found.append(item)
        if decision_path is None:
            found.extend(check_rule_record(verdict, folder))
            found.extend(check_terminology(verdict, folder))
        if verdict.check_status is None:
            found.append(problem("status-missing", where,
                                 "check_status is not set. The verification log needs it."))
        found.extend(check_recheck(verdict, report_path.parent))

    # Within a run a page is fetched once and every claim reads the saved text.
    by_url: dict[str, dict[str, list[str]]] = {}
    for verdict in evidence:
        # A verdict that says the replies differ, or rests on the user's own copy of the
        # source, is expected to rest on another text than the public page's.
        if verdict.fetches_differ or _USER_COPY_NAME.search(Path(verdict.fetch_file or "").name):
            continue
        if verdict.url and verdict.fetch_sha256 and verdict.rule is None:
            by_url.setdefault(verdict.url, {}).setdefault(verdict.fetch_sha256, []).append(verdict.claim_id)
    for url, by_hash in by_url.items():
        if len(by_hash) > 1:
            claims_named = ", ".join(sorted(claim for group in by_hash.values() for claim in group))
            found.append(problem(
                "same-page-different-fetch", f"claims {claims_named}",
                f"These verdicts rest on {url} and on different saved texts. Fetch a page once "
                "in a run and read the saved text for every claim that uses it. If the page "
                "was fetched twice and the replies differ, set fetches_differ on each verdict."))

    if record is not None:
        # A probability whose basis names a source is checked like a claim, under the
        # uncertainty's own id. A verdict for it is expected, not stray.
        sourced = {u["id"] for u in record.get("uncertainties") or []
                   if str(u.get("basis", "")).startswith("source:")}
        verdicts = {v.claim_id: v for v in report.verdicts}
        for uncertainty_id in sorted(sourced - set(verdicts) - set(claims)):
            found.append(problem(
                "sourced-probability-without-verdict", f"uncertainty {uncertainty_id}",
                "The probability's basis names a source and the report has no verdict for "
                "it. Check it as a claim under the uncertainty's id, or tell the user it is "
                "unchecked."))
        found.extend(check_leveraged_services(report, record))
        for verdict in report.verdicts:
            claim = claims.get(verdict.claim_id) or {}
            found.extend(check_rule_record(verdict, folder, str(claim.get("text", ""))))
            found.extend(check_terminology(verdict, folder))
        for claim_id, claim in claims.items():
            verdict = verdicts.get(claim_id)
            if verdict is None:
                found.append(problem("claim-without-verdict", f"claim {claim_id}",
                                     "The record has this claim and the report has no verdict."))
                continue
            # A claim about a date keeps the source's date. A second reply that leaves the
            # dated sentence out is no reason to drop it: the saved page text still has it.
            if (verdict.verdict in EVIDENCE_VERDICTS and pages
                    and _MENTIONS_DATE.search(str(claim.get("text", "")))):
                sources = replies_for(verdict.source_id, pages) or pages_with(verdict.quote or "", pages)
                on_page = set().union(*[dates_in(page.variants[0]) for page in sources]) if sources else set()
                said = dates_in(squash(verdict.rationale + " " + (verdict.quote or "")))
                if on_page and not (on_page & said):
                    listed = ", ".join(day.isoformat() for day in sorted(on_page)[:6])
                    found.append(problem(
                        "source-date-dropped", f"claim {claim_id}",
                        "The claim is about a date, the saved page text gives dates "
                        f"({listed}) and the rationale gives none of them. State the date the "
                        "page gives for this claim, taken from the saved page text, and name the "
                        "file. If a second reply left the dated sentence out, that is not a "
                        "reason to drop the date."))
            must = claim.get("type") == "numeric" or claim.get("high_stakes")
            if must and not fast and not verdict.rechecked and verdict.verdict in EVIDENCE_VERDICTS:
                found.append(problem(
                    "recheck-missing", f"claim {claim_id}",
                    "A numeric or high-stakes claim was not re-checked by the independent "
                    "verifier. Dispatch it with the claim and the URL only."))
        services = {f"LS{index + 1}" for index in range(len(record.get("leveraged_services") or []))}
        for claim_id in verdicts:
            if claims and claim_id not in claims and claim_id not in sourced and claim_id not in services:
                found.append(problem("verdict-without-claim", f"claim {claim_id}",
                                     "The report has a verdict for a claim not in the record."))
    return found


# ---------------------------------------------------------------- numbers

# A currency sign may carry a country prefix (A$, US$, AU$) and may come before the sign
# ($-45,000). A figure may be followed by a hyphen and a word ("60-month",
# "$250,000-a-year"), never by a hyphen and a digit (a date, a control number, a
# version). A colon before a figure is a label ("NPV:-45,000") unless a digit comes
# before the colon (a time, a ratio). A multiple is read when it has a decimal point
# ("7.7x"); a whole number and an x is a name ("FedRAMP 20x") and is left alone.
_NUMBER = re.compile(
    r"(?<![\w.,/$-])(?<!\d:)"
    r"(?P<sign>[-−+]?)(?P<cur>(?:[A-Z]{1,3})?\$\s?(?P<sign2>[-−+])?)?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?P<frac>\.\d+)?"
    r"(?:\s?(?P<unit>%|[KMBkmb]\b|bn\b|MM\b|million\b|thousand\b|billion\b)|(?P<times>x\b))?"
    r"(?!\w|-\d|[.,:/]\d)"
)
# "20-30%" and "$1,000-$2,000": a hyphen between two figures where the second carries a
# unit, a currency sign or thousands separators is a range, not a date. So is one where
# the first carries a currency sign or thousands separators ("$45,000-60,000"). Read it
# as the en-dash form.
_RANGE = re.compile(
    r"(?<=\d)(?P<unit>\s?(?:%|[KMBkmb]\b|bn\b|MM\b|million\b|thousand\b|billion\b))?-"
    r"(?=(?:[A-Z]{1,3})?\$\s?\d|\d{1,3}(?:,\d{3})+(?!\d)|(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"(?:\s?%|[KMBkmb]\b|bn\b|MM\b|\s?(?:million|thousand|billion)\b))")
_RANGE_FROM = re.compile(
    r"(?P<first>(?<![\w.,/-])(?:(?:[A-Z]{1,3})?\$\s?\d[\d,]*|\d{1,3}(?:,\d{3})+)(?:\.\d+)?)-(?=\d)")
_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6,
          "b": 1e9, "bn": 1e9, "billion": 1e9}
# Any run of digits, commas and points, with a currency sign if it has one.
_DIGIT_RUN = re.compile(r"(?:(?:[A-Z]{1,3})?\$\s?[-−+]?)?\d(?:[\d.,]*\d)?(?:\s?%)?")


def read_ranges(text: str) -> str:
    text = _RANGE_FROM.sub(lambda match: match.group("first") + " – ", text)
    return _RANGE.sub(lambda match: (match.group("unit") or "") + " – ", text)


def unread_figures(text: str) -> list[str]:
    """Digit runs that are written as figures (a currency sign, a percent sign or a
    comma) and that numbers_in cannot read: "$7,7,77", "1.234,56". `text` has had its
    ranges read (read_ranges)."""
    read = [match.span() for match in _NUMBER.finditer(text)]
    found = []
    for match in _DIGIT_RUN.finditer(text):
        token = match.group(0)
        if not ("$" in token or "%" in token or "," in token):
            continue
        if any(start <= match.start() and match.end() <= end for start, end in read):
            continue
        if token not in found:
            found.append(token)
    return found


def numbers_in(text: str) -> list[dict]:
    out = []
    text = read_ranges(text)
    for match in _NUMBER.finditer(text):
        whole = match.group("int").replace(",", "")
        frac = match.group("frac") or ""
        if match.group("times") and not frac:
            continue                         # "20x": a name, not a multiple
        unit = (match.group("unit") or "").lower()
        sign = {"-": -1, "−": -1, "+": 1}.get(match.group("sign") or match.group("sign2"), 0)
        out.append({
            "text": match.group(0).strip(),
            "value": float(whole + frac),
            "sign": sign,                    # -1 or +1 when written, 0 when not
            "decimals": len(frac) - 1 if frac else 0,
            "scale": _SCALE.get(unit, 1.0),
            "percent": unit == "%",
            "money": bool(match.group("cur")),
            "grouped": "," in match.group("int"),
            "start": match.start(),
            "end": match.end(),
        })
    return out


def strip_unchecked(markdown: str) -> str:
    """Remove what is not the report's own figures: fenced code, links, quoted source
    text, list numbering and dates. Emphasis marks and the backticks of a code span are
    taken off and what they wrap is read: `$45,000` and _45,000_ are figures."""
    text = re.sub(r"```.*?```", " ", markdown, flags=re.S)
    # A code span that holds a command-line option (`--months 36`) is a command, not a figure.
    text = re.sub(r"`[^`\n]*(?<![\w-])--?[A-Za-z][^`\n]*`", " ", text)
    text = text.replace("`", " ")
    text = re.sub(r"(?<!\w)[*_]{1,3}(?=[^\s*_])|(?<=[^\s*_])[*_]{1,3}(?!\w)", "", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"“[^”\n]*”", " ", text)
    text = re.sub(r"\"[^\"\n]*\"", " ", text)
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}(?:T[\d:]+Z?)?\b", " ", text)
    text = re.sub(r"^(\s*(?:[-*]\s+)?)\d+[.)]\s", r"\1", text, flags=re.M)
    text = re.sub(r"^(#+\s*)\d+[.)]?\s", r"\1", text, flags=re.M)
    return text


# A small whole number followed by one of these is a quantity the engine or the record
# gives ("10 FTE", "6 months", "a 3-month slip", "1 customer"), not a list position.
_SMALL_COUNT_UNIT = re.compile(
    r"[ \t-](?:FTEs?|people|persons|staff|months?|years?|weeks?|quarters?|engineers?"
    r"|head[ -]?count|hires?|customers?)\b", re.I)


def worth_checking(number: dict, text: str | None = None) -> bool:
    """Small bare integers are list positions and counts of things in a sentence. Bare
    four-digit years are dates. Everything else is a figure. Given the text the number
    was read from, a small integer followed by a unit of people or time ("10 FTE",
    "6 months") is a figure too."""
    if number["money"] or number["percent"] or number["scale"] != 1.0:
        return True
    if number["decimals"] or number["grouped"]:
        return True
    value = number["value"]
    if 1900 <= value <= 2100:
        return False
    if value < 13 and text is not None and "end" in number:
        return bool(_SMALL_COUNT_UNIT.match(text, number["end"]))
    return value >= 13


# A per-period series: the month-by-month (or period-by-period) arrays an engine writes
# beside its totals. Any figure lands near one of 36 monthly cash flows, so a series
# vouches for nothing. A report's figures come from the totals and summary fields.
_SERIES_KEY = re.compile(r"monthly|^months$|cash_?flows?|per_(?:month|period)s?$|series", re.I)
SERIES_MIN_LENGTH = 12


def _is_series(key: object, value: object) -> bool:
    if isinstance(value, (list, tuple)):
        count = sum(1 for item in value
                    if isinstance(item, (int, float)) and not isinstance(item, bool))
        if count >= SERIES_MIN_LENGTH:
            return True
    return isinstance(value, (list, tuple, dict)) and bool(_SERIES_KEY.search(str(key)))


def allowed_entries(paths: list[Path], per_period: bool = True, labelled: bool = False
                    ) -> list[tuple[float, str]]:
    """Every number in the files, with where it was found: its key path in a JSON or
    YAML file ("[].npv.p80", "totals.cost_p80"), or, for text, "text:" and the labels
    (figure_labels) it sits under in that text; with `labelled`, a figure written with
    a percent sign adds "%". With per_period=False the per-period series are left out
    (_is_series)."""
    entries: list[tuple[float, str]] = []

    def walk(item: object, where: str) -> None:
        if isinstance(item, bool) or item is None:
            return
        if isinstance(item, (int, float)):
            entries.append((float(item), where))
        elif isinstance(item, str):
            entries.extend((signed(n), where + ("%" if n["percent"] and labelled else ""))
                           for n in numbers_in(item))
        elif isinstance(item, dict):
            for key, value in item.items():
                if not per_period and _is_series(key, value):
                    continue
                walk(key, where)
                walk(value, f"{where}.{key}" if where else str(key))
        elif isinstance(item, (list, tuple)):
            if not per_period and _is_series(None, item):
                return
            for value in item:
                walk(value, where + "[]")

    for path in paths:
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            if file.suffix.lower() not in TEXT_SUFFIXES or file.stat().st_size > MAX_FILE_BYTES:
                continue
            text = file.read_text(encoding="utf-8", errors="ignore")
            try:
                if file.suffix.lower() == ".json":
                    walk(json.loads(text), "")
                    continue
                if file.suffix.lower() in (".yaml", ".yml"):
                    walk(yamlsafe.load(text), "")
                    continue
            except (ValueError, yaml.YAMLError):
                pass
            if not labelled:
                entries.extend((signed(n), "text:") for n in numbers_in(text))
                continue
            text = read_ranges(text)
            for number, label in zip(numbers_in(text), figure_labels(text)):
                names = " ".join(name for name in (label["kind"], label["pct"]) if name)
                entries.append((signed(number), "text:" + names + ("%" if number["percent"] else "")))
    return entries


def allowed_numbers(paths: list[Path]) -> list[float]:
    return [value for value, _ in allowed_entries(paths)]


def signed(number: dict) -> float:
    return number["value"] * number["scale"] * (-1 if number["sign"] < 0 else 1)


def matching_values(number: dict, allowed: list[float]) -> list[float]:
    """The reference values the figure can stand for. A figure written with a sign
    (+45,000 or −45,000) stands only for values of that sign; one written without a
    sign ("loses 45,000") stands for either."""
    step = 10.0 ** -number["decimals"]
    if number["percent"]:
        targets = [(number["value"], 0.5 * step), (number["value"] / 100, 0.5 * step / 100)]
    else:
        targets = [(number["value"] * number["scale"], 0.5 * step * number["scale"])]
    found = []
    for target, tolerance in targets:
        for value in allowed:
            if abs(abs(value) - abs(target)) > tolerance + 1e-9:
                continue
            if number["sign"] and value != 0 and (value > 0) != (number["sign"] > 0):
                continue
            found.append(value)
    return found


def matches(number: dict, allowed: list[float]) -> bool:
    return bool(matching_values(number, allowed))


# ---------------------------------------------------------------- figure labels

# A label in the report says which computed field a figure is. Each kind: its name, how
# a report writes it, the key path of the values it may come from, and the figures it
# can label (_figure_type: "amount", "count" or "rate"). Values found in text
# carry the same names ("text:npv p80"), so each path pattern also matches its own name.
_KIND_LABELS = (
    ("npv", re.compile(r"\bNPVs?\b|\bnet present values?\b", re.I),
     re.compile(r"npv|payoff|swing|net_present|option_value|commit_now|fund_to_gate"), ("amount",)),
    ("ev", re.compile(r"\bEVs?\b|\bexpected values?\b", re.I),
     re.compile(r"(?<![a-z])ev(?![a-z])|payoff|npv|option_value|commit_now|fund_to_gate"),
     ("amount",)),
    ("payback", re.compile(r"\bpay(?:s|ing)?[\s-]?back\b", re.I), re.compile(r"payback"),
     ("amount", "count")),
    ("break_even", re.compile(r"\bbreak(?:s|ing)?[\s-]?even\b", re.I),
     re.compile(r"break_?even"), ("amount", "count")),
    ("fte", re.compile(r"\bFTEs?\b|\bhead[\s-]?count\b", re.I),
     re.compile(r"fte|headcount|staff"), ("amount", "count")),
    ("irr", re.compile(r"\bIRR\b"), re.compile(r"(?<![a-z])irr(?![a-z])"), ("rate",)),
    ("roi", re.compile(r"\bROI\b"), re.compile(r"(?<![a-z])roi(?![a-z])"), ("rate",)),
)
_KIND = {name: (label, path, applies) for name, label, path, applies in _KIND_LABELS}
_KIND_NAMES = {"npv": "NPV", "ev": "expected value", "payback": "payback",
               "break_even": "break-even", "fte": "FTE", "irr": "IRR", "roi": "ROI"}
# P50 and P80 label amounts only. The engine names every P80 field (cost_p80, npv.p80,
# share_of_p80); a field with no percentile in its name is a P50 figure.
_PCT_LABEL = re.compile(r"\bP(50|80)\b", re.I)
# A label written after its figure: "2,912,500 at P50", "1,555,612 a year at P50 cost",
# "(1,599,641 at P80 cost)", "10 FTE", "42,199 of NPV".
# The words between may not join another figure ("and at P80 600,000" labels the 600,000),
# and a label with a figure straight after it is that figure's.
_PCT_AFTER = re.compile(
    r"[ \t]*(?:(?:(?!\b(?:and|or|but|versus|vs|against|while|then|with)\b)[^\d|.;:,()\n]){0,15}?[ \t])?"
    r"(?:at|in|under|for)[ \t]+(?:the[ \t]+)?P(50|80)\b"
    r"(?![ \t]*(?:cost[ \t]*)?(?:is|was|of|:)?[ \t]*[-−+]?(?:[A-Z]{1,3})?\$?[ \t]?\d)", re.I)
_KIND_AFTER = re.compile(r"[ \t-]*(?:of[ \t]+(?:the[ \t]+)?)?", re.I)
_LABEL_REACH = 50        # characters before a figure in which a prose label still applies
_SENTENCE_END = re.compile(r"(?<=[.;!?])\s+(?=[A-Z(*_\d])")
_PARENTHESES = re.compile(r"\([^()]*\)")


def _figure_type(number: dict, text: str) -> str:
    """"rate": a percentage, or a fraction between 0 and 1 written with decimals (a
    probability, 0.35). "count": a number followed by a unit of people or time ("6
    months", "10 FTE"). "amount": anything else. NPV and expected value label amounts;
    payback, break-even and FTE label amounts and counts; IRR and ROI label rates. P50 and P80 label amounts and counts."""
    if number["percent"] or (not number["money"] and number["scale"] == 1.0
                             and number["decimals"] and 0 < number["value"] < 1):
        return "rate"
    if _SMALL_COUNT_UNIT.match(text, number["end"]):
        return "count"
    return "amount"


def _applies(kind: str, number: dict) -> bool:
    return number["type"] in _KIND[kind][2]


def _labels_in(text: str) -> list[tuple[int, str, str]]:
    """(offset, family, name) for each label in `text`, in order."""
    found = [(m.start(), "pct", "p" + m.group(1)) for m in _PCT_LABEL.finditer(text)]
    for name, (label, _, _) in _KIND.items():
        found.extend((m.start(), "kind", name) for m in label.finditer(text))
    return sorted(found)


def _label_from_heading(heading: str, family: str, number: dict, index: int,
                        count: int) -> str | None | bool:
    """The label a table's column header or row label gives the index-th of `count`
    figures in a cell. One label, or the same label repeated, applies to every figure;
    several ("NPV P50 / P80") go to the figures in order when there are as many
    figures as labels. False: the heading names none. None: it names several and they
    cannot be paired with the figures. Words in brackets are remarks, not labels."""
    heading = _PARENTHESES.sub(" ", heading)
    names = [name for _, fam, name in _labels_in(heading) if fam == family]
    if not names:
        return False
    if len(set(names)) == 1:
        name = names[0]
    elif len(names) == count:
        name = names[index]
    else:
        return None
    if family == "kind":
        return name if _applies(name, number) else None
    return None if number["type"] == "rate" else name


def _table_cells(line: str, offset: int) -> list[tuple[int, int]]:
    """(start, end) of each cell of a table row, as offsets into the whole text."""
    inner_start = line.index("|") + 1
    stripped = line.rstrip()
    inner_end = len(stripped) - 1 if stripped.endswith("|") and len(stripped) > inner_start else len(stripped)
    cells, start = [], inner_start
    for position in range(inner_start, inner_end + 1):
        if position == inner_end or line[position] == "|":
            cells.append((offset + start, offset + position))
            start = position + 1
    return cells


def _units(text: str) -> list[dict]:
    """The places a label reaches: each sentence of prose, and each table cell with
    its column header and its row label."""
    units, header, offset = [], None, 0
    lines = text.split("\n")
    for number, line in enumerate(lines):
        if line.lstrip().startswith("|"):
            cells = _table_cells(line, offset)
            is_rule = bool(re.fullmatch(r"[\s|:-]*", line))
            next_is_rule = number + 1 < len(lines) and bool(
                re.fullmatch(r"\s*\|[\s|:-]*", lines[number + 1]))
            if next_is_rule:
                header = [text[start:end] for start, end in cells]
            if not is_rule:
                row_label = text[cells[0][0]:cells[0][1]] if cells else ""
                for column, (start, end) in enumerate(cells):
                    in_body = not next_is_rule and header is not None
                    units.append({
                        "start": start, "end": end,
                        "header": header[column] if in_body and column < len(header) else "",
                        "row": row_label if in_body and column > 0 else "",
                    })
        else:
            header = None
            start = offset
            for match in list(_SENTENCE_END.finditer(line)) + [None]:
                end = offset + (match.start() if match else len(line))
                units.append({"start": start, "end": end, "header": "", "row": ""})
                if match:
                    start = offset + match.end()
        offset += len(line) + 1
    return units


def figure_labels(text: str) -> list[dict]:
    """For each figure numbers_in(text) reads: the kind of quantity it is labelled as
    (_KIND_LABELS) and its percentile ("p50", "p80"), each None when no label says.
    `text` has had its ranges read (read_ranges).

    In prose a label applies to the figure it is written right after ("at P80", "of
    NPV", "FTE") or to the next figure after it in the same sentence, within
    _LABEL_REACH characters and with no other figure between; two percentiles there
    ("P50 and P80: ...") pair with nothing. In a table cell the same holds inside the
    cell; then the column header labels the cell, then the row label."""
    numbers = [dict(number, type="") for number in numbers_in(text)]
    for number in numbers:
        number["type"] = _figure_type(number, text)
    units = _units(text)
    labels = [{"kind": None, "pct": None} for _ in numbers]
    unit_index = 0
    by_unit: dict[int, list[int]] = {}
    for position, number in enumerate(numbers):
        while unit_index < len(units) and units[unit_index]["end"] < number["start"]:
            unit_index += 1
        if unit_index < len(units) and units[unit_index]["start"] <= number["start"]:
            by_unit.setdefault(unit_index, []).append(position)
    for unit_id, members in by_unit.items():
        unit = units[unit_id]
        reach_from = unit["start"]
        for order, position in enumerate(members):
            number = numbers[position]
            label = labels[position]
            limit = unit["end"]
            if order + 1 < len(members):
                limit = min(limit, numbers[members[order + 1]]["start"])
            after_end = number["end"]
            # Written after the figure.
            match = _PCT_AFTER.match(text, number["end"], limit)
            if match and number["type"] != "rate":
                label["pct"] = "p" + match.group(1)
                after_end = max(after_end, match.end())
            gap = _KIND_AFTER.match(text, number["end"], limit).end()
            for name, (pattern, _, _) in _KIND.items():
                after = pattern.match(text, gap, limit)
                if after and _applies(name, number):
                    label["kind"] = name
                    after_end = max(after_end, after.end())
                    break
            # Written before it.
            before_from = max(reach_from, number["start"] - _LABEL_REACH)
            before = [(fam, name) for _, fam, name in
                      _labels_in(text[before_from:number["start"]])]
            if label["pct"] is None and number["type"] != "rate":
                pcts = {name for fam, name in before if fam == "pct"}
                label["pct"] = pcts.pop() if len(pcts) == 1 else (None if pcts else False)
            if label["kind"] is None:
                kinds = [name for fam, name in before if fam == "kind" and _applies(name, number)]
                label["kind"] = kinds[-1] if kinds else False
            # The table's own labels, for what the cell does not say.
            index, count = order, len(members)
            for family in ("kind", "pct"):
                for heading in (unit["header"], unit["row"]):
                    if label[family] is not False:
                        break
                    if heading:
                        label[family] = _label_from_heading(heading, family, number, index, count)
                if label[family] is False:
                    label[family] = None
            if worth_checking(number, text):
                reach_from = after_end
    return labels


# A percentage matches a value written as a fraction (25% and 0.25) anywhere, but a
# whole number (25% and 25) only when that value is a percentage too: a field named so,
# or a figure written with a percent sign. Otherwise "14%" would pass as month 14.
_PERCENT_FIELD = re.compile(r"%|pct|percent", re.I)


def _strict_pool(number: dict, entries: list[tuple[float, str]]) -> list[tuple[float, str]]:
    if not number["percent"]:
        return entries
    tolerance = 0.5 * 10.0 ** -number["decimals"]
    fraction = number["value"] / 100
    return [(value, path) for value, path in entries
            if _PERCENT_FIELD.search(path)
            or abs(abs(value) - fraction) <= tolerance / 100 + 1e-9
            or abs(abs(value) - number["value"]) > tolerance + 1e-9]


def _path_fits(path: str, label: dict) -> bool:
    path = path.lower()
    if label["kind"] and not _KIND[label["kind"]][1].search(path):
        return False
    if label["pct"] == "p80" and "p80" not in path:
        return False
    if label["pct"] == "p50" and "p80" in path:
        return False
    return True


def _expected_field(label: dict) -> str:
    parts = []
    if label["kind"]:
        parts.append(_KIND_NAMES[label["kind"]])
    if label["pct"]:
        parts.append(label["pct"].upper())
    return " ".join(parts)


# A figure labelled as an NPV, written without a sign, whose only reference values are
# negative: the reader will take it as a gain. "NPV 45,000" for an NPV of −45,000.
_NPV_NAME = r"\b(?:NPV|net present value)\b"
_NPV_LABEL = re.compile(_NPV_NAME + r"[^.\n|]{0,25}$", re.I)
_LOSS_WORDS = re.compile(r"\b(loss|lose|loses|losing|negative|deficit|short|below zero)\b", re.I)


def reads_as_gain(number: dict, text: str, values: list[float]) -> bool:
    if number["sign"] or not values or any(value >= 0 for value in values):
        return False
    before = text[max(0, number["start"] - 40):number["start"]]
    if _NPV_LABEL.search(before) and not _LOSS_WORDS.search(before):
        return True
    # In a table the label is the row's first cell, however far along the figure is.
    row = text[text.rfind("\n", 0, number["start"]) + 1:number["start"]]
    if not row.lstrip().startswith("|"):
        return False
    label = row.strip().strip("|").split("|")[0]
    return bool(re.search(_NPV_NAME, label, re.I)) and not _LOSS_WORDS.search(row)


def _loss_said(number: dict, text: str) -> bool:
    """Whether the words around a figure say it is a loss: the 60 characters before it
    and the 30 after on its line, and, in a table, the row label and column header."""
    line_start = text.rfind("\n", 0, number["start"]) + 1
    line_end = text.find("\n", number["end"])
    line_end = len(text) if line_end < 0 else line_end
    near = text[max(line_start, number["start"] - 60):min(line_end, number["end"] + 30)]
    if _LOSS_WORDS.search(near):
        return True
    line = text[line_start:line_end]
    if not line.lstrip().startswith("|"):
        return False
    column = text[line_start:number["start"]].count("|") - 1
    above = text[:line_start].split("\n")
    header = ""
    for index in range(len(above) - 2, 0, -1):
        if re.fullmatch(r"\s*\|[\s|:-]*", above[index]):
            header = above[index - 1]
            break
        if not above[index].lstrip().startswith("|"):
            break
    cells = header.strip().strip("|").split("|")
    heading = cells[column] if 0 <= column < len(cells) else ""
    row_label = line.strip().strip("|").split("|")[0]
    return bool(_LOSS_WORDS.search(heading + " " + row_label))


def check_numbers(report_path: Path, against: list[Path], only_section: str | None = None,
                  strict: bool = False) -> list[dict]:
    """Every figure in the report must be a value in `against`. With strict (the cost
    report and the CFO brief, which copy the engine's output): per-period series do not
    vouch for a figure; a figure under a label (P80 cost, NPV, payback, FTE...) must
    match a value of that field; a percentage matches a whole number only in a
    percentage field (_strict_pool); an unsigned figure whose values are all negative
    must say it is a loss; and a small count of people or time ("6 months") is checked."""
    markdown = report_path.read_text(encoding="utf-8")
    if only_section:
        match = re.search(rf"^##\s+{re.escape(only_section)}\b.*?(?=^##\s|\Z)", markdown,
                          flags=re.S | re.M)
        markdown = match.group(0) if match else ""
    entries = allowed_entries(against, per_period=not strict, labelled=strict)
    allowed = [value for value, _ in entries]
    found, seen = [], set()
    # numbers_in reads ranges this same way, so offsets into `text` line up.
    text = read_ranges(strip_unchecked(markdown))
    for token in unread_figures(text):
        found.append(problem(
            "number-not-readable", token,
            f"The check cannot read {token} as a figure (its grouping, sign or suffix is not one "
            "it knows), so it cannot compare it with the computed results. Write the figure as "
            "the engine prints it: 1,234,567.89, -45,000, 12%."))
    numbers = numbers_in(text)
    labels = figure_labels(text) if strict else [{"kind": None, "pct": None}] * len(numbers)
    for number, label in zip(numbers, labels):
        key = (number["text"], label["kind"], label["pct"]) if strict else number["text"]
        if not worth_checking(number, text if strict else None) or key in seen:
            continue
        pool = _strict_pool(number, entries) if strict else entries
        candidates = allowed if pool is entries else [value for value, _ in pool]
        values = matching_values(number, candidates)
        if not values:
            seen.add(key)
            unsigned = dict(number, sign=0)
            wrong_sign = bool(number["sign"]) and matches(unsigned, candidates)
            found.append(problem(
                "number-sign-differs" if wrong_sign else "number-not-from-source", number["text"],
                (f"The figure {number['text']} has the opposite sign to the computed figure. "
                 "Copy the sign from the computed result.") if wrong_sign else
                (f"The figure {number['text']} is not in the computed results or inputs it was "
                 "checked against. Replace it with the computed figure, or remove it. Do not "
                 "work a figure out by hand.")))
            continue
        if not strict:
            if reads_as_gain(number, text, values):
                seen.add(key)
                found.append(problem(
                    "npv-sign-missing", number["text"],
                    f"The NPV {number['text']} is negative in the computed results but is "
                    "written without a minus sign, so it reads as a gain. Write it with its sign."))
            continue
        if label["kind"] or label["pct"]:
            fitting = [value for value, path in pool if _path_fits(path, label)]
            values = matching_values(number, fitting)
            if not values:
                seen.add(key)
                expected = _expected_field(label)
                found.append(problem(
                    "number-label-mismatch", number["text"],
                    f"The figure {number['text']} is labelled {expected}, but no {expected} "
                    "value in the computed results equals it; it matches only other fields. "
                    f"Copy the {expected} figure from the engine's output, or fix the label."))
                continue
        if (not number["sign"] and all(value < 0 for value in values)
                and not _loss_said(number, text)):
            seen.add(key)
            is_npv = label["kind"] in ("npv", "ev") or reads_as_gain(number, text, values)
            found.append(problem(
                "npv-sign-missing" if is_npv else "number-sign-missing", number["text"],
                f"The {'NPV' if is_npv else 'figure'} {number['text']} is negative in the "
                "computed results but is written without a minus sign, so it reads as a gain. "
                "Write it with its sign, or say it is a loss."))
    return found


# ---------------------------------------------------------------- reports


def check_first_line(report_path: Path) -> list[dict]:
    lines = report_path.read_text(encoding="utf-8").splitlines()
    first = lines[0].strip() if lines else ""
    if FIRST_LINE.match(first):
        return []
    return [problem("first-line", "line 1",
                    'The report must open with "Sources checked on YYYY-MM-DD."')]


_FENCED = re.compile(r"```.*?```|<!--.*?-->", re.S)
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_SUMMARY_HEADING = re.compile(
    r"^(#{1,6})[ \t]*(?:\d+[.)][ \t]*)?Executive summary\b[^\n]*\n", re.M | re.I)


def executive_summary(markdown: str) -> str | None:
    """The text under the 'Executive summary' heading, its sub-headings included: the
    section ends at the next heading of the same level or a higher one."""
    heading = _SUMMARY_HEADING.search(markdown)
    if heading is None:
        return None
    rest = markdown[heading.end():]
    end = re.search(rf"^#{{1,{len(heading.group(1))}}}(?!#)", rest, re.M)
    return rest[:end.start()] if end else rest


def count_words(markdown: str) -> int:
    """Words a reader reads: text and table cells. Table rules, diagrams and other
    fenced blocks, and comments are not counted."""
    text = _FENCED.sub(" ", markdown).replace("|", " ")
    return sum(1 for token in text.split() if re.search(r"[^\W_]", token))


def count_figures(markdown: str) -> int:
    """Every number written in digits, counted each time it appears."""
    return len(_FIGURE.findall(_FENCED.sub(" ", markdown)))


def check_summary_length(report_path: Path) -> list[dict]:
    """The executive summary of cost-roi.md is read aloud to a CFO. It has a size."""
    section = executive_summary(report_path.read_text(encoding="utf-8"))
    if section is None:
        return [problem("executive-summary-missing", "report",
                        "No heading 'Executive summary' was found. The report opens with the "
                        "executive summary under that heading.")]
    words, figures = count_words(section), count_figures(section)
    found = []
    if words > SUMMARY_MAX_WORDS:
        found.append(problem(
            "summary-too-long", "executive summary",
            f"The executive summary is {words} words; the limit is {SUMMARY_MAX_WORDS}. Cut it: "
            "five sentences, one figure for each quantity, and leave the splits and ranges to "
            "the tables below."))
    if figures > SUMMARY_MAX_FIGURES:
        found.append(problem(
            "summary-too-many-figures", "executive summary",
            f"The executive summary holds {figures} figures; the limit is {SUMMARY_MAX_FIGURES}. "
            "Keep the figures a CFO must hear (P50 and P80 cost, NPV, payback, break-even, "
            "headcount) and leave the rest to the tables below."))
    return found


def check_brief(report_path: Path, against: list[Path]) -> list[dict]:
    """The CFO brief: two to three pages, and no figure that the reports beside it do
    not hold."""
    text = report_path.read_text(encoding="utf-8")
    words = count_words(text)
    found = []
    if words > BRIEF_MAX_WORDS:
        found.append(problem(
            "brief-too-long", "brief",
            f"The brief is {words} words; the limit is {BRIEF_MAX_WORDS} (about three pages). "
            "Cut it: keep every section, give each one its few deciding rows, and name the "
            "report that holds the full table. Do not drop a failed claim, a red flag or an "
            "assumption's owner to make room."))
    return (found + check_numbers(report_path, against, strict=True)
            + check_p80_pairs(text) + check_p80_allocations(text))


def check_cost(report_path: Path, against: list[Path],
               flags_path: Path | list[Path] | None = None) -> list[dict]:
    """`flags_path` is one saved red-flag output or several (one per cost model)."""
    found = (check_first_line(report_path) + check_summary_length(report_path)
             + check_numbers(report_path, against, strict=True))
    text = report_path.read_text(encoding="utf-8")
    flag_files = [] if flags_path is None else (
        [flags_path] if isinstance(flags_path, Path) else list(flags_path))
    missing = set()
    for flags_file in flag_files:
        for flag in json.loads(flags_file.read_text(encoding="utf-8")):
            name = flag["flag"]
            if name in missing:
                continue
            if name not in text and name.replace("_", " ") not in text.lower():
                missing.add(name)
                found.append(problem("red-flag-missing", name,
                                     f"The red flag '{name}' was raised and the report does "
                                     "not mention it. Report every flag with evidence and fix."))
    return found + check_p80_pairs(text) + check_p80_allocations(text)


_P50 = re.compile(r"\bP50\b", re.I)
_P80 = re.compile(r"\bP80\b", re.I)
_PAYBACK = re.compile(r"\bpay(?:s|ing)?[\s-]?back\b", re.I)
_MONTH_FIGURE = re.compile(r"\bmonths?\s+\d+\b", re.I)


def pairing_units(markdown: str) -> list[str]:
    """The places a P50 must find its P80: each table row (the header row included)
    and each sentence of prose. Code and quoted source text are left out."""
    text = _FENCED.sub(" ", markdown)
    text = re.sub(r"`[^`\n]*`", " ", text)
    text = re.sub(r"“[^”\n]*”|\"[^\"\n]*\"", " ", text)
    units = []
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            if not re.fullmatch(r"[\s|:-]*", line):
                units.append(line)
            continue
        units.extend(part for part in re.split(r"(?<=[.;!?])\s+(?=[A-Z(*_\d])", line) if part.strip())
    return units


_ALLOCATED = re.compile(r"\b(one[- ]time|recurring|vendor|labou?r|contingency|by year|year \d)\b", re.I)
_ALLOCATION_LABEL = re.compile(r"\b(share|shares|allocat\w*|apportion\w*|pro[- ]rata)\b", re.I)


def check_p80_allocations(markdown: str) -> list[dict]:
    """The engine calculates total cost, NPV, payback and slip cost at P80. A category's
    "P80" (one-time, recurring, vendor, labor, contingency, a year) is its share of the
    total P80 scenario. A row or sentence that gives one must say it is a share."""
    found = []
    for unit in pairing_units(markdown):
        has_figure = unit.lstrip().startswith("|") or bool(re.search(r"\d", _P50.sub(" ", _P80.sub(" ", unit))))
        if _P80.search(unit) and _ALLOCATED.search(unit) and not _ALLOCATION_LABEL.search(unit) and has_figure:
            found.append(problem(
                "p80-allocation-unlabelled", unit.strip()[:90],
                "A category figure at P80 (one-time, recurring, vendor, labor, contingency or a "
                "year) is the category's share of the total P80, not its own P80 percentile. "
                "Write 'share of the total P80', or leave it out."))
    return found


def check_p80_pairs(markdown: str) -> list[dict]:
    """Every P50 figure carries its modelled P80 in the same table row or sentence, and
    a payback month is given at both levels. Summaries, tables and the brief alike."""
    from scripts.cost_engine import METHOD     # here, not at the top: only this check needs the engine
    method_sentence = " ".join(METHOD["p50"].split()).rstrip(".;")
    found = []
    for unit in pairing_units(markdown):
        # The engine's own sentence on how P50 is made, copied word for word as the cost
        # skill asks, gives a formula and no P50 figure.
        if " ".join(re.sub(r"^\s*(?:[-*+]\s+)?", "", unit).split()).rstrip(".;") == method_sentence:
            continue
        # A table row (header included) labels a column of figures; prose must hold one.
        has_figure = unit.lstrip().startswith("|") or bool(re.search(r"\d", _P50.sub(" ", _P80.sub(" ", unit))))
        if _P50.search(unit) and not _P80.search(unit) and has_figure:
            found.append(problem(
                "p50-without-p80", unit.strip()[:90],
                "This row or sentence gives a P50 figure without its P80. Put the modelled "
                "P80 beside it, in the same row or sentence, from the engine's output."))
        elif (_PAYBACK.search(unit) and not _P80.search(unit) and not _P50.search(unit)
              and len(_MONTH_FIGURE.findall(unit)) == 1):
            found.append(problem(
                "payback-without-p80", unit.strip()[:90],
                "This gives one payback month and does not say which level it is. Give the "
                "payback month at P50 and at P80, in the same sentence."))
    return found


def check_decision(report_path: Path, result_path: Path, factcheck_path: Path | None = None,
                   against: list[Path] | None = None) -> list[dict]:
    result = json.loads(result_path.read_text(encoding="utf-8"))
    sources = [result_path, *(against or [])]
    found = check_first_line(report_path) + check_numbers(report_path, sources)
    text = report_path.read_text(encoding="utf-8")

    table = result.get("ev_table", [])
    every_best: set[str] = set()
    for column, flag in (("ev_p50", "best_at_p50"), ("ev_p80", "best_at_p80")):
        if not table:
            continue
        top = max(row[column] for row in table)
        marked = [row["option"] for row in table if row.get(flag)]
        best = [row["option"] for row in table if abs(row[column] - top) <= 1e-6]
        if sorted(marked) != sorted(best) and not set(marked) <= set(best):
            found.append(problem("best-option-inconsistent", column,
                                 f"The option marked best ({marked}) is not the one with the "
                                 f"highest {column} ({best}). Stop and report it."))
        every_best.update(best)
        if len(best) > 1 and not re.search(r"\b(?:ties?|tied|tying)\b", text, flags=re.I):
            found.append(problem("tie-not-stated", column,
                                 f"Options {best} are tied on {column}; the report must say so."))
        if len(best) == 1 and not marked:
            found.append(problem("best-option-inconsistent", column,
                                 f"No option is marked best on {column} although {best} has the "
                                 "highest value. Stop and report it."))
        chosen = (result.get("recommended") or {}).get(column[3:])
        if chosen and chosen not in best:
            found.append(problem("recommendation-not-best", column,
                                 f"The result recommends {chosen} at {column[3:].upper()}, but the "
                                 f"highest {column} belongs to {best}. The result is inconsistent: "
                                 "stop, report it and recommend nothing."))
    recommended = result.get("recommended") or {}
    names = {row["option"]: row.get("name", "") for row in table}
    # The recommendation is read where the report gives it: under its 'Recommendation'
    # heading when it has one. An option id is a whole word there, not a letter of one.
    section = re.search(r"^#{1,6}[ \t]*(?:\d+[.)][ \t]*)?Recommendation\b.*?(?=^#{1,6}[ \t]|\Z)",
                        text, flags=re.S | re.M | re.I)
    scope = section.group(0) if section else text

    def named(option: str) -> bool:
        return bool(re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", scope)) or (
            bool(names.get(option)) and names[option] in scope)

    for key in ("p50", "p80"):
        option = recommended.get(key)
        if option and not named(option):
            found.append(problem("recommendation-missing", key,
                                 f"The recommended option at {key.upper()} ({option}) is not "
                                 "named in the report's recommendation."))
    engines = {recommended.get("p50"), recommended.get("p80")} | every_best
    for option in names:
        if not recommended or option in engines:
            continue
        this = rf"\**(?:option\s+)?\**{re.escape(option)}(?![\w-])"
        if re.search(rf"\bbest option\b[^.\n]{{0,30}}?\bis:?\s+{this}"
                     rf"|\brecommend(?:s|ed|ing)?:?\s+{this}|\brecommendation(?:\s+is|:)\s+{this}"
                     rf"|(?<![\w-]){re.escape(option)}(?::[^,.;\n]{{0,40}})?\**\s+is\s+(?:the\s+)?best\b",
                     scope, flags=re.I):
            found.append(problem(
                "recommendation-not-the-engines", option,
                f"The report gives {option} as the best option. The engine's result is "
                f"{recommended.get('p50')} at P50 cost and {recommended.get('p80')} at P80 cost. "
                "Copy the recommendation from the engine's output."))
    if recommended and recommended.get("stable") is False and not re.search(
            r"depends on cost risk|\bdiffers?\b|\bdifferent options?\b|\bdisagree(?:s|ment)?\b",
            text, flags=re.I):
        found.append(problem("p50-p80-disagreement-not-stated", "recommendation",
                             "P50 and P80 point to different options and the report does not "
                             "say so. Say that P50 and P80 cost disagree, in those words."))
    if factcheck_path is not None and factcheck_path.is_file():
        report = FactCheckReport.model_validate(json.loads(factcheck_path.read_text("utf-8")))
        weak = (VerdictLabel.CONTRADICTED, VerdictLabel.OUTDATED, VerdictLabel.DISPUTED,
                VerdictLabel.UNVERIFIABLE)
        for verdict in report.verdicts:
            if verdict.verdict in weak and not re.search(
                    rf"\b{re.escape(verdict.claim_id)}\b", text):
                found.append(problem(
                    "failed-claim-not-carried", f"claim {verdict.claim_id}",
                    f"Claim {verdict.claim_id} is {verdict.verdict.value} and the decision "
                    "report does not mention it under 'What this rests on'."))
    return found


def _tables(markdown: str) -> list[list[dict]]:
    tables, rows, header = [], [], None
    for line in markdown.splitlines() + [""]:
        if line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if header is None:
                header = cells
            elif set("".join(cells)) <= set("-: "):
                continue
            else:
                rows.append(dict(zip(header, cells)))
        else:
            if header is not None:
                tables.append(rows)
            rows, header = [], None
    return tables


def check_digest(digest_path: Path, patch_path: Path | None = None,
                 feeds_path: Path | None = None, against: list[Path] | None = None,
                 registry: SourceRegistry | None = None, root: Path = ROOT) -> list[dict]:
    found = check_first_line(digest_path)
    text = digest_path.read_text(encoding="utf-8")
    registry = registry if registry is not None else load_registry()
    feeds_path = feeds_path or root / "watch" / "feeds.yaml"
    allowed = set().union(*registry_hosts(registry).values())
    if feeds_path.is_file():
        feeds = yamlsafe.load(feeds_path.read_text(encoding="utf-8")) or {}
        allowed |= {str(name).lower() for name in feeds.get("allowed_hosts", [])}
        allowed |= {name[4:] for name in list(allowed) if name.startswith("www.")}

    typed = 0
    for table in _tables(text):
        for row in table:
            kind = row.get("Type")
            if kind is None:
                continue
            typed += 1
            if not kind.startswith(WATCH_TYPES):
                found.append(problem("unknown-type", row.get("Item", "?")[:60],
                                     f"'{kind}' is not one of the six item types."))
            link = row.get("Link", "")
            for url in re.findall(r"https?://[^\s)|>]+", link):
                if host(url) not in allowed:
                    found.append(problem("link-off-list", url,
                                         "This link is not on an official registry or feed host."))
            if "Link" in row and not re.search(r"https://", link):
                found.append(problem("item-without-link", row.get("Item", "?")[:60],
                                     "Every classified item needs its https link."))
    if not typed:
        found.append(problem("no-items-table", "digest",
                             "No table with a Type column was found."))
    for heading in ("Top 3", "Releases", "Open decisions", "Proposed changes"):
        if not re.search(rf"^##\s+{heading}", text, flags=re.M | re.I):
            found.append(problem("section-missing", heading,
                                 f"The digest has no '{heading}' section."))
    if against:
        found += check_numbers(digest_path, against, only_section="Releases")

    if patch_path is not None:
        if not patch_path.is_file():
            found.append(problem("patch-missing", str(patch_path),
                                 "The digest names a patch file that does not exist."))
        else:
            patch = patch_path.read_text(encoding="utf-8")
            for quote in re.findall(r'^#\s+"([^"\n]+)"', patch, flags=re.M):
                if len(quote.split()) > 25:
                    found.append(problem("patch-quote-too-long", quote[:50],
                                         "A quote in the patch is longer than 25 words."))
            if re.search(r"^@@ ", patch, flags=re.M):
                run = subprocess.run(["git", "apply", "--check", str(patch_path.resolve())],
                                     cwd=root, capture_output=True, text=True)
                if run.returncode != 0:
                    found.append(problem(
                        "patch-not-clean", str(patch_path),
                        "The patch does not apply to the files as they are. Either it is "
                        "malformed or it has already been applied; a watch run never applies "
                        f"it. git said: {run.stderr.strip()[:200]}"))
    return found


def result_files(folder: Path) -> list[Path]:
    """What a skill saved beside its report: script output. Reports themselves
    (Markdown) are left out, or a report would vouch for its own figures. So are the
    pages saved under fetched/: any number on any fetched page would otherwise be an
    allowed figure."""
    keep = {".json", ".yaml", ".yml", ".txt", ".csv"}
    return [path for path in sorted(folder.iterdir())
            if path.is_file() and path.suffix.lower() in keep]


# ---------------------------------------------------------------- CLI


def render(kind: str, target: Path, problems: list[dict]) -> str:
    if not problems:
        return f"self-check {kind}: clean ({target})"
    lines = [f"self-check {kind}: {len(problems)} problem(s) in {target}"]
    lines += [f"  - [{p['code']}] {p['where']}: {p['message']}" for p in problems]
    lines.append("Fix each one in the output and run this again. Never loosen a result to "
                 "make a check pass. If a problem cannot be fixed, put it at the top of the "
                 "report under 'Self-check problems' and tell the user.")
    return "\n".join(lines)


def record(skill: str, kind: str, target: Path, problems: list[dict], events: str | Path
           ) -> None:
    if not problems:
        learn.log_event(skill, f"selfcheck:{kind}", "pass", run=str(target), path=events)
        return
    counts: dict[str, list[str]] = {}
    for item in problems:
        counts.setdefault(item["code"], []).append(item["where"])
    for code, places in counts.items():
        learn.log_event(skill, code, "fail", detail=", ".join(places)[:300], run=str(target),
                        path=events, count=len(places))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Self-checks on a skill's output.")
    parser.add_argument("--events", default=str(learn.EVENTS))
    parser.add_argument("--no-log", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    sub = parser.add_subparsers(dest="kind", required=True)

    p = sub.add_parser("factcheck")
    p.add_argument("report")
    p.add_argument("--decision", default=None)
    p.add_argument("--fetched", default=None)
    p.add_argument("--fast", action="store_true")

    p = sub.add_parser("cost")
    p.add_argument("report")
    p.add_argument("--against", nargs="*", default=[], help="the cost model and other inputs")
    p.add_argument("--flags", default=None,
                   help="default: every red_flags*.json beside the report")

    p = sub.add_parser("decision")
    p.add_argument("report")
    p.add_argument("--result", default=None, help="default: decision.json beside the report")
    p.add_argument("--factcheck", default=None,
                   help="default: factcheck.json beside the report")
    p.add_argument("--against", nargs="*", default=[], help="the record and its cost models")

    p = sub.add_parser("digest")
    p.add_argument("report")
    p.add_argument("--patch", default=None)
    p.add_argument("--feeds", default=None)
    p.add_argument("--against", nargs="*", default=[])

    p = sub.add_parser("brief")
    p.add_argument("report")
    p.add_argument("--against", nargs="*", default=[], help="the record and its cost models")

    p = sub.add_parser("pages", help="list the saved page text of a run with each file's hash")
    p.add_argument("report", metavar="fetched-folder")

    p = sub.add_parser("numbers")
    p.add_argument("report")
    p.add_argument("--skill", required=True, choices=sorted(set(SKILL_OF.values())))
    p.add_argument("--against", nargs="+", required=True)
    p.add_argument("--section", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    target = Path(args.report)
    paths = [Path(item) for item in getattr(args, "against", None) or []]
    try:
        if args.kind == "digest":
            # A watch that found nothing to diff leaves no diff folder. That is not a
            # reason to check nothing: say so and check the digest against the rest.
            for absent in [p for p in paths if not p.exists()]:
                print(f"note: {absent} does not exist; skipped, and the digest is checked "
                      "against the rest", file=sys.stderr)
            paths = [p for p in paths if p.exists()]
        missing = [str(p) for p in [target, *paths] if not p.exists()]
        if missing:
            raise FileNotFoundError("not found: " + ", ".join(missing))
        registry = load_registry(args.registry)
        if args.kind == "factcheck":
            problems = check_factcheck(
                target, Path(args.decision) if args.decision else None,
                Path(args.fetched) if args.fetched else None, args.fast, registry)
        elif args.kind == "cost":
            # One file per cost model when a decision reads several:
            # red_flags.json, or red_flags-<model_id>.json for each.
            flags = ([Path(args.flags)] if args.flags
                     else sorted(target.parent.glob("red_flags*.json")))
            if args.flags and not flags[0].is_file():
                # A typo in a path given on purpose must not pass the red-flag check by
                # skipping it.
                raise FileNotFoundError(f"not found: {flags[0]}")
            if not flags:
                print(f"note: no red_flags*.json beside {target}; red flags were not checked",
                      file=sys.stderr)
            if not result_files(target.parent):
                raise FileNotFoundError(
                    f"no saved script output beside {target}: save the engine and red-flag "
                    "JSON there first")
            problems = check_cost(target, result_files(target.parent) + paths,
                                  [item for item in flags if item.is_file()])
        elif args.kind == "decision":
            result = Path(args.result) if args.result else target.parent / "decision.json"
            factcheck = (Path(args.factcheck) if args.factcheck
                         else target.parent / "factcheck.json")
            if not result.is_file():
                raise FileNotFoundError(f"not found: {result}")
            if args.factcheck and not factcheck.is_file():
                raise FileNotFoundError(f"not found: {factcheck}")
            problems = check_decision(target, result, factcheck,
                                      result_files(target.parent) + paths)
        elif args.kind == "brief":
            beside = [path for name in ("cost-roi.md", "decision.md", "summary.md", "factcheck.md")
                      if (path := target.parent / name).is_file()]
            problems = check_brief(target, result_files(target.parent) + beside + paths)
        elif args.kind == "pages":
            rows = [{"file": str(path.relative_to(target)), "sha256": file_hash(path),
                     "bytes": path.stat().st_size,
                     "summary_reply": Page(path, path.read_text("utf-8", errors="ignore")).is_summary}
                    for path in saved_files(target)]
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                for row in rows:
                    print(f"{row['sha256']}  {row['bytes']:>9}  {row['file']}"
                          + ("  (reply is a summary)" if row["summary_reply"] else ""))
                if not rows:
                    print(f"no saved page text under {target}")
            return 0
        elif args.kind == "digest":
            problems = check_digest(
                target, Path(args.patch) if args.patch else None,
                Path(args.feeds) if args.feeds else None, paths, registry)
        else:
            problems = check_numbers(target, paths, args.section)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ValidationError, yaml.YAMLError) as error:
        # A missing file or a bad value explains itself; a slip in the data's shape does not.
        kind = f"{type(error).__name__}: " if isinstance(error, (TypeError, AttributeError)) else ""
        print(f"error: {kind}{error}", file=sys.stderr)
        return 1
    skill = SKILL_OF.get(args.kind) or args.skill
    if not args.no_log:
        record(skill, args.kind, target, problems, args.events)
    if args.json:
        print(json.dumps(problems, indent=2))
    else:
        print(render(args.kind, target, problems))
    return 2 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
