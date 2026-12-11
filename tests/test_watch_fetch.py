"""watch_fetch: allowlist, conditional GET, feed parsing, dedupe, page polling. No network.

Every test passes a fake `open_url`, so nothing here touches the network.
"""

import datetime
import json
import urllib.error
from pathlib import Path

import pytest
import yaml

from scripts import watch_fetch as wf

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "watch"
HOSTS = ["www.fedramp.gov", "github.com", "www.cyber.gov.au"]
NOW = datetime.datetime(2026, 12, 5, 11, 47, tzinfo=datetime.timezone.utc)
RSS = (FIXTURES / "notices.rss.xml").read_bytes()
ATOM = (FIXTURES / "releases.atom.xml").read_bytes()


class Reply:
    """A fake HTTP reply that is read like a stream: each read continues where the
    last one stopped, and returns b"" at the end."""

    def __init__(self, body=b"", status=200, headers=None):
        self.body, self.status, self.headers = body, status, headers or {}
        self.position = 0

    def read(self, limit=None):
        end = len(self.body) if limit is None else self.position + limit
        piece = self.body[self.position:end]
        self.position += len(piece)
        return piece

    def rewound(self):
        self.position = 0
        return self


class Web:
    """A fake network: url -> Reply, or an exception to raise. Records every request."""

    def __init__(self, pages):
        self.pages = pages
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        assert timeout == wf.TIMEOUT_SECONDS
        assert request.get_method() == "GET"
        answer = self.pages[request.full_url]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer.rewound() if isinstance(answer, Reply) else answer


def no_sleep(seconds):
    pass


def config(**extra) -> dict:
    base = {
        "allowed_hosts": HOSTS,
        "feeds": [
            {"id": "notices", "url": "https://www.fedramp.gov/notices/rss.xml", "tier": "T3"},
            {"id": "releases", "url": "https://github.com/EXAMPLE/rules/releases.atom", "tier": "T2"},
        ],
        "pages_to_poll": [
            {"id": "ism-index", "url": "https://www.cyber.gov.au/ism/oscal", "tier": "T2"},
        ],
    }
    base.update(extra)
    return base


def web(page=b"<html><body><h1>Releases</h1><p>v1</p></body></html>") -> Web:
    return Web({
        "https://www.fedramp.gov/notices/rss.xml": Reply(RSS, headers={"ETag": '"n1"'}),
        "https://github.com/EXAMPLE/rules/releases.atom": Reply(
            ATOM, headers={"Last-Modified": "Fri, 04 Dec 2026 12:00:00 GMT"}),
        "https://www.cyber.gov.au/ism/oscal": Reply(page),
    })


def fresh_state() -> dict:
    return {"feeds": {}, "pages": {}, "gh": {}, "last_run": None}


# --- allowlist --------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/feed.xml",                 # host not listed
        "https://evil.fedramp.gov.example.com/x",       # lookalike
        "http://www.fedramp.gov/notices/rss.xml",       # not https
        "https://user:pw@www.fedramp.gov/notices/",     # credentials
        "https://fedramp.gov/notices/",                 # apex not in this test's list
        "file:///etc/passwd",
        "ftp://github.com/x",
    ],
)
def test_host_allowlist_refuses_before_any_request(url):
    net = Web({})
    with pytest.raises(wf.HostNotAllowed):
        wf.http_get(url, HOSTS, open_url=net, sleep=no_sleep)
    assert net.requests == []


def test_allowed_host_is_case_insensitive():
    assert wf.check_host("https://WWW.FedRAMP.gov/notices/", HOSTS) == "www.fedramp.gov"


def test_redirect_to_a_host_off_the_list_is_refused():
    handler = wf._AllowlistRedirects(HOSTS)
    with pytest.raises(wf.HostNotAllowed):
        handler.redirect_request(None, None, 302, "Found", {}, "https://example.com/elsewhere")


def test_request_carries_no_credentials_or_cookies():
    net = web()
    wf.http_get("https://www.fedramp.gov/notices/rss.xml", HOSTS, open_url=net, sleep=no_sleep)
    headers = {k.lower(): v for k, v in net.requests[0].header_items()}
    assert set(headers) == {"user-agent", "accept"}
    assert headers["user-agent"] == wf.USER_AGENT
    assert net.requests[0].data is None


def test_config_with_a_url_off_the_list_is_rejected(tmp_path):
    path = tmp_path / "feeds.yaml"
    path.write_text(
        "allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n"
        "  - id: x\n    url: https://example.com/feed\n    tier: T3\n"
    )
    with pytest.raises(wf.HostNotAllowed):
        wf.load_config(path)


# --- conditional GET and retries ------------------------------------------------------


def test_conditional_get_sends_the_validators_and_handles_304():
    url = "https://www.fedramp.gov/notices/rss.xml"
    not_modified = urllib.error.HTTPError(url, 304, "Not Modified", {}, None)
    net = Web({url: not_modified})
    reply = wf.http_get(url, HOSTS, etag='"n1"', last_modified="Fri, 04 Dec 2026 12:00:00 GMT",
                        open_url=net, sleep=no_sleep)
    assert reply["status"] == 304 and reply["body"] == b""
    headers = {k.lower(): v for k, v in net.requests[0].header_items()}
    assert headers["if-none-match"] == '"n1"'
    assert headers["if-modified-since"] == "Fri, 04 Dec 2026 12:00:00 GMT"


def test_two_retries_then_success():
    url = "https://www.fedramp.gov/notices/rss.xml"
    net = Web({url: [TimeoutError("timed out"), urllib.error.URLError("reset"), Reply(RSS)]})
    assert wf.http_get(url, HOSTS, open_url=net, sleep=no_sleep)["body"] == RSS
    assert len(net.requests) == 3


def test_gives_up_after_two_retries():
    url = "https://www.fedramp.gov/notices/rss.xml"
    net = Web({url: [TimeoutError("timed out")] * 5})
    with pytest.raises(wf.WatchError, match="timed out"):
        wf.http_get(url, HOSTS, open_url=net, sleep=no_sleep)
    assert len(net.requests) == 3


def test_a_404_is_not_retried():
    url = "https://www.fedramp.gov/notices/rss.xml"
    net = Web({url: [urllib.error.HTTPError(url, 404, "Not Found", {}, None)] * 3})
    with pytest.raises(wf.WatchError, match="HTTP 404"):
        wf.http_get(url, HOSTS, open_url=net, sleep=no_sleep)
    assert len(net.requests) == 1


def test_oversized_response_is_refused(monkeypatch):
    monkeypatch.setattr(wf, "MAX_BYTES", 10)
    url = "https://www.fedramp.gov/notices/rss.xml"
    with pytest.raises(wf.WatchError, match="larger than"):
        wf.http_get(url, HOSTS, open_url=Web({url: Reply(b"x" * 50)}), sleep=no_sleep)


# --- parsing ----------------------------------------------------------------------


def test_parse_rss():
    items = wf.parse_feed(RSS)
    assert [i["guid"] for i in items] == ["NTC-9002", "https://www.fedramp.gov/notices/9001"]
    first = items[0]
    assert first["title"] == "NTC-9002: EXAMPLE Rev5 closeout window opens"
    assert first["link"] == "https://www.fedramp.gov/notices/9002"
    assert first["published"] == "Fri, 04 Dec 2026 15:00:00 GMT"
    assert first["summary"] == (
        "EXAMPLE: providers on the Rev5 route must apply before the window closes."
    )
    assert items[1]["summary"] == "EXAMPLE informational text & nothing more."


def test_parse_atom():
    items = wf.parse_feed(ATOM)
    assert [i["title"] for i in items] == ["EXAMPLE-2026-12-04", "EXAMPLE-2026-11-01"]
    assert items[0]["link"] == "https://github.com/EXAMPLE/rules/releases/tag/EXAMPLE-2026-12-04"
    assert items[0]["guid"] == "tag:github.com,2008:Repository/1/EXAMPLE-2026-12-04"
    assert items[0]["published"] == "2026-12-04T12:00:00Z"
    assert items[0]["summary"] == "EXAMPLE release notes."
    assert items[1]["summary"] == "EXAMPLE earlier release."


def test_summary_is_cut_to_500_characters():
    long = RSS.replace(b"EXAMPLE informational text", b"word " * 400)
    assert len(wf.parse_feed(long)[1]["summary"]) == 500


@pytest.mark.parametrize(
    "data, message",
    [
        (b"<html><body>not a feed</body></html>", "not an RSS 2.0 or Atom feed"),
        (b"<rss><channel><item>", "not well-formed"),
        (b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]><rss/>', "DOCTYPE"),
    ],
)
def test_bad_feeds_are_refused(data, message):
    with pytest.raises(wf.WatchError, match=message):
        wf.parse_feed(data)


def test_page_hash_ignores_markup_and_whitespace():
    a = wf.page_hash(b"<html><body><h1>Releases</h1>\n<p>v1</p></body></html>")
    b = wf.page_hash(b"<html><body><h1 class='x'>Releases</h1><p>v1</p><script>t=1</script></body></html>")
    c = wf.page_hash(b"<html><body><h1>Releases</h1><p>v2</p></body></html>")
    assert a == b and a != c and a.startswith("sha256:")


# --- a whole run ------------------------------------------------------------------


def test_first_run_reports_every_item_and_records_state():
    state = fresh_state()
    result = wf.run_watch(config(), state, NOW, use_gh=False, open_url=web(), sleep=no_sleep)
    assert result["errors"] == []
    assert [(i["feed"], i["tier"]) for i in result["items"]] == [
        ("notices", "T3"), ("notices", "T3"), ("releases", "T2"), ("releases", "T2"),
    ]
    assert set(result["items"][0]) == {"feed", "tier", "title", "link", "published", "guid", "summary"}
    assert state["feeds"]["notices"]["etag"] == '"n1"'
    assert state["feeds"]["releases"]["last_modified"] == "Fri, 04 Dec 2026 12:00:00 GMT"
    assert state["pages"]["ism-index"]["hash"].startswith("sha256:")   # baseline, no item
    assert state["last_run"] == "2026-12-05T11:47:00Z"


def test_seen_ids_are_not_reported_twice():
    state = fresh_state()
    wf.run_watch(config(), state, NOW, use_gh=False, open_url=web(), sleep=no_sleep)
    again = wf.run_watch(config(), state, NOW, use_gh=False, open_url=web(), sleep=no_sleep)
    assert again == {"items": [], "errors": []}


def test_only_the_new_item_is_reported():
    state = fresh_state()
    wf.run_watch(config(), state, NOW, use_gh=False, open_url=web(), sleep=no_sleep)
    newer = RSS.replace(
        b"<item>\n      <title>NTC-9002",
        b"<item><title>NTC-9003: EXAMPLE new</title><link>https://www.fedramp.gov/notices/9003</link>"
        b"<guid>NTC-9003</guid><pubDate>Sat, 05 Dec 2026 09:00:00 GMT</pubDate>"
        b"<description>EXAMPLE</description></item>\n    <item>\n      <title>NTC-9002",
    )
    net = web()
    net.pages["https://www.fedramp.gov/notices/rss.xml"] = Reply(newer)
    result = wf.run_watch(config(), state, NOW, use_gh=False, open_url=net, sleep=no_sleep)
    assert [i["guid"] for i in result["items"]] == ["NTC-9003"]


def test_second_run_sends_the_stored_validators():
    state = fresh_state()
    wf.run_watch(config(), state, NOW, use_gh=False, open_url=web(), sleep=no_sleep)
    net = web()
    wf.run_watch(config(), state, NOW, use_gh=False, open_url=net, sleep=no_sleep)
    sent = {r.full_url: {k.lower(): v for k, v in r.header_items()} for r in net.requests}
    assert sent["https://www.fedramp.gov/notices/rss.xml"]["if-none-match"] == '"n1"'
    assert "if-modified-since" in sent["https://github.com/EXAMPLE/rules/releases.atom"]


def test_changed_page_is_reported_once():
    state = fresh_state()
    wf.run_watch(config(), state, NOW, use_gh=False, open_url=web(), sleep=no_sleep)
    changed = web(b"<html><body><h1>Releases</h1><p>v2 is out</p></body></html>")
    result = wf.run_watch(config(), state, NOW, use_gh=False, open_url=changed, sleep=no_sleep)
    assert len(result["items"]) == 1
    item = result["items"][0]
    assert item["feed"] == "ism-index" and item["title"] == "Page changed: ism-index"
    assert item["link"] == "https://www.cyber.gov.au/ism/oscal"
    assert item["summary"] == "Releases v2 is out"
    again = wf.run_watch(config(), state, NOW, use_gh=False, open_url=changed, sleep=no_sleep)
    assert again["items"] == []


def test_one_failing_source_does_not_stop_the_others():
    net = web()
    net.pages["https://www.cyber.gov.au/ism/oscal"] = [TimeoutError("timed out")] * 3
    result = wf.run_watch(config(), fresh_state(), NOW, use_gh=False, open_url=net, sleep=no_sleep)
    assert len(result["items"]) == 4
    assert result["errors"] == [
        {"source": "ism-index", "error": "https://www.cyber.gov.au/ism/oscal: timed out"}
    ]


# --- inbox and state files ----------------------------------------------------------


def test_inbox_file_is_appended_without_duplicates(tmp_path):
    items = wf.run_watch(config(), fresh_state(), NOW, use_gh=False, open_url=web(), sleep=no_sleep)["items"]
    day = datetime.date(2026, 12, 5)
    path = wf.write_inbox(items[:2], day, tmp_path)
    assert path.name == "2026-12-05.json"
    wf.write_inbox(items, day, tmp_path)
    stored = json.loads(path.read_text())
    assert len(stored) == 4
    assert stored[0]["feed"] == "notices" and stored[0]["guid"] == "NTC-9002"


def test_state_round_trip(tmp_path):
    state = fresh_state()
    wf.run_watch(config(), state, NOW, use_gh=False, open_url=web(), sleep=no_sleep)
    path = tmp_path / "watch" / "state.json"
    wf.save_state(state, path)
    assert wf.load_state(path) == state
    assert wf.load_state(tmp_path / "missing.json") == fresh_state()


# --- optional GitHub step -----------------------------------------------------------


class Done:
    def __init__(self, returncode=0, stdout=b""):
        self.returncode, self.stdout = returncode, stdout


def test_gh_step_is_skipped_silently_when_not_authenticated():
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return Done(returncode=1)

    cfg = config(optional_gh=[{"repo": "EXAMPLE/rules", "kinds": ["issues"]}])
    result = wf.run_watch(cfg, fresh_state(), NOW, open_url=web(), sleep=no_sleep, run=run)
    assert calls == [["gh", "auth", "status", "--hostname", "github.com"]]
    assert all(not i["feed"].startswith("gh-") for i in result["items"])
    assert result["errors"] == []


def test_gh_step_reads_issues_with_get_only_and_dedupes():
    issues = [
        {"html_url": "https://github.com/EXAMPLE/rules/issues/7", "title": "EXAMPLE issue",
         "updated_at": "2026-12-04T10:00:00Z", "body": "<b>EXAMPLE</b> body"},
        {"html_url": "https://github.com/EXAMPLE/rules/pull/8", "title": "a pull request",
         "updated_at": "2026-12-04T11:00:00Z", "pull_request": {}},
    ]
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if command[:3] == ["gh", "auth", "status"]:
            return Done()
        return Done(stdout=json.dumps(issues).encode())

    state = fresh_state()
    entries = [{"repo": "EXAMPLE/rules", "kinds": ["issues"]},
               {"repo": "EXAMPLE/community", "kinds": ["discussions"]}]
    new = wf.poll_gh(entries, state, "2026-12-05T11:47:00Z", run=run)
    assert [(i["feed"], i["title"], i["summary"]) for i in new] == [
        ("gh-issues:EXAMPLE/rules", "EXAMPLE issue", "EXAMPLE body")
    ]
    assert len(calls) == 1                                  # discussions are not polled
    assert calls[0][:6] == ["gh", "api", "--hostname", "github.com", "--method", "GET"]
    assert "since=" not in calls[0][6]
    assert wf.poll_gh(entries, state, "2026-12-06T11:47:00Z", run=run) == []
    assert "since=2026-12-05T11:47:00Z" in calls[1][6]


# --- configuration file -------------------------------------------------------------


def test_built_in_parser_reads_feeds_yaml_exactly_as_pyyaml_does():
    text = (ROOT / "watch" / "feeds.yaml").read_text()
    assert wf.parse_config(text) == yaml.safe_load(text)


def test_feeds_yaml_content():
    cfg = wf.load_config()
    assert cfg["allowed_hosts"] == [
        "www.fedramp.gov", "fedramp.gov", "github.com", "raw.githubusercontent.com",
        "fedramp.github.io", "www.cyber.gov.au", "cyber.gov.au", "csrc.nist.gov",
    ]
    tiers = {feed["id"]: feed["tier"] for feed in cfg["feeds"]}
    assert tiers["asd-ism-oscal-releases"] == "detection-only"
    assert tiers["fedramp-markdown-releases"] == "T2-derived"
    # The cyber.gov.au index page was dropped on 2026-12-05: it does not answer scripts.
    # ... and FedRAMP's agent guidance is watched by hash (P13).
    polled = {page["id"]: (page["url"], page["tier"], page["registry_id"]) for page in cfg["pages_to_poll"]}
    assert polled == {
        "fedramp-agents-guide": ("https://www.fedramp.gov/2026/sources/", "T3", "fedramp-agents-guide"),
        "fedramp-latest-rules": ("https://www.fedramp.gov/2026/sources/rules/", "T2", "fedramp-latest-rules"),
        "fedramp-llms-index": ("https://www.fedramp.gov/2026/llms.txt", "T3", "fedramp-llms"),
        "fedramp-llms-full": ("https://www.fedramp.gov/2026/llms-full.txt", "T3", "fedramp-llms"),
    }
    assert "DROPPED on 2026-12-05" in (ROOT / "watch" / "feeds.yaml").read_text()
    assert cfg["optional_gh"][1] == {"repo": "FedRAMP/2026", "kinds": ["issues", "discussions"]}


@pytest.mark.parametrize(
    "text",
    ["feeds:\n  - id: a\n      nested:\n        deep: 1\n", "  - orphan\n", "feeds\n"],
)
def test_parser_refuses_what_it_cannot_read(text):
    with pytest.raises(wf.WatchError):
        wf.parse_config(text)


def test_script_uses_only_the_standard_library():
    import ast

    # watch_fetch may use the plugin's own standard-library modules (scripts.state).
    local = {"state"}
    for script in ["watch_fetch"] + sorted(local):
        tree = ast.parse((ROOT / "scripts" / f"{script}.py").read_text())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                if node.module == "scripts":
                    assert {alias.name for alias in node.names} <= local, (script, node.names)
                    continue
                names.add((node.module or "").split(".")[0])
        assert names <= set(__import__("sys").stdlib_module_names), (script, names)
    source = (ROOT / "scripts" / "watch_fetch.py").read_text()
    assert 'method="GET"' in source and "POST" not in source.replace("No POSTs", "").replace("is a POST", "").replace("makes no POSTs", "")


# --- CLI --------------------------------------------------------------------------


def test_cli_exit_codes(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "feeds.yaml"
    cfg.write_text(
        "allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n"
        "  - id: notices\n    url: https://www.fedramp.gov/notices/rss.xml\n    tier: T3\n"
    )
    args = ["--config", str(cfg), "--state", str(tmp_path / "state.json"),
            "--inbox", str(tmp_path / "inbox"), "--no-gh"]
    net = web()
    monkeypatch.setattr(wf, "_default_open", lambda hosts: net)
    assert wf.main(args) == wf.EXIT_NEWS
    assert "2 new item(s)" in capsys.readouterr().out
    assert len(list((tmp_path / "inbox").glob("*.json"))) == 1
    assert wf.main(args) == wf.EXIT_NO_NEWS
    assert "no news" in capsys.readouterr().out

    net.pages["https://www.fedramp.gov/notices/rss.xml"] = [TimeoutError("timed out")] * 3
    monkeypatch.setattr(wf.time, "sleep", no_sleep)
    assert wf.main(args) == wf.EXIT_ERROR
    assert "timed out" in capsys.readouterr().err
    assert wf.main(["--config", str(tmp_path / "missing.yaml")]) == wf.EXIT_ERROR


def test_baseline_marks_everything_seen_and_writes_no_inbox(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "feeds.yaml"
    cfg.write_text(
        "allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n"
        "  - id: notices\n    url: https://www.fedramp.gov/notices/rss.xml\n    tier: T3\n"
    )
    args = ["--config", str(cfg), "--state", str(tmp_path / "state.json"),
            "--inbox", str(tmp_path / "inbox"), "--no-gh"]
    monkeypatch.setattr(wf, "_default_open", lambda hosts: web())
    assert wf.main(args + ["--baseline"]) == wf.EXIT_NO_NEWS
    assert not (tmp_path / "inbox").exists()
    assert wf.main(args) == wf.EXIT_NO_NEWS
