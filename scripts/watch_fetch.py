#!/usr/bin/env python3
"""Regulatory Watch fetcher: poll official feeds and pages for news. Standard library only.

    python3 scripts/watch_fetch.py                 # poll everything in watch/feeds.yaml
    python3 scripts/watch_fetch.py --no-gh         # skip the optional GitHub step
    python3 scripts/watch_fetch.py --check         # only report whether each URL responds
    python3 scripts/watch_fetch.py --baseline      # mark everything seen; write no inbox

NETWORK: this is one of three scripts allowed to make network calls (see .claude/CLAUDE.md).
Its own requests are HTTPS GETs ONLY to hosts listed under `allowed_hosts` in
watch/feeds.yaml. No POSTs, no credentials, no cookies, no proxies, no other hosts. A
redirect to a host that is not on the list is refused. Nothing from this machine is
sent beyond the request itself.

The one exception is the optional GitHub step (`optional_gh`): it runs the `gh`
command, which talks to api.github.com with the GitHub sign-in on this machine. It
only ever issues `gh auth status --hostname github.com` and
`gh api --hostname github.com --method GET`: github.com is named in both, so no
other host `gh` is signed in to (a GitHub Enterprise server, a GH_HOST setting) is
contacted. `--no-gh` switches it off.

What it does:
  * feeds          RSS 2.0 or Atom. New items are those whose id has not been seen.
  * pages_to_poll  No feed: the page text is hashed and a change is reported.
  * optional_gh    Read-only `gh api` GETs for issues updated since the last run,
                   only if `gh auth status` succeeds. Skipped silently otherwise.
                   Once it has started, a page it cannot read is an error of the run.

The first line of output names the feeds file that was read, and says so when it is
not the plugin's own watch/feeds.yaml (the state folder's copy, or --config).

State (ETags, seen ids, page hashes) is kept in watch/state.json. New items are
written to watch/inbox/YYYY-MM-DD.json (each file is written whole or not at all) with: feed id, tier, title, link, published,
guid, summary (first 500 characters, HTML stripped).

This script only detects. It never changes the source registry, a pinned release or
an eval answer key.

Exit codes: 0 no news, 10 news found, 1 error (news found before the error is still
written).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.parsers import expat

if __package__ in (None, ""):  # launchd runs `python3 scripts/watch_fetch.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import state  # noqa: E402  (standard library only)

ROOT = Path(__file__).resolve().parent.parent
# What the watch has seen goes in the state folder (scripts/state.py). The feeds are
# read from there when it has its own copy, else from the plugin.
WATCH = state.path("watch")
CONFIG = state.shipped("watch", "feeds.yaml")
STATE = WATCH / "state.json"
INBOX = WATCH / "inbox"

TIMEOUT_SECONDS = 10             # for each connect and each read
TOTAL_SECONDS = 120              # for one download, all attempts together
RETRIES = 2                      # so at most three attempts
RETRY_PAUSE_SECONDS = 1.0
MAX_BYTES = 8 * 1024 * 1024      # refuse anything larger than a feed could sensibly be
READ_CHUNK = 64 * 1024
SUMMARY_CHARS = 500
SUMMARY_SOURCE_CHARS = 20000     # text looked at to make a title or a 500-character summary
MAX_SEEN = 2000                  # ids remembered per feed
USER_AGENT = "decision-assurance-regulatory-watch/0.1"

EXIT_NO_NEWS, EXIT_NEWS, EXIT_ERROR = 0, 10, 1

ATOM = "{http://www.w3.org/2005/Atom}"


class WatchError(Exception):
    """A fetch or parse problem for one source. The run carries on with the others."""


class HostNotAllowed(WatchError):
    """Raised before any request to a host that is not on the allowlist."""


# --- configuration ------------------------------------------------------------------


def _scalar(text: str):
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        return [_scalar(part) for part in inner.split(",")] if inner else []
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    return text


def _strip_comment(line: str) -> str:
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def parse_config(text: str) -> dict:
    """Read the small subset of YAML that watch/feeds.yaml uses.

    Top-level keys, each holding a list. A list item is a scalar (`- value`) or a
    mapping (`- key: value` followed by indented `key: value` lines). Values are
    scalars or inline lists (`[a, b]`). Anything else is an error, so a file this
    parser cannot read is never half-read.
    """
    config: dict = {}
    key = None
    item = None
    for number, raw in enumerate(text.splitlines(), start=1):
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip()
        if indent == 0:
            if not body.endswith(":") and ":" in body:
                name, value = body.split(":", 1)
                config[name.strip()] = _scalar(value)
                key, item = None, None
                continue
            if not body.endswith(":"):
                raise WatchError(f"feeds.yaml line {number}: expected 'key:'")
            key = body[:-1].strip()
            config[key] = []
            item = None
        elif body.startswith("- "):
            if key is None:
                raise WatchError(f"feeds.yaml line {number}: list item outside a key")
            entry = body[2:].strip()
            if re.match(r"^[A-Za-z_][\w-]*:(\s|$)", entry):
                name, value = entry.split(":", 1)
                item = {name.strip(): _scalar(value)}
                config[key].append(item)
            else:
                item = None
                config[key].append(_scalar(entry))
        else:
            if item is None or ":" not in body:
                raise WatchError(f"feeds.yaml line {number}: cannot read '{body}'")
            name, value = body.split(":", 1)
            if not value.strip():
                raise WatchError(f"feeds.yaml line {number}: nested values are not supported")
            item[name.strip()] = _scalar(value)
    return config


def load_config(path: Path = CONFIG) -> dict:
    config = parse_config(Path(path).read_text(encoding="utf-8"))
    hosts = config.get("allowed_hosts")
    if not isinstance(hosts, list) or not hosts:
        raise WatchError("feeds.yaml: allowed_hosts is missing or empty")
    for section in ("feeds", "pages_to_poll"):
        for entry in config.get(section, []):
            if not isinstance(entry, dict) or not {"id", "url", "tier"} <= set(entry):
                raise WatchError(f"feeds.yaml: every {section} entry needs id, url and tier")
            check_host(entry["url"], hosts)
    return config


# --- the only door to the network ---------------------------------------------------


def _refuse(url, reason: str):
    raise HostNotAllowed(f"refused {url!r}: {reason}")


def check_host(url: str, allowed_hosts: list) -> str:
    """Return the URL's host if the URL is https and the host is on the allowlist.

    The part between `https://` and the path must be exactly an allowed host, or that
    host followed by `:443`. Anything a URL parser and an HTTP client could read
    differently is refused: user names, percent-escapes, backslashes, other ports,
    and whitespace or control characters anywhere in the URL.
    """
    if not isinstance(url, str):
        _refuse(url, "not a URL")
    if any(ord(char) <= 0x20 or ord(char) == 0x7F for char in url):
        _refuse(url, "whitespace or a control character in the URL")
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError as error:             # a malformed bracketed host, for one
        _refuse(url, f"not a URL this script can read ({error})")
    if parts.scheme != "https":
        _refuse(url, "only https is allowed")
    netloc = parts.netloc
    if "@" in netloc:
        _refuse(url, "credentials in a URL are not allowed")
    if "%" in netloc or "\\" in netloc:
        _refuse(url, "a percent-escape or a backslash in the host is not allowed")
    host = netloc.lower()
    if host.endswith(":443"):
        host = host[:-4]
    if not host or host not in {str(h).lower() for h in allowed_hosts}:
        _refuse(url, f"host '{host}' is not in allowed_hosts")
    return host


class _AllowlistRedirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only if its target passes `check_host`, and only as a GET.

    308 is handled here as well, so the behaviour is the same on Python 3.9 (whose
    standard handler does not know 308) as on later versions.
    """

    def __init__(self, allowed_hosts: list):
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_host(newurl, self.allowed_hosts)
        if req.get_method() != "GET" or code not in (301, 302, 303, 307, 308):
            raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)
        kept = {name: value for name, value in req.headers.items()
                if name.lower() not in ("content-length", "content-type")}
        return urllib.request.Request(newurl, headers=kept, origin_req_host=req.origin_req_host,
                                      unverifiable=True, method="GET")

    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302


def _build_opener(allowed_hosts: list, *extra_handlers):
    """The opener every request goes through. `ProxyHandler({})` switches proxies off:
    without it urllib would send requests to whatever HTTPS_PROXY or the macOS system
    proxy settings name, which is a host outside the allowlist."""
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _AllowlistRedirects(allowed_hosts), *extra_handlers)


def _default_open(allowed_hosts: list):
    opener = _build_opener(allowed_hosts)

    def open_url(request, timeout):
        return opener.open(request, timeout=timeout)

    return open_url


def _open_within(open_url, request, seconds: float, url: str):
    """`open_url(request, TIMEOUT_SECONDS)`, given up on after `seconds` of wall-clock
    time. The socket timeout bounds each connect and each read, not the whole of the
    connect and the header lines, which a server can stretch one slow byte at a time."""
    box = {}
    gave_up = threading.Event()

    def work():
        try:
            box["reply"] = open_url(request, TIMEOUT_SECONDS)
        except BaseException as error:      # handed to the caller below, whatever it is
            box["error"] = error
        if gave_up.is_set() and "reply" in box:
            close = getattr(box["reply"], "close", None)
            if close:
                close()                     # nobody is waiting for this reply any more

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(max(seconds, 0))
    if thread.is_alive():
        gave_up.set()
        raise WatchError(f"{url}: gave up after {TOTAL_SECONDS} seconds (no reply had started)")
    if "error" in box:
        raise box["error"]
    return box["reply"]


def _read_capped(response, url: str, deadline: float, clock) -> bytes:
    """The body, read in pieces so that neither its size nor the time it takes is
    unbounded."""
    read = getattr(response, "read1", None) or response.read
    pieces, size = [], 0
    while True:
        if clock() > deadline:
            raise WatchError(f"{url}: gave up after {TOTAL_SECONDS} seconds")
        piece = read(min(READ_CHUNK, MAX_BYTES + 1 - size))
        if not piece:
            return b"".join(pieces)
        pieces.append(piece)
        size += len(piece)
        if size > MAX_BYTES:
            raise WatchError(f"{url}: response is larger than {MAX_BYTES} bytes")


def http_get(
    url: str,
    allowed_hosts: list,
    etag: str | None = None,
    last_modified: str | None = None,
    open_url=None,
    sleep=time.sleep,
    clock=time.monotonic,
    retries: int = RETRIES,
    with_headers: bool = False,
) -> dict:
    """One conditional GET. Returns {'status', 'body', 'etag', 'last_modified'}.

    `retries` is how many more attempts follow a failed one (scripts.fetch_page passes 0
    and does its own waiting). With `with_headers`, the reply also carries
    'content_type' (the Content-Type header, or None). The WatchError raised after an
    HTTP error status also carries that reply's Retry-After header as `retry_after`
    (None when there was none).

    status 304 means not modified (body is b''). Raises HostNotAllowed before any
    request to a host that is not allowed, and WatchError for every other failure:
    after the retries run out, when the body is too large, or when the whole download
    (the connect and the header lines included) takes longer than TOTAL_SECONDS. A body
    shorter than its Content-Length counts as a failed attempt. The WatchError raised
    after an HTTP error status carries it as `http_status`.

    With DA_NO_NETWORK=1 in the environment (an offline eval run) it makes no request and
    raises HostNotAllowed, for every caller: fetch_page, rules_diff, ism_diff, the watch.
    """
    if os.environ.get("DA_NO_NETWORK", "").strip() == "1":
        _refuse(url, "network disabled for this run (DA_NO_NETWORK)")
    check_host(url, allowed_hosts)
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    request = urllib.request.Request(url, headers=headers, method="GET")
    open_url = open_url or _default_open(allowed_hosts)
    deadline = clock() + TOTAL_SECONDS
    problem, http_status, retry_after = "no attempt made", None, None
    for attempt in range(retries + 1):
        now = clock()
        if now > deadline:
            raise WatchError(f"{url}: gave up after {TOTAL_SECONDS} seconds ({problem})")
        try:
            response = _open_within(open_url, request, deadline - now, url)
            try:
                body = _read_capped(response, url, deadline, clock)
            finally:
                close = getattr(response, "close", None)
                if close:
                    close()
            # A connection closed early gives a short body and no error. A body shorter
            # than the reply said it would be is a failed download, tried again.
            promised = str(response.headers.get("Content-Length") or "").strip()
            if promised.isdigit() and len(body) < int(promised) and not response.headers.get("Transfer-Encoding"):
                raise http.client.IncompleteRead(body, int(promised) - len(body))
            reply = {
                "status": getattr(response, "status", 200),
                "body": body,
                "etag": response.headers.get("ETag"),
                "last_modified": response.headers.get("Last-Modified"),
            }
            if with_headers:
                reply["content_type"] = response.headers.get("Content-Type")
            return reply
        except WatchError:                  # includes HostNotAllowed from a redirect
            raise
        except urllib.error.HTTPError as error:
            if error.code == 304:
                return {"status": 304, "body": b"", "etag": etag, "last_modified": last_modified}
            problem, http_status = f"HTTP {error.code}", error.code
            retry_after = error.headers.get("Retry-After") if error.headers is not None else None
            if error.code < 500 and error.code != 429:
                break                   # a 4xx will not get better on retry
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            problem = str(getattr(error, "reason", error)) or error.__class__.__name__
        except http.client.InvalidURL as error:
            problem = f"not a URL this client can request: {error}"
            break
        except http.client.HTTPException as error:
            problem = f"broken HTTP reply ({error.__class__.__name__}: {error})"
        except ValueError as error:
            problem = f"{error.__class__.__name__}: {error}"
            break
        if attempt < retries:
            sleep(RETRY_PAUSE_SECONDS * (attempt + 1))
    failure = WatchError(f"{url}: {problem}")
    failure.http_status = http_status if problem.startswith("HTTP ") else None   # of the last attempt
    failure.retry_after = retry_after if problem.startswith("HTTP ") else None
    raise failure


# --- parsing --------------------------------------------------------------------------


_OPENING = re.compile(r"<(script|style)\b", re.IGNORECASE)
_CLOSING = re.compile(r"</(script|style)\s*>", re.IGNORECASE)


def _drop_elements(text: str) -> str:
    """Replace each <script ...>...</script> and <style ...>...</style> block with a
    space. The result is what `re.sub(r"(?is)<(script|style)\\b.*?</\\1\\s*>", " ", text)`
    gives, but in two passes over the text: that pattern rescans the rest of the text
    for every unclosed tag, which takes minutes on a hostile 8 MB page."""
    closings = {}
    for match in _CLOSING.finditer(text):
        closings.setdefault(match.group(1).lower(), []).append((match.start(), match.end()))
    reached = dict.fromkeys(closings, 0)
    pieces, position = [], 0
    for match in _OPENING.finditer(text):
        if match.start() < position:
            continue                                  # inside a block already dropped
        name = match.group(1).lower()
        found = closings.get(name)
        if not found:
            continue
        index = reached[name]
        while index < len(found) and found[index][0] < match.end():
            index += 1
        reached[name] = index
        if index == len(found):
            continue                                  # never closed: left as it is
        pieces += [text[position:match.start()], " "]
        position = found[index][1]
    pieces.append(text[position:])
    return "".join(pieces)


def _drop_tags(text: str) -> str:
    """Replace every <...> with a space: `re.sub(r"(?s)<[^>]+>", " ", text)` in one pass."""
    pieces, position, search = [], 0, 0
    while True:
        start = text.find("<", search)
        end = text.find(">", start + 1) if start >= 0 else -1
        if end < 0:
            break                                     # no further complete tag
        if end == start + 1:
            search = start + 1                        # "<>" is not a tag
            continue
        pieces += [text[position:start], " "]
        position = search = end + 1
    pieces.append(text[position:])
    return "".join(pieces)


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    return " ".join(html.unescape(_drop_tags(_drop_elements(text))).split())


def summarise(text: str | None) -> str:
    return strip_html((text or "")[:SUMMARY_SOURCE_CHARS])[:SUMMARY_CHARS]


def _refuse_declarations(data: bytes) -> None:
    """Parse once with handlers that stop at the first DOCTYPE or entity declaration,
    whatever encoding the document is in. Nothing is expanded before the stop."""

    def refuse(*_args):
        raise WatchError("feed declares a DOCTYPE or an entity; refused")

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    parser.UnparsedEntityDeclHandler = refuse
    try:
        parser.Parse(data, True)
    except expat.ExpatError as error:
        raise WatchError(f"feed is not well-formed XML: {error}") from None
    except (LookupError, ValueError) as error:      # an encoding Python does not know or cannot stream
        raise WatchError(f"feed is in an encoding this script cannot read: {error}") from None


def _safe_xml(data: bytes) -> ET.Element:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data[:4]:
        raise WatchError("feed is not UTF-8 (UTF-16 or UTF-32); refused")
    low = data.lower()
    if b"<!doctype" in low or b"<!entity" in low:
        raise WatchError("feed declares a DOCTYPE or an entity; refused")
    _refuse_declarations(data)
    try:
        return ET.fromstring(data)
    except ET.ParseError as error:
        raise WatchError(f"feed is not well-formed XML: {error}") from None
    except (LookupError, ValueError) as error:
        raise WatchError(f"feed is in an encoding this script cannot read: {error}") from None


def _text(element, path: str) -> str:
    found = element.find(path) if element is not None else None
    return (found.text or "").strip() if found is not None else ""


def parse_feed(data: bytes) -> list:
    """Items of an RSS 2.0 or Atom document, newest first as the feed lists them."""
    root = _safe_xml(data)
    items = []
    if root.tag == f"{ATOM}feed":
        for entry in root.findall(f"{ATOM}entry"):
            link = ""
            for candidate in entry.findall(f"{ATOM}link"):
                if candidate.get("rel", "alternate") == "alternate":
                    link = candidate.get("href", "")
                    break
            if not link:
                first = entry.find(f"{ATOM}link")
                link = first.get("href", "") if first is not None else ""
            body = _text(entry, f"{ATOM}summary") or _text(entry, f"{ATOM}content")
            guid = _text(entry, f"{ATOM}id") or link
            items.append(
                {
                    "title": summarise(_text(entry, f"{ATOM}title")),
                    "link": link,
                    "published": _text(entry, f"{ATOM}updated") or _text(entry, f"{ATOM}published"),
                    "guid": guid,
                    "summary": summarise(body),
                }
            )
    elif root.tag == "rss":
        for item in root.findall("channel/item"):
            link = _text(item, "link")
            items.append(
                {
                    "title": summarise(_text(item, "title")),
                    "link": link,
                    "published": _text(item, "pubDate"),
                    "guid": _text(item, "guid") or link,
                    "summary": summarise(_text(item, "description")),
                }
            )
    else:
        raise WatchError(f"not an RSS 2.0 or Atom feed (root element <{root.tag}>)")
    return [item for item in items if item["guid"]]


def page_hash(data: bytes) -> str:
    """Hash of a page's visible text, so markup and whitespace noise do not move it."""
    text = strip_html(data.decode("utf-8", errors="replace"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- state ----------------------------------------------------------------------------


def write_whole(path: Path, text: str) -> None:
    """Write `text` to `path`, or leave the file that is there as it was: the text goes
    to `<name>.part` first and takes the file's place only when all of it is written.
    A write that stops part-way (a full disk, a killed run) never cuts the old file short."""
    path = Path(path)
    part = path.with_name(path.name + ".part")
    try:
        part.write_text(text, encoding="utf-8")
        os.replace(part, path)
    except OSError:
        try:
            part.unlink()
        except OSError:
            pass
        raise


def load_state(path: Path = STATE) -> dict:
    path = Path(path)
    if not path.is_file():
        return {"feeds": {}, "pages": {}, "gh": {}, "last_run": None}
    state = json.loads(path.read_text(encoding="utf-8"))
    for key in ("feeds", "pages", "gh"):
        state.setdefault(key, {})
    state.setdefault("last_run", None)
    return state


def save_state(state: dict, path: Path = STATE) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_whole(path, json.dumps(state, indent=2, sort_keys=True) + "\n")


def write_inbox(items: list, day: datetime.date, folder: Path = INBOX, problems: list | None = None) -> Path:
    """Append today's new items to watch/inbox/YYYY-MM-DD.json, without duplicates.

    If the file already there cannot be read as a list of items, it is kept under
    another name (never deleted), the new items go into a fresh file, and a sentence
    saying so is appended to `problems`.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day.isoformat()}.json"
    existing = []
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(existing, list) or not all(isinstance(item, dict) for item in existing):
                raise ValueError("not a list of items")
        except ValueError as error:
            number = 1
            while (folder / f"{path.name}.unreadable-{number}").exists():
                number += 1
            kept = folder / f"{path.name}.unreadable-{number}"
            path.rename(kept)
            existing = []
            if problems is not None:
                problems.append(f"{path} could not be read ({error}); it was kept as {kept.name} "
                                "and today's items were written to a new file")
    known = {(item.get("feed"), item.get("guid")) for item in existing}
    for item in items:
        if (item["feed"], item["guid"]) not in known:
            existing.append(item)
            known.add((item["feed"], item["guid"]))
    write_whole(path, json.dumps(existing, indent=2) + "\n")
    return path


# --- polling --------------------------------------------------------------------------


def poll_feed(feed: dict, state: dict, allowed_hosts: list, open_url=None, sleep=time.sleep) -> list:
    """New items of one feed. Updates the feed's entry in `state`."""
    record = state["feeds"].setdefault(feed["id"], {"seen": []})
    reply = http_get(
        feed["url"], allowed_hosts, record.get("etag"), record.get("last_modified"),
        open_url=open_url, sleep=sleep,
    )
    if reply["status"] == 304:
        return []
    parsed = parse_feed(reply["body"])
    # Only now: a body that could not be parsed must be asked for again next time,
    # not answered with "304 Not Modified".
    record["etag"], record["last_modified"] = reply["etag"], reply["last_modified"]
    seen = set(record["seen"])
    new = []
    for item in parsed:
        if item["guid"] in seen:
            continue
        seen.add(item["guid"])
        record["seen"].append(item["guid"])
        new.append({"feed": feed["id"], "tier": feed["tier"], **item})
    # Forget the oldest ids that have left the feed, never one the feed still lists:
    # an id forgotten while it is in the feed would be reported as new on every run.
    current = {item["guid"] for item in parsed}
    past = [guid for guid in record["seen"] if guid not in current]
    forget = set(past[:max(len(past) - max(MAX_SEEN - len(current), 0), 0)])
    record["seen"] = [guid for guid in record["seen"] if guid not in forget]
    return new


def poll_page(page: dict, state: dict, allowed_hosts: list, now: str, open_url=None, sleep=time.sleep) -> list:
    """One item if the page's text changed since it was last seen. The first sight of
    a page records a baseline and reports nothing."""
    record = state["pages"].setdefault(page["id"], {})
    reply = http_get(
        page["url"], allowed_hosts, record.get("etag"), record.get("last_modified"),
        open_url=open_url, sleep=sleep,
    )
    if reply["status"] == 304:
        return []
    digest = page_hash(reply["body"])
    record["etag"], record["last_modified"] = reply["etag"], reply["last_modified"]
    previous = record.get("hash")
    record["hash"] = digest
    if previous is None or previous == digest:
        return []
    return [
        {
            "feed": page["id"],
            "tier": page["tier"],
            "title": f"Page changed: {page['id']}",
            "link": page["url"],
            "published": now,
            "guid": digest,
            "summary": summarise(reply["body"].decode("utf-8", errors="replace")),
        }
    ]


GH_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9_.-]+\Z", re.ASCII)
GH_SINCE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", re.ASCII)


GH_HOST = "github.com"   # named in every `gh` call, so no other host `gh` is signed in to is contacted
GH_PER_PAGE = 30
GH_MAX_PAGES = 20   # at most 600 updated issues per repository per run


def gh_issues_command(repo: str, since: str | None = None, page: int = 1) -> list:
    """The only `gh api` command this component ever builds: one read of a repository's
    issues, with the method forced to GET and no field or input flags (the query is
    part of the path, so `gh` has nothing to send as a body). The repository name and
    the timestamp are checked first, so neither can change the path or add an option."""
    if not isinstance(repo, str) or not GH_REPO.match(repo) or ".." in repo:
        raise WatchError(f"optional_gh: '{repo}' is not an owner/name repository")
    if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= GH_MAX_PAGES:
        raise WatchError(f"optional_gh: page {page!r} is out of range")
    path = f"repos/{repo}/issues?state=all&sort=updated&direction=desc&per_page={GH_PER_PAGE}"
    if since:
        if not isinstance(since, str) or not GH_SINCE.match(since):
            raise WatchError(f"optional_gh: '{since}' is not a timestamp")
        path += f"&since={since}"
    if page > 1:
        path += f"&page={page}"
    return ["gh", "api", "--hostname", GH_HOST, "--method", "GET", path]


def gh_available(run=None) -> bool:
    run = run or subprocess.run
    try:
        return run(["gh", "auth", "status", "--hostname", GH_HOST], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def poll_gh(entries: list, state: dict, now: str, run=None, errors: list | None = None) -> list:
    """Issues updated since the last run, through read-only `gh api` GET calls.

    Repository discussions are not polled: GitHub serves them only through GraphQL,
    which is a POST, and this component makes no POSTs.

    A page that could not be read, and a repository with more updated issues than one
    run reads, are each appended to `errors` as {'source', 'error'}.
    """
    run = run or subprocess.run
    new = []
    for entry in entries:
        repo = entry["repo"]
        if "issues" not in entry.get("kinds", []):
            continue
        record = state["gh"].setdefault(repo, {"seen": []})
        # Read every page: GitHub returns at most GH_PER_PAGE issues per call, and
        # stopping at the first page drops the rest. `since` moves forward only when
        # every page was read, so a failed page is read again on the next run.
        issues: list = []
        complete, failed, page = False, None, 0
        for page in range(1, GH_MAX_PAGES + 1):
            try:
                command = gh_issues_command(repo, record.get("since"), page)
                done = run(command, capture_output=True, timeout=60)
            except (WatchError, OSError, subprocess.SubprocessError) as error:
                failed = str(error) or error.__class__.__name__
                break
            if done.returncode != 0:
                said = (getattr(done, "stderr", b"") or b"").decode("utf-8", errors="replace")
                failed = f"`gh api` exited with {done.returncode}: {' '.join(said.split())[:200]}"
                break
            try:
                batch = json.loads(done.stdout.decode("utf-8"))
            except ValueError:
                batch = None
            if not isinstance(batch, list):
                failed = "`gh api` did not return a list of issues"
                break
            issues.extend(batch)
            if len(batch) < GH_PER_PAGE:
                complete = True
                break
        if failed is not None and errors is not None:
            errors.append({"source": f"gh-issues:{repo}",
                           "error": f"page {page} of the issues was not read ({failed}); they are read again on the next run"})
        if failed is None and not complete:
            # Every page was full: the newest GH_PER_PAGE * GH_MAX_PAGES updates were read,
            # newest first, so everything updated up to now and not read is older than
            # those. Move on from here; staying would read the same pages on every run.
            complete = True
            if errors is not None:
                errors.append({"source": f"gh-issues:{repo}",
                               "error": f"only the {len(issues)} most recently updated issues were read; "
                                        "issues updated before those"
                                        + (f" and since {record['since']}" if record.get("since") else "")
                                        + " were not read and will not be reported"})
        if not issues and not complete:
            continue
        seen = set(record["seen"])
        for issue in issues:
            if not isinstance(issue, dict) or "pull_request" in issue:
                continue
            guid = f"{issue.get('html_url')}@{issue.get('updated_at')}"
            if guid in seen:
                continue
            record["seen"].append(guid)
            new.append(
                {
                    "feed": f"gh-issues:{repo}",
                    "tier": "discussion",
                    "title": summarise(issue.get("title")),
                    "link": issue.get("html_url", ""),
                    "published": issue.get("updated_at", ""),
                    "guid": guid,
                    "summary": summarise(issue.get("body")),
                }
            )
        record["seen"] = record["seen"][-MAX_SEEN:]
        if complete:
            record["since"] = now
    return new


def run_watch(
    config: dict,
    state: dict,
    now: datetime.datetime | None = None,
    use_gh: bool = True,
    open_url=None,
    sleep=time.sleep,
    run=None,
) -> dict:
    """Poll every source. Returns {'items': [...], 'errors': [...]} and updates `state`."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    hosts = config["allowed_hosts"]
    items, errors = [], []
    for feed in config.get("feeds", []):
        try:
            items += poll_feed(feed, state, hosts, open_url=open_url, sleep=sleep)
        except (WatchError, ValueError, http.client.HTTPException) as error:
            errors.append({"source": feed["id"], "error": str(error) or error.__class__.__name__})
    for page in config.get("pages_to_poll", []):
        try:
            items += poll_page(page, state, hosts, stamp, open_url=open_url, sleep=sleep)
        except (WatchError, ValueError, http.client.HTTPException) as error:
            errors.append({"source": page["id"], "error": str(error) or error.__class__.__name__})
    if use_gh and config.get("optional_gh") and gh_available(run):
        items += poll_gh(config["optional_gh"], state, stamp, run=run, errors=errors)
    state["last_run"] = stamp
    return {"items": items, "errors": errors}


def check_urls(config: dict, open_url=None, sleep=time.sleep) -> list:
    """Whether each configured URL responds, without touching state or the inbox."""
    rows = []
    for section in ("feeds", "pages_to_poll"):
        for entry in config.get(section, []):
            try:
                reply = http_get(entry["url"], config["allowed_hosts"], open_url=open_url, sleep=sleep)
                detail = f"{len(reply['body'])} bytes"
                if section == "feeds":
                    detail += f", {len(parse_feed(reply['body']))} items"
                rows.append({"id": entry["id"], "url": entry["url"], "ok": True, "detail": detail})
            except WatchError as error:
                rows.append({"id": entry["id"], "url": entry["url"], "ok": False, "detail": str(error)})
    return rows


def own_feeds_file(path: Path) -> bool:
    """True when `path` is the watch/feeds.yaml that ships with the plugin."""
    try:
        return Path(path).resolve() == (ROOT / "watch" / "feeds.yaml").resolve()
    except OSError:
        return False


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Poll official feeds and pages for news.")
    parser.add_argument("--config", default=str(CONFIG))
    parser.add_argument("--state", default=str(STATE))
    parser.add_argument("--inbox", default=str(INBOX))
    parser.add_argument("--no-gh", action="store_true",
                        help="skip the optional GitHub step (no `gh` command is run at all)")
    parser.add_argument("--check", action="store_true", help="only test that each URL responds")
    parser.add_argument("--baseline", action="store_true",
                        help="record everything as seen and write no inbox file")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        config = load_config(Path(args.config))
    except (OSError, WatchError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_ERROR
    # Which file decides the hosts this run may contact. The state folder's copy, or a
    # --config file, takes the place of the plugin's own: say so every time.
    own = own_feeds_file(args.config)
    if args.check or not args.json:
        print(f"feeds file: {args.config}" + ("" if own else " (NOT the plugin's own watch/feeds.yaml: this "
                                              "file's allowed_hosts decide which hosts are contacted)"))

    if args.check:
        rows = check_urls(config)
        for row in rows:
            print(f"{'ok  ' if row['ok'] else 'FAIL'} {row['id']:<28} {row['url']}  ({row['detail']})")
        return EXIT_NO_NEWS if all(row["ok"] for row in rows) else EXIT_ERROR

    try:
        state = load_state(Path(args.state))
    except (OSError, ValueError) as error:
        print(f"error: cannot read state: {error}", file=sys.stderr)
        return EXIT_ERROR
    now = datetime.datetime.now(datetime.timezone.utc)
    result = run_watch(config, state, now, use_gh=not args.no_gh)
    items, errors = result["items"], result["errors"]
    path = None
    # The inbox first, the state second: if the inbox cannot be written the items are
    # not marked as seen, so the next run finds them again.
    try:
        if items and not args.baseline:
            notes = []
            path = write_inbox(items, datetime.date.today(), Path(args.inbox), notes)
            errors += [{"source": "inbox", "error": note} for note in notes]
        save_state(state, Path(args.state))
    except OSError as error:
        print(f"error: could not write the inbox or the state, so nothing was marked as seen: {error}",
              file=sys.stderr)
        return EXIT_ERROR

    if args.json:
        print(json.dumps({"items": items, "errors": errors, "inbox": str(path) if path else None,
                          "feeds_file": str(args.config), "feeds_file_is_the_plugins_own": own}, indent=2))
    else:
        if args.baseline:
            print(f"baseline recorded: {len(items)} items marked as seen; no inbox file written")
        elif items:
            print(f"{len(items)} new item(s) written to {path}")
            for item in items:
                print(f"  [{item['feed']}] {item['published']}  {item['title']}")
        else:
            print("no news")
        for error in errors:
            print(f"error: {error['source']}: {error['error']}", file=sys.stderr)
    if errors:
        return EXIT_ERROR
    return EXIT_NEWS if items and not args.baseline else EXIT_NO_NEWS


if __name__ == "__main__":
    sys.exit(main())
