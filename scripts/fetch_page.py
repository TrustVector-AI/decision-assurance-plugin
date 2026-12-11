"""Read one official page with a plain HTTPS GET and save its text exactly as served.

WebFetch hands a page to a model that may summarise it, and models differ in how
often they get the page's own words back. This script takes no model: it saves the
page's text, so the words quoted from it are the page's words, whichever model runs
the check. Use it for any page on a host in watch/feeds.yaml `allowed_hosts`.

    python3 -m scripts.fetch_page <url> --out <fetched folder>/<registry-id>.txt
    python3 -m scripts.fetch_page --snapshot <url> --into <replay folder>

What is saved for `--out <folder>/<name>.txt`:

- `<name>.txt`: a `--- <url> ---` line, then the page's text. With `--append`, the page
  is added under its own `--- <url> ---` line to a file already saved for the same
  registry entry (one file per entry, as the fact-check skill keeps them).
- `<name>.raw/<n>.<html|txt>.raw`: the bytes the server sent for the n-th page of the
  file (1 for the first, 2 for the next `--append`, ...). A fresh fetch without
  `--append` clears the old ones. The `.raw` ending keeps them out of the folders of
  page text that scripts.selfcheck reads.
- `<name>.fetch.json`: `{"pages": [...]}`, one entry per page: tool, extractor_version
  (EXTRACTOR_VERSION: changes whenever the way text is taken out of a page changes),
  url, HTTP status, content_type, body_sha256 (the bytes served), text_sha256 (the
  text written for that page, without its `---` line), raw_file (path of the raw bytes,
  relative to the folder), text_file, retrieved_at; and for a replayed page
  `"replay": true` and captured_at.

A PDF, workbook or other binary document is never decoded as text. Whether a reply is
one is decided from its first bytes (PDF, zip, OLE) and its Content-Type header,
before anything is decoded. Its bytes are saved beside `--out` (`<name>.pdf`, `.xlsx`,
`.xls`, ...) and the JSON line says `"binary": true` and gives the scripts.extract_text
command to run.

Prints a JSON line. Exit 0 when the page was read; exit 2 when it was not, with
`failure` set to one of: refused (HTTP 401/403/429/503), not-found (404/410), timeout,
empty (no text came out), not-allowed (host outside allowed_hosts, network switched
off, or a page not in the replay snapshot), error (anything else). Nothing is written
on a failure. A failure is the fetch failure the skill records on an Unverifiable
verdict (`fetch_attempts`).

Retries: a timeout, or a refusal with HTTP 429 or 503, is tried up to RETRIES more
times, waiting as the server's Retry-After header says (seconds or an HTTP date, at
most RETRY_AFTER_CAP_SECONDS) or else BACKOFF_BASE_SECONDS doubled each time, with
jitter, at most BACKOFF_CAP_SECONDS.

Environment:

- `DA_NO_NETWORK=1`: no request is made; every live fetch fails `not-allowed` ("network
  disabled for this run (DA_NO_NETWORK)"). `not-allowed` is not a kind that means the
  source could not be reached, so a run with the network off cannot claim "blocked".
- `DA_REPLAY_DIR=<folder>`: pages are served from a recorded snapshot, never the
  network. The folder holds `index.json`: `{"pages": [{"url", "file" (path of the saved
  raw bytes, relative to the folder), "content_type", "captured_at", "approved_by",
  "approved"}]}`. Only entries with `"approved": true` count; any other URL fails
  `not-allowed` ("not recorded in the replay snapshot"). The text file's line reads
  `--- <url> --- (replayed snapshot captured <captured_at>)`. `--snapshot <url> --into
  <folder>` fetches a page live and adds it with `"approved": false`: the snapshot's
  owner reads it and sets `approved` and `approved_by` before it is served.
- `DA_HOST_HEALTH=<file.json>`: one run's record of hosts that failed,
  `{host: {"failures": n, "last": kind, "at": iso}}`. A timeout or refusal adds one; a
  reply from the host (the page read, not found, or empty) sets it back to 0. After
  HOST_DOWN_AFTER failures in a row the host is not tried again in that run: the fetch
  fails at once with the last kind and "host marked down earlier in this run".

NETWORK: HTTPS GET only, and only to hosts in watch/feeds.yaml `allowed_hosts`.
Standard library only.
"""

from __future__ import annotations

import argparse
import datetime
import email.utils
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

from scripts import watch_fetch as wf

TOOL = "decision-assurance fetch_page"
# Changes whenever the way text is taken out of a page changes, so a saved text can be
# matched to the code that made it.
EXTRACTOR_VERSION = "fetch_page/2"

RETRIES = 2                       # so at most three attempts
BACKOFF_BASE_SECONDS = 2.0
BACKOFF_CAP_SECONDS = 20.0
RETRY_AFTER_CAP_SECONDS = 60.0
RETRY_STATUSES = (429, 503)
HOST_DOWN_AFTER = 3               # timeouts or refusals in a row before a host is skipped
RAW_SUFFIX = ".raw"

NO_NETWORK = "network disabled for this run (DA_NO_NETWORK)"
NOT_RECORDED = "not recorded in the replay snapshot"
HOST_DOWN = "host marked down earlier in this run"

# Everything a reader can see is kept, navigation included: registry quotes are pinned
# from whole pages, and some (a release label in a menu) live in the navigation.
SKIP = {"script", "style", "noscript", "svg", "head", "template", "iframe"}
BLOCK = {"p", "div", "section", "article", "main", "li", "ul", "ol", "table", "tr", "br", "hr",
         "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "dd", "dt", "dl"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skipping = 0
        self.cells = 0          # cells seen in the current table row
        self.in_cell = 0        # open td/th elements

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skipping += 1
        elif tag in ("td", "th"):
            # A table row is one line, its cells joined by " | ", as the registry pins rows.
            if self.cells and not self.skipping:
                self.parts.append(" | ")
            self.cells += 1
            self.in_cell += 1
        elif tag in BLOCK:
            if tag == "tr":
                self.cells = 0
                self.in_cell = 0
            self.parts.append(self._break(tag))

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK and not self.skipping:
            self.parts.append(self._break(tag))

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skipping = max(0, self.skipping - 1)
        elif tag in ("td", "th"):
            self.in_cell = max(0, self.in_cell - 1)
        elif tag in BLOCK:
            self.parts.append(self._break(tag))

    def _break(self, tag: str) -> str:
        """A block inside a table cell (a <p> in a <td>) is a space, so the row stays one
        line; anywhere else it is a line break."""
        return " " if self.in_cell and tag not in ("table", "tr") else "\n"

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(data)


def html_text(html: str) -> str:
    """The page's visible text, one block per line, spaces collapsed."""
    parser = _Text()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line) + "\n"


_HTML_MARK = re.compile(r"<(?:html|body|p|div)\b", re.I)


def _media_type(content_type: str | None) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def _charset(content_type: str | None) -> str:
    match = re.search(r"charset=[\"']?([\w.:-]+)", content_type or "", re.I)
    if match:
        try:
            "".encode(match.group(1))
            return match.group(1)
        except LookupError:
            pass
    return "utf-8"


def is_html(body: bytes, content_type: str | None = None) -> bool:
    if "html" in _media_type(content_type):
        return True
    return bool(_HTML_MARK.search(body[:5000].decode("utf-8", errors="replace")))


def page_text(body: bytes, content_type: str | None = None) -> str:
    text = body.decode(_charset(content_type), errors="replace")
    return html_text(text) if is_html(body, content_type) else text


# A document, not a page: saved as served, for scripts.extract_text to read.
BINARY = ((b"%PDF", ".pdf"), (b"PK\x03\x04", ".xlsx"), (b"PK\x05\x06", ".xlsx"),
          (b"\xd0\xcf\x11\xe0", ".xls"))
BINARY_TYPES = {
    "application/pdf": ".pdf",
    "application/x-pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel.sheet.macroenabled.12": ".xlsm",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/msword": ".doc",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
}


def binary_suffix(body: bytes, content_type: str | None = None) -> str | None:
    """The file ending to save a binary document under, or None for a page of text.

    The first bytes decide first (a PDF may have a little junk before `%PDF-`); then the
    Content-Type header; then a NUL byte near the start, which no page of text has.
    """
    media = _media_type(content_type)
    head = body[:8]
    for magic, suffix in BINARY:
        if head.startswith(magic):
            if magic.startswith(b"PK") and BINARY_TYPES.get(media, "").startswith((".docx", ".xlsm", ".zip")):
                return BINARY_TYPES[media]          # a zip the server says is not a workbook
            return suffix
    if b"%PDF-" in body[:1024]:
        return ".pdf"
    if media in BINARY_TYPES:
        return BINARY_TYPES[media]
    if b"\x00" in body[:1024] and not media.startswith("text/"):
        return ".bin"
    return None


def failure_class(error: Exception) -> str:
    if isinstance(error, wf.HostNotAllowed):
        return "not-allowed"
    status = getattr(error, "http_status", None)
    if status in (401, 403, 429, 503):
        return "refused"
    if status in (404, 410):
        return "not-found"
    if "timed out" in str(error).lower() or "gave up after" in str(error).lower():
        return "timeout"
    return "error"


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _iso(moment: datetime.datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _failed(url: str, kind: str, detail: str, stamp: str, **extra) -> dict:
    return {"ok": False, "url": url, "failure": kind, "detail": detail, "at": stamp, **extra}


# --- waiting between attempts ------------------------------------------------------------


def retry_after_seconds(value, now: datetime.datetime) -> float | None:
    """A Retry-After header as seconds to wait (at most RETRY_AFTER_CAP_SECONDS), or None
    when there is none or it cannot be read. It is a number of seconds or an HTTP date."""
    if value is None:
        return None
    value = str(value).strip()
    if value.isdigit():
        seconds = float(value)
    else:
        try:
            when = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        seconds = (when - now).total_seconds()
    return max(0.0, min(seconds, RETRY_AFTER_CAP_SECONDS))


def backoff_seconds(attempt: int, rng=random.random) -> float:
    """The wait after the attempt numbered `attempt` (0 for the first): the base doubled
    each time, plus up to half again at random, at most BACKOFF_CAP_SECONDS."""
    return min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * (2 ** attempt) * (1 + 0.5 * rng()))


def _retryable(kind: str, error: Exception) -> bool:
    return kind == "timeout" or (kind == "refused" and getattr(error, "http_status", None) in RETRY_STATUSES)


def get_live(url: str, allowed_hosts: list, open_url=None, sleep=None, now=None, rng=None):
    """GET the page, trying again after a timeout or a 429/503. Returns (reply, error,
    attempts): reply is http_get's dict (with 'content_type') or None, error the last
    WatchError or None."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    wait = sleep if sleep is not None else time.sleep
    rng = rng or random.random
    kwargs = {"retries": 0, "with_headers": True}
    if open_url:
        kwargs["open_url"] = open_url
    if sleep is not None:
        kwargs["sleep"] = sleep
    for attempt in range(RETRIES + 1):
        try:
            return wf.http_get(url, allowed_hosts, **kwargs), None, attempt + 1
        except wf.WatchError as error:
            if attempt == RETRIES or not _retryable(failure_class(error), error):
                return None, error, attempt + 1
            pause = retry_after_seconds(getattr(error, "retry_after", None), now)
            wait(pause if pause is not None else backoff_seconds(attempt, rng))
    raise AssertionError("unreachable")


# --- the run's record of hosts that keep failing -----------------------------------------


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def read_health(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_health(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def host_down(path: Path, host: str) -> dict | None:
    """The host's record when it has failed HOST_DOWN_AFTER times in a row, else None."""
    record = read_health(path).get(host)
    if not isinstance(record, dict) or record.get("last") not in ("timeout", "refused"):
        return None
    try:
        failures = int(record.get("failures", 0))
    except (TypeError, ValueError):
        return None
    return record if failures >= HOST_DOWN_AFTER else None


def note_health(path: Path, host: str, kind: str | None, stamp: str) -> None:
    """Count a timeout or refusal; a reply from the host (kind None, not-found or empty)
    sets the count back to 0; other failures leave it as it is."""
    data = read_health(path)
    if kind in ("timeout", "refused"):
        record = data.get(host) if isinstance(data.get(host), dict) else {}
        try:
            failures = int(record.get("failures", 0)) + 1
        except (TypeError, ValueError):
            failures = 1
        data[host] = {"failures": failures, "last": kind, "at": stamp}
    elif kind in (None, "not-found", "empty"):
        data[host] = {"failures": 0, "last": kind or "ok", "at": stamp}
    else:
        return
    _write_health(path, data)


# --- the replay snapshot -----------------------------------------------------------------


def replay_index(folder: Path) -> list:
    try:
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    pages = index.get("pages") if isinstance(index, dict) else None
    return [page for page in pages if isinstance(page, dict)] if isinstance(pages, list) else []


def replay_get(url: str, folder: Path) -> tuple[dict | None, str | None]:
    """(reply, None) for an approved entry of the snapshot, else (None, why not)."""
    entries = [page for page in replay_index(folder)
               if page.get("url") == url and page.get("approved") is True]
    if not entries:
        return None, NOT_RECORDED
    entry = entries[-1]
    base = folder.resolve()
    target = (folder / str(entry.get("file", ""))).resolve()
    if base not in target.parents or not target.is_file():
        return None, f"{NOT_RECORDED} (its file {entry.get('file')!r} is missing or outside the folder)"
    return {"status": 200, "body": target.read_bytes(), "content_type": entry.get("content_type"),
            "captured_at": entry.get("captured_at")}, None


# --- fetching and saving -----------------------------------------------------------------


def fetch(url: str, out: Path, allowed_hosts: list, open_url=None, sleep=None, now=None,
          append: bool = False, env=None, rng=None) -> dict:
    """Fetch `url` (from the replay snapshot, or live with retries) and save it beside
    `out`. Returns the JSON line main() prints. `sleep`, `now`, `rng` and `env` are for
    tests: the wait between attempts, the time, the jitter, and the environment."""
    env = os.environ if env is None else env
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    stamp = _iso(moment)
    replay_dir = env.get("DA_REPLAY_DIR")
    if replay_dir:
        try:
            wf.check_host(url, allowed_hosts)
        except wf.HostNotAllowed as error:
            return _failed(url, "not-allowed", str(error), stamp)
        reply, why_not = replay_get(url, Path(replay_dir))
        if reply is None:
            return _failed(url, "not-allowed", why_not, stamp)
        return save(url, out, reply, stamp, append=append, replay=True)
    if env.get("DA_NO_NETWORK") == "1":
        return _failed(url, "not-allowed", NO_NETWORK, stamp)
    health = Path(env["DA_HOST_HEALTH"]) if env.get("DA_HOST_HEALTH") else None
    host = _host(url)
    if health is not None:
        down = host_down(health, host)
        if down is not None:
            return _failed(url, down["last"], HOST_DOWN, stamp, attempts=0)
    reply, error, attempts = get_live(url, allowed_hosts, open_url=open_url, sleep=sleep, now=moment, rng=rng)
    if error is not None:
        kind = failure_class(error)
        if health is not None:
            note_health(health, host, kind, stamp)
        return _failed(url, kind, str(error), stamp, attempts=attempts)
    result = save(url, out, reply, stamp, append=append)
    if health is not None:
        note_health(health, host, None if result["ok"] else result["failure"], stamp)
    return {**result, "attempts": attempts}


def save(url: str, out: Path, reply: dict, stamp: str, append: bool = False, replay: bool = False) -> dict:
    """Write the reply: a binary document as its bytes; a page as its text, its raw
    bytes and its entry in the `.fetch.json` record."""
    body = reply["body"]
    content_type = reply.get("content_type")
    extra = {"replay": True, "captured_at": reply.get("captured_at")} if replay else {}
    suffix = binary_suffix(body, content_type)
    if suffix:
        # A PDF or a workbook. Decoding it as text gives noise: save the bytes and let
        # scripts.extract_text take the text out (it records both hashes).
        saved = out.with_name(out.stem + suffix)
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_bytes(body)
        return {"ok": True, "binary": True, "url": url, "status": reply.get("status"),
                "content_type": content_type, "extractor_version": EXTRACTOR_VERSION,
                "saved": str(saved), "body_sha256": _sha(body),
                "retrieved_at": stamp, "at": stamp, **extra,
                "next": f"uv run python -m scripts.extract_text {saved} --out "
                        f"{out.parent}/doc-<short name>.txt --url {url}"}
    html = is_html(body, content_type)
    text = page_text(body, content_type)
    if not text.strip():
        return _failed(url, "empty", "no text in the page as served "
                       "(a page built by JavaScript has none)", stamp)
    out.parent.mkdir(parents=True, exist_ok=True)
    sidecar = out.with_name(out.stem + ".fetch.json")
    raw_dir = out.with_name(out.stem + RAW_SUFFIX)
    header = f"--- {url} ---"
    if replay:
        header += f" (replayed snapshot captured {reply.get('captured_at')})"
    chunk = f"{header}\n{text}".encode("utf-8")
    pages = []
    if append and out.is_file():
        old = out.read_bytes()
        out.write_bytes(old + (b"" if old.endswith(b"\n") else b"\n") + chunk)
        if sidecar.is_file():
            pages = json.loads(sidecar.read_text(encoding="utf-8")).get("pages", [])
    else:
        out.write_bytes(chunk)
        if raw_dir.is_dir():
            for old_raw in raw_dir.glob("*" + RAW_SUFFIX):
                old_raw.unlink()
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw = raw_dir / f"{len(pages) + 1}{'.html' if html else '.txt'}{RAW_SUFFIX}"
    raw.write_bytes(body)
    record = {"tool": TOOL, "extractor_version": EXTRACTOR_VERSION, "url": url,
              "status": reply.get("status"), "content_type": content_type,
              "body_sha256": _sha(body), "text_sha256": _sha(text.encode("utf-8")),
              "raw_file": f"{raw_dir.name}/{raw.name}", "text_file": out.name,
              "retrieved_at": stamp, **extra}
    sidecar.write_text(json.dumps({"pages": pages + [record]}, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, **record, "at": stamp}


def snapshot(url: str, into: Path, allowed_hosts: list, open_url=None, sleep=None, now=None,
             env=None, rng=None) -> dict:
    """Fetch the page live and add it to the replay snapshot in `into`, NOT approved.
    The snapshot's owner reads the saved bytes and sets `approved` and `approved_by`."""
    env = os.environ if env is None else env
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    stamp = _iso(moment)
    if env.get("DA_NO_NETWORK") == "1":
        return _failed(url, "not-allowed", NO_NETWORK, stamp)
    reply, error, attempts = get_live(url, allowed_hosts, open_url=open_url, sleep=sleep, now=moment, rng=rng)
    if error is not None:
        return _failed(url, failure_class(error), str(error), stamp, attempts=attempts)
    body = reply["body"]
    content_type = reply.get("content_type")
    suffix = binary_suffix(body, content_type) or (".html" if is_html(body, content_type) else ".txt")
    digest = hashlib.sha256(body).hexdigest()
    relative = f"pages/{digest[:16]}{suffix}"
    (into / "pages").mkdir(parents=True, exist_ok=True)
    (into / relative).write_bytes(body)
    entry = {"url": url, "file": relative, "content_type": content_type, "captured_at": stamp,
             "body_sha256": "sha256:" + digest, "approved_by": "", "approved": False}
    pages = [page for page in replay_index(into) if page.get("url") != url] + [entry]
    (into / "index.json").write_text(json.dumps({"pages": pages}, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "snapshot": str(into), **entry, "attempts": attempts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("url", nargs="?")
    parser.add_argument("--out", type=Path,
                        help="<fetched folder>/<registry-id>.txt (a second reply: <fetched>/second/<id>.txt)")
    parser.add_argument("--append", action="store_true",
                        help="add this page to a file already saved for the same entry")
    parser.add_argument("--snapshot", metavar="URL",
                        help="fetch URL live and add it, unapproved, to the replay snapshot in --into")
    parser.add_argument("--into", type=Path, help="the replay snapshot folder for --snapshot")
    parser.add_argument("--config", default=str(wf.CONFIG), help="watch/feeds.yaml, for allowed_hosts")
    args = parser.parse_args(argv)
    if args.snapshot:
        if not args.into or args.url or args.out:
            parser.error("--snapshot <url> takes --into <folder> and nothing else")
        result = snapshot(args.snapshot, args.into, wf.load_config(Path(args.config))["allowed_hosts"])
    else:
        if not args.url or not args.out:
            parser.error("give a url and --out <file>.txt")
        if args.out.suffix != ".txt":
            parser.error("--out names a .txt file")
        result = fetch(args.url, args.out, wf.load_config(Path(args.config))["allowed_hosts"],
                       append=args.append)
    print(json.dumps(result))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
