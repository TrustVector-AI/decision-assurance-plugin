"""watch_fetch hardening: proxies, host check, redirects, feed encodings, state and inbox
order, time budget, broken replies, and the optional GitHub step. No network.

Every test passes a fake `open_url`, or replaces the socket layer with a recorder that
refuses to connect, so nothing here can reach a real host.
"""

import datetime
import email.message
import http.client
import io
import json
import socket
import time
import urllib.error
import urllib.request
import urllib.response

import pytest

from scripts import watch_fetch as wf
from test_watch_fetch import ATOM, HOSTS, NOW, RSS, Done, Reply, Web, config, fresh_state, no_sleep, web

NOTICES = "https://www.fedramp.gov/notices/rss.xml"
RELEASES = "https://github.com/EXAMPLE/rules/releases.atom"


@pytest.fixture
def no_sockets(monkeypatch):
    """Record every connection attempt and refuse it."""
    attempts = []

    def refuse(address, *args, **kwargs):
        attempts.append(address)
        raise OSError("test: no connections")

    def no_dns(host, port, *args, **kwargs):
        attempts.append((host, port))
        raise OSError("test: no DNS")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    return attempts


# --- finding 7: proxies -----------------------------------------------------------------


def test_no_proxy_is_ever_used(monkeypatch, no_sockets):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://proxy.invalid:3128")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(wf.WatchError):
        wf.http_get(NOTICES, HOSTS, sleep=no_sleep)
    # three attempts, every one of them straight to the allowed host, none to the proxy
    assert no_sockets == [("www.fedramp.gov", 443)] * 3


def test_the_opener_is_built_with_an_empty_proxy_table(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    opener = wf._build_opener(HOSTS)
    # an empty proxy table registers nothing, and it displaces urllib's own ProxyHandler
    assert [h for h in opener.handlers if isinstance(h, urllib.request.ProxyHandler)] == []
    assert [type(h).__name__ for h in opener.handle_open["https"]] == ["HTTPSHandler"]


# --- finding 8: the host check ----------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com:8443/x",                       # another port
        "https://github.com:22/x",
        "https://github.com:/x",
        "https://github.com:1%40evil.example:443/x",       # urllib would decode %40 to @
        "https://github.com:443%40evil.example/x",
        "https://github.com%2f@evil.example/x",
        "https://github.com%2eevil.example/x",
        "https://@github.com/x",                           # user names, even empty ones
        "https://:@github.com/x",
        "https://user:pw@github.com/x",
        "https://github.com\\@evil.example/x",             # backslash
        "https://github.com\\.evil.example/x",
        "https://git\thub.com/x",                          # whitespace and control characters
        "https://github.com\n/x",
        " https://github.com/x",
        "https://github.com/x y",
        "https://github.com/x\r\nX-Injected: 1",
        "https://github.com/x\x00",
        "https://github.com/x\x7f",
        "https://github.com./x",                           # not exactly the listed name
        None,
    ],
)
def test_check_host_refuses_what_a_client_could_read_differently(url):
    net = Web({})
    with pytest.raises(wf.HostNotAllowed):
        wf.check_host(url, HOSTS)
    with pytest.raises(wf.HostNotAllowed):
        wf.http_get(url, HOSTS, open_url=net, sleep=no_sleep)
    assert net.requests == []


@pytest.mark.parametrize(
    "url",
    ["https://github.com/x", "https://github.com:443/x", "https://GitHub.com:443/x?q=%40#frag@x"],
)
def test_check_host_accepts_the_exact_host_with_or_without_port_443(url):
    assert wf.check_host(url, HOSTS) == "github.com"


# --- findings 8 and 27: redirects -------------------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        "https://evil.example/x",
        "http://github.com/x",
        "https://github.com:8443/x",
        "https://github.com:1%40evil.example:443/x",
        "https://user@github.com/x",
        "https://github.com\\@evil.example/x",
        "https://github.com/x\r\nHost: evil.example",
    ],
)
def test_a_redirect_gets_the_same_check_as_a_first_request(target):
    handler = wf._AllowlistRedirects(HOSTS)
    request = urllib.request.Request(NOTICES, method="GET")
    with pytest.raises(wf.HostNotAllowed):
        handler.redirect_request(request, None, 302, "Found", {}, target)


class FakeHTTPS(urllib.request.HTTPSHandler):
    """Stands in for the HTTPS layer of the real opener: url -> (status, headers, body)."""

    def __init__(self, pages):
        super().__init__()
        self.pages, self.seen = pages, []

    def https_open(self, request):
        self.seen.append((request.get_method(), request.full_url, request.data))
        status, headers, body = self.pages[request.full_url]
        message = email.message.Message()
        for name, value in headers.items():
            message[name] = value
        reply = urllib.response.addinfourl(io.BytesIO(body), message, request.full_url, status)
        reply.msg = "test"
        return reply


def opener_with(pages):
    fake = FakeHTTPS(pages)
    opener = wf._build_opener(HOSTS, fake)
    return fake, (lambda request, timeout: opener.open(request, timeout=timeout))


def test_a_308_is_followed_through_the_allowlist(no_sockets):
    assert "http_error_308" in vars(wf._AllowlistRedirects)     # Python 3.9 has none of its own
    moved = "https://www.fedramp.gov/notices/feed.xml"
    fake, open_url = opener_with({NOTICES: (308, {"Location": moved}, b""), moved: (200, {"ETag": '"m"'}, b"moved here")})
    reply = wf.http_get(NOTICES, HOSTS, open_url=open_url, sleep=no_sleep)
    assert reply["body"] == b"moved here" and reply["etag"] == '"m"'
    assert fake.seen == [("GET", NOTICES, None), ("GET", moved, None)]
    assert no_sockets == []


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_to_a_host_off_the_list_is_refused_whatever_its_status(status, no_sockets):
    fake, open_url = opener_with({NOTICES: (status, {"Location": "https://evil.example/x"}, b"")})
    with pytest.raises(wf.HostNotAllowed):
        wf.http_get(NOTICES, HOSTS, open_url=open_url, sleep=no_sleep)
    assert fake.seen == [("GET", NOTICES, None)]                 # one request, no retry
    assert no_sockets == []


# --- finding 9: feed encodings and declarations -----------------------------------------

ENTITY_FEED = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE feed [<!ENTITY a "b">]>'
               '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>&a;</id></entry></feed>')


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be", "utf-32"])
def test_feeds_that_are_not_utf8_are_refused(encoding):
    with pytest.raises(wf.WatchError, match="not UTF-8"):
        wf.parse_feed(ENTITY_FEED.encode(encoding))


def test_the_parser_itself_refuses_declarations_whatever_the_encoding():
    with pytest.raises(wf.WatchError, match="DOCTYPE"):
        wf._refuse_declarations(ENTITY_FEED.encode("utf-16"))
    with pytest.raises(wf.WatchError, match="DOCTYPE"):
        wf._refuse_declarations(b'<!DOCTYPE rss SYSTEM "x.dtd"><rss version="2.0"><channel/></rss>')
    wf._refuse_declarations(RSS)                                # a plain feed passes


def test_a_doctype_after_the_first_4096_bytes_is_refused():
    late = (b'<?xml version="1.0"?><!--' + b"x" * 5000 + b"-->"
            b'<!DOCTYPE rss SYSTEM "x.dtd"><rss version="2.0"><channel/></rss>')
    with pytest.raises(wf.WatchError, match="DOCTYPE"):
        wf.parse_feed(late)


def test_a_utf8_feed_with_a_byte_order_mark_is_still_read():
    assert wf.parse_feed(b"\xef\xbb\xbf" + RSS) == wf.parse_feed(RSS)
    assert len(wf.parse_feed(RSS)) == 2


# --- finding 16: validators only after a successful parse -------------------------------


def test_validators_are_not_stored_when_the_feed_cannot_be_parsed():
    feed = {"id": "notices", "url": NOTICES, "tier": "T3"}
    state = fresh_state()
    broken = Web({NOTICES: Reply(b"<rss><channel><item>", headers={"ETag": '"n2"', "Last-Modified": "Sat"})})
    with pytest.raises(wf.WatchError, match="not well-formed"):
        wf.poll_feed(feed, state, HOSTS, open_url=broken, sleep=no_sleep)
    record = state["feeds"]["notices"]
    assert record.get("etag") is None and record.get("last_modified") is None and record["seen"] == []

    good = Web({NOTICES: Reply(RSS, headers={"ETag": '"n2"', "Last-Modified": "Sat"})})
    items = wf.poll_feed(feed, state, HOSTS, open_url=good, sleep=no_sleep)
    sent = {k.lower() for k, _ in good.requests[0].header_items()}
    assert "if-none-match" not in sent and "if-modified-since" not in sent
    assert len(items) == 2 and state["feeds"]["notices"]["etag"] == '"n2"'


# --- finding 17: the inbox before the state, and a corrupt inbox file --------------------

ITEM = {"feed": "notices", "tier": "T3", "title": "t", "link": "l", "published": "p", "guid": "g1", "summary": "s"}


@pytest.mark.parametrize("damage", [b"{not json", b'{"a": 1}', b'["text", 3]', b"\xff\xfe\x00"])
def test_a_corrupt_inbox_file_is_kept_and_reported(tmp_path, damage):
    day = datetime.date(2026, 12, 5)
    (tmp_path / "2026-12-05.json").write_bytes(damage)
    problems = []
    path = wf.write_inbox([ITEM], day, tmp_path, problems)
    assert json.loads(path.read_text()) == [ITEM]
    assert (tmp_path / "2026-12-05.json.unreadable-1").read_bytes() == damage
    assert len(problems) == 1 and "2026-12-05.json.unreadable-1" in problems[0]
    # a second damaged file on the same day does not overwrite the first one kept
    path.write_bytes(b"again")
    wf.write_inbox([ITEM], day, tmp_path, problems)
    assert (tmp_path / "2026-12-05.json.unreadable-1").read_bytes() == damage
    assert (tmp_path / "2026-12-05.json.unreadable-2").read_bytes() == b"again"


def cli_args(tmp_path, inbox):
    cfg = tmp_path / "feeds.yaml"
    cfg.write_text(
        "allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n"
        "  - id: notices\n    url: https://www.fedramp.gov/notices/rss.xml\n    tier: T3\n"
    )
    return ["--config", str(cfg), "--state", str(tmp_path / "state.json"), "--inbox", str(inbox), "--no-gh"]


def test_items_are_not_marked_seen_when_the_inbox_cannot_be_written(tmp_path, monkeypatch, capsys):
    blocked = tmp_path / "inbox"
    blocked.write_text("a file where the inbox folder should be")
    monkeypatch.setattr(wf, "_default_open", lambda hosts: web())
    assert wf.main(cli_args(tmp_path, blocked)) == wf.EXIT_ERROR
    assert "nothing was marked as seen" in capsys.readouterr().err
    assert not (tmp_path / "state.json").exists()
    # the next run, with a usable inbox, still reports both items
    assert wf.main(cli_args(tmp_path, tmp_path / "inbox2")) == wf.EXIT_NEWS
    assert "2 new item(s)" in capsys.readouterr().out


def test_cli_reports_a_corrupt_inbox_file_and_still_writes_the_items(tmp_path, monkeypatch, capsys):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    today = inbox / f"{datetime.date.today().isoformat()}.json"
    today.write_text("{not json")
    monkeypatch.setattr(wf, "_default_open", lambda hosts: web())
    assert wf.main(cli_args(tmp_path, inbox)) == wf.EXIT_ERROR
    captured = capsys.readouterr()
    assert "2 new item(s)" in captured.out and "could not be read" in captured.err
    assert len(json.loads(today.read_text())) == 2
    assert (inbox / (today.name + ".unreadable-1")).read_text() == "{not json"


# --- finding 19: bounded text work and a total time budget --------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("<p>a</p><script>var x = '<b>';</script> b", "a b"),
        ("1 <> 2", "1 <> 2"),
        ("<style>p{}</style\n>c <scripts>d</scripts>", "c d"),
        ("<script>never closed <b>x</b>", "never closed x"),
        ("a</script foo>b", "a b"),
        ("<SCRIPT>x</script >y &amp; z", "y & z"),
        ("<script>a</style>b</script>c", "c"),
        ("x < y and y > z", "x z"),
    ],
)
def test_strip_html_results(text, expected):
    assert wf.strip_html(text) == expected


def test_strip_html_does_not_slow_down_on_unclosed_tags():
    started = time.monotonic()
    assert wf.strip_html("<script " * 20000) == ("<script " * 20000).strip()
    assert wf.strip_html("<" * 400000) == "<" * 400000
    assert time.monotonic() - started < 2.0          # the old pattern needed about 8 seconds


def test_titles_and_summaries_look_at_a_bounded_amount_of_text(monkeypatch):
    lengths = []
    real = wf.strip_html

    def spy(text):
        lengths.append(len(text or ""))
        return real(text)

    monkeypatch.setattr(wf, "strip_html", spy)
    assert wf.summarise("x" * 1_000_000) == "x" * 500
    assert lengths == [wf.SUMMARY_SOURCE_CHARS] and wf.SUMMARY_SOURCE_CHARS == 20000
    feed = (b'<rss version="2.0"><channel><item><title>' + b"t" * 30000 + b"</title><guid>g</guid>"
            b"<description>" + b"d" * 30000 + b"</description></item></channel></rss>")
    lengths.clear()
    item = wf.parse_feed(feed)[0]
    assert lengths == [20000, 20000] and item["title"] == "t" * 500 and item["summary"] == "d" * 500


class Drip:
    """A reply that hands out one byte per read, for ever."""

    status, headers = 200, {}

    def __init__(self):
        self.reads = 0

    def read(self, limit=None):
        self.reads += 1
        return b"x"


def test_a_slow_drip_download_is_stopped_by_the_total_time_budget():
    drip = Drip()
    ticks = iter(range(0, 100000, 30))                 # every look at the clock is 30 seconds later
    with pytest.raises(wf.WatchError, match="gave up after 120 seconds"):
        wf.http_get(NOTICES, HOSTS, open_url=lambda request, timeout: drip, sleep=no_sleep,
                    clock=lambda: next(ticks))
    # clock: 0 start (deadline 120), 30 before the attempt, then 60, 90, 120 allow a read each; 150 stops
    assert drip.reads == 3 and wf.TOTAL_SECONDS == 120


class FakeSocket:
    def __init__(self, data):
        self.data = data

    def makefile(self, *args, **kwargs):
        return io.BytesIO(self.data)


@pytest.mark.parametrize(
    "raw",
    [
        b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nETag: "e"\r\n\r\n5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n',
        b'HTTP/1.1 200 OK\r\nContent-Length: 11\r\nETag: "e"\r\n\r\nhello world',
        b'HTTP/1.0 200 OK\r\nETag: "e"\r\n\r\nhello world',
    ],
)
def test_the_body_of_a_real_http_response_object_is_read_whole(raw):
    response = http.client.HTTPResponse(FakeSocket(raw))
    response.begin()
    reply = wf.http_get(NOTICES, HOSTS, open_url=lambda request, timeout: response, sleep=no_sleep)
    assert reply == {"status": 200, "body": b"hello world", "etag": '"e"', "last_modified": None}


# --- finding 20: broken replies fail one source only --------------------------------------


@pytest.mark.parametrize(
    "error, attempts",
    [
        (http.client.IncompleteRead(b"ab"), 3),
        (http.client.BadStatusLine("garbage"), 3),
        (http.client.LineTooLong("header line"), 3),
        (http.client.InvalidURL("nonnumeric port"), 1),
        (ValueError("bad value"), 1),
    ],
)
def test_a_broken_reply_becomes_a_watch_error(error, attempts):
    net = Web({NOTICES: [error] * 3})
    with pytest.raises(wf.WatchError):
        wf.http_get(NOTICES, HOSTS, open_url=net, sleep=no_sleep)
    assert len(net.requests) == attempts


class BreaksWhileReading(Reply):
    def read(self, limit=None):
        raise http.client.IncompleteRead(b"half")


def test_one_feed_with_a_broken_reply_does_not_stop_the_others():
    net = web()
    net.pages[NOTICES] = BreaksWhileReading()
    result = wf.run_watch(config(), fresh_state(), NOW, use_gh=False, open_url=net, sleep=no_sleep)
    assert [e["source"] for e in result["errors"]] == ["notices"]
    assert "IncompleteRead" in result["errors"][0]["error"]
    assert sorted({i["feed"] for i in result["items"]}) == ["releases"]
    assert len([i for i in result["items"] if i["feed"] == "releases"]) == 2


# --- the optional GitHub step: GET only, and off with --no-gh -----------------------------


def test_the_gh_command_is_one_fixed_get():
    assert wf.gh_issues_command("FedRAMP/rules") == [
        "gh", "api", "--hostname", "github.com", "--method", "GET",
        "repos/FedRAMP/rules/issues?state=all&sort=updated&direction=desc&per_page=30"]
    assert wf.gh_issues_command("FedRAMP/rules", "2026-12-05T11:47:00Z") == [
        "gh", "api", "--hostname", "github.com", "--method", "GET",
        "repos/FedRAMP/rules/issues?state=all&sort=updated&direction=desc&per_page=30&since=2026-12-05T11:47:00Z"]


@pytest.mark.parametrize(
    "repo, since",
    [
        ("FedRAMP/rules -X POST", None),
        ("-f/x", None),
        ("a/b/../../graphql", None),
        ("a/..", None),
        ("a/b?x=1", None),
        ("a/b#x", None),
        ("a/b\n", None),
        ("graphql", None),
        (None, None),
        ("a/b", "2026-12-05T11:47:00Z&method=POST"),
        ("a/b", "2026-12-05T11:47:00Z\n"),
        ("a/b", "yesterday"),
    ],
)
def test_gh_refuses_names_and_timestamps_that_could_change_the_request(repo, since):
    with pytest.raises(wf.WatchError):
        wf.gh_issues_command(repo, since)
    calls = []
    state = fresh_state()
    if since:
        state["gh"][repo] = {"seen": [], "since": since}
    assert wf.poll_gh([{"repo": repo, "kinds": ["issues"]}], state, "2026-12-05T11:47:00Z",
                      run=lambda command, **kw: calls.append(command)) == []
    assert calls == []


def test_every_gh_command_is_a_status_check_or_a_get_without_fields():
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return Done(stdout=b"[]")

    cfg = config(optional_gh=[{"repo": "EXAMPLE/rules", "kinds": ["issues", "discussions"]},
                              {"repo": "EXAMPLE/community", "kinds": ["discussions"]}])
    wf.run_watch(cfg, fresh_state(), NOW, open_url=web(), sleep=no_sleep, run=run)
    assert calls[0] == ["gh", "auth", "status", "--hostname", "github.com"] and len(calls) == 2
    for command in calls[1:]:
        assert command[:6] == ["gh", "api", "--hostname", "github.com", "--method", "GET"] and len(command) == 7
        assert not command[6].startswith("-") and "graphql" not in command[6]


def test_no_gh_flag_runs_no_gh_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))          # even a mistake here could not find `gh`
    cfg = tmp_path / "feeds.yaml"
    cfg.write_text(
        "allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n"
        "  - id: notices\n    url: https://www.fedramp.gov/notices/rss.xml\n    tier: T3\n"
        "optional_gh:\n  - repo: EXAMPLE/rules\n    kinds: [issues]\n"
    )
    args = ["--config", str(cfg), "--state", str(tmp_path / "state.json"), "--inbox", str(tmp_path / "inbox")]
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return Done(returncode=1)

    monkeypatch.setattr(wf.subprocess, "run", run)
    monkeypatch.setattr(wf, "_default_open", lambda hosts: web())
    assert wf.main(args + ["--no-gh"]) == wf.EXIT_NEWS
    assert calls == []
    assert wf.main(args) == wf.EXIT_NO_NEWS             # the default is unchanged: gh is asked
    assert calls == [["gh", "auth", "status", "--hostname", "github.com"]]


# --- found by mutation testing, 2026-12-06 ---------------------------------------------


@pytest.mark.parametrize("encoding", ["nonsense", "shift_jis"])
def test_a_feed_in_an_encoding_python_cannot_read_is_one_error_not_a_crash(encoding):
    # An unknown encoding raised LookupError, which nothing caught: the run ended in a
    # traceback, the other feeds were never polled and no state was saved.
    feed = "https://www.fedramp.gov/a.xml"
    other = "https://www.fedramp.gov/b.xml"
    unreadable = f'<?xml version="1.0" encoding="{encoding}"?><rss version="2.0"><channel/></rss>'.encode()
    with pytest.raises(wf.WatchError, match="encoding"):
        wf.parse_feed(unreadable)
    settings = {"allowed_hosts": HOSTS, "feeds": [{"id": "bad", "url": feed, "tier": "T3"},
                                                  {"id": "good", "url": other, "tier": "T3"}]}
    net = Web({feed: Reply(unreadable), other: Reply(RSS)})
    result = wf.run_watch(settings, {"feeds": {}, "pages": {}, "gh": {}}, NOW, use_gh=False,
                          open_url=net, sleep=no_sleep)
    assert [error["source"] for error in result["errors"]] == ["bad"]
    assert result["items"] and all(item["feed"] == "good" for item in result["items"])
    rows = wf.check_urls(settings, open_url=Web({feed: Reply(unreadable), other: Reply(RSS)}), sleep=no_sleep)
    assert [(row["id"], row["ok"]) for row in rows] == [("bad", False), ("good", True)]


@pytest.mark.parametrize("url", ["https://[oops/x", "https://www.fedramp.gov]/x", "https://[www.fedramp.gov]/x"])
def test_a_malformed_bracketed_host_is_refused_as_a_host_not_a_value_error(url, tmp_path, capsys):
    with pytest.raises(wf.HostNotAllowed):
        wf.check_host(url, HOSTS)
    if url.startswith("https://[oops"):
        cfg = tmp_path / "feeds.yaml"
        cfg.write_text("allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n  - id: bad\n    url: " + url + "\n    tier: T3\n")
        code = wf.main(["--config", str(cfg), "--state", str(tmp_path / "state.json"),
                        "--inbox", str(tmp_path / "inbox"), "--no-gh"])
        assert code == 1 and "error:" in capsys.readouterr().err
