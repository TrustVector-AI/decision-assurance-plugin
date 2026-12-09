"""A local page for reviewing a benchmark iteration, case by case.

    python3 -m scripts.bench_review <iteration folder> [--port 3118]
    python3 -m scripts.bench_review <iteration folder> --static review.html

Each case opens on a summary: the verdicts each run reached, what needs a person to
look, and what changed against the earlier skills. The reports come next. Raw files
(script output, saved pages, JSON) are one click away, loaded only when opened. The
test's own input files are not listed as output.

The page is served from this machine only (127.0.0.1) and loads nothing from the
network. Feedback typed into it is saved to feedback.json in the iteration folder.
Run `python -m scripts.bench score <iteration folder>` first: the summary is built
from benchmark.json and the graded runs.
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import secrets
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIGS = ("with_skill", "old_skill")
LABEL = {"with_skill": "Revised", "old_skill": "Earlier"}
REPORT_ORDER = ("final_message.md", "stopped.md", "summary.md", "brief.md", "factcheck.md", "cost-roi.md",
                "decision.md")
NEEDS_PERSON = {"Disputed", "Unverifiable", "Partially supported"}
MAX_INLINE = 400_000


# ---------------------------------------------------------------- markdown, minimal


def inline(text: str) -> str:
    # The text comes from a run's output, which quotes pages fetched from the network.
    # Quotes are escaped too, and a link's address may hold only the characters an
    # address is made of ("&" only as the escaped "&amp;"), so nothing can end the
    # href attribute and start another.
    text = html.escape(text, quote=True)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\[([^\]]+)\]\((https://(?:[A-Za-z0-9._~:/?#@!$*+,;=%-]|&amp;)+)\)",
                  r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>', text)
    return text


def markdown(text: str) -> str:
    out, lines, index = [], text.splitlines(), 0
    while index < len(lines):
        line = lines[index]
        if line.strip().startswith("```"):
            block = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("```"):
                block.append(lines[index])
                index += 1
            out.append("<pre>" + html.escape("\n".join(block)) + "</pre>")
        elif line.lstrip().startswith("|"):
            rows = []
            while index < len(lines) and lines[index].lstrip().startswith("|"):
                rows.append([cell.strip() for cell in lines[index].strip().strip("|").split("|")])
                index += 1
            body = [row for row in rows if not all(re.fullmatch(r":?-{2,}:?", cell) for cell in row)]
            head = body[0] if len(rows) > 1 and len(body) < len(rows) else None
            table = "<table>"
            if head:
                table += "<thead><tr>" + "".join(f"<th>{inline(cell)}</th>" for cell in head) + "</tr></thead>"
            table += "<tbody>" + "".join(
                "<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in row) + "</tr>"
                for row in (body[1:] if head else body)) + "</tbody></table>"
            out.append(table)
            continue
        elif re.match(r"#{1,6}\s", line):
            level = len(line) - len(line.lstrip("#"))
            out.append(f"<h{min(level + 2, 6)}>{inline(line.lstrip('#').strip())}</h{min(level + 2, 6)}>")
        elif re.match(r"\s*([-*]|\d+[.)])\s+", line):
            ordered = bool(re.match(r"\s*\d", line))
            items = []
            while index < len(lines) and (re.match(r"\s*([-*]|\d+[.)])\s+", lines[index])
                                          or (lines[index].startswith("  ") and lines[index].strip())):
                if re.match(r"\s*([-*]|\d+[.)])\s+", lines[index]):
                    items.append(re.sub(r"^\s*([-*]|\d+[.)])\s+", "", lines[index]))
                else:
                    items[-1] += " " + lines[index].strip()
                index += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(item)}</li>" for item in items) + f"</{tag}>")
            continue
        elif line.strip():
            block = [line.strip()]
            while (index + 1 < len(lines) and lines[index + 1].strip()
                   and not re.match(r"(#{1,6}\s|\s*([-*]|\d+[.)])\s+|\||```)", lines[index + 1].lstrip())):
                index += 1
                block.append(lines[index].strip())
            out.append("<p>" + inline(" ".join(block)) + "</p>")
        index += 1
    return "\n".join(out)


# ---------------------------------------------------------------- reading an iteration


def run_dirs(config_dir: Path) -> list[Path]:
    numbered = sorted((path for path in config_dir.glob("run-*") if path.is_dir()),
                      key=lambda path: int(path.name.split("-")[1]))
    return numbered or ([config_dir] if (config_dir / "outputs").is_dir() else [])


def is_fixture(relative: Path, fixtures: list[str]) -> bool:
    return any(relative.parts[0] == name.strip("/") for name in fixtures) if relative.parts else False


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def needs_a_person(outputs: Path, run_meta: dict) -> list[str]:
    """What in one run's output a person should look at before trusting it."""
    found = []
    for path in sorted(outputs.rglob("factcheck.json")):
        try:
            verdicts = json.loads(read_text(path)).get("verdicts", [])
        except ValueError:
            found.append(f"{path.name} is not valid JSON")
            continue
        for verdict in verdicts:
            reasons = []
            if verdict.get("verdict") in NEEDS_PERSON:
                reasons.append(verdict["verdict"])
            status = str(verdict.get("check_status") or "")
            if (status == "needs user confirmation"
                    or re.fullmatch(r"needs [A-Z]\S* confirmation", status)) and not reasons:
                reasons.append("marked needs user confirmation")
            if verdict.get("fetches_differ"):
                reasons.append("two fetches of the page gave different words")
            if verdict.get("source_changed"):
                reasons.append("source changed since it was last verified")
            if verdict.get("rechecked") and verdict.get("recheck_agrees") is False:
                reasons.append("the independent re-check disagreed")
            if reasons:
                found.append(f"Claim {verdict.get('claim_id')}: " + "; ".join(reasons))
    for path in sorted(outputs.rglob("*.md")):
        text = read_text(path)
        if re.search(r"^#{0,6}\s*\**Self-check problems", text, flags=re.M | re.I):
            found.append(f"{path.name} lists self-check problems it could not fix")
    for path in sorted(outputs.rglob("stopped.md")):
        first = next((line.strip("# ").strip() for line in read_text(path).splitlines() if line.strip()), "")
        found.append(f"The run stopped and wrote stopped.md: {first[:160]}")
    if run_meta.get("is_error"):
        found.append(f"The run ended in an error ({run_meta.get('stopped_because')})")
    for denial in run_meta.get("permission_denials") or []:
        found.append("A tool call was refused: " + str(denial.get("tool_name") or denial)[:120])
    return found


def build_run(run_dir: Path, fixtures: list[str], root: Path) -> dict:
    outputs = run_dir / "outputs"
    meta = json.loads(read_text(run_dir / "run_meta.json")) if (run_dir / "run_meta.json").is_file() else {}
    timing = json.loads(read_text(run_dir / "timing.json")) if (run_dir / "timing.json").is_file() else {}
    grading = json.loads(read_text(run_dir / "grading.json")) if (run_dir / "grading.json").is_file() else None
    reports, raw = [], []
    for path in sorted(path for path in outputs.rglob("*") if path.is_file()):
        relative = path.relative_to(outputs)
        if is_fixture(relative, fixtures) or path.name == ".DS_Store":
            continue
        is_report = (path.suffix.lower() == ".md" and "fetched" not in relative.parts
                     and "pages" not in "".join(relative.parts[:-1]))
        entry = {"name": str(relative), "bytes": path.stat().st_size, "path": str(path.relative_to(root))}
        if is_report and path.stat().st_size <= MAX_INLINE:
            entry["html"] = markdown(read_text(path))
            reports.append(entry)
        else:
            raw.append(entry)
    order = {name: index for index, name in enumerate(REPORT_ORDER)}
    reports.sort(key=lambda entry: (order.get(Path(entry["name"]).name, len(order)), entry["name"]))
    return {
        "reports": reports, "raw": raw, "needs_person": needs_a_person(outputs, meta) if outputs.is_dir() else [],
        "seconds": timing.get("total_duration_seconds"), "tokens": timing.get("total_tokens"),
        "grading": (grading or {}).get("expectations"),
        "isolated": bool((meta.get("isolation") or {}).get("outside_project"))}


def build(root: Path) -> dict:
    benchmark_path = root / "benchmark.json"
    if not benchmark_path.is_file():
        raise FileNotFoundError(f"{benchmark_path} not found: run `python -m scripts.bench score {root}` first")
    benchmark = json.loads(read_text(benchmark_path))
    cases = []
    for row in benchmark["cases"]:
        case_dir = root / row["id"]
        meta = json.loads(read_text(case_dir / "eval_metadata.json"))
        fixtures = meta.get("fixtures") or ["decision.yaml", "costs"]
        statements = [entry for entry in benchmark["statements"] if entry["case"] == row["id"]]
        changed = [entry for entry in statements
                   if entry["with_skill"]["passed"] / entry["with_skill"]["runs"]
                   != entry["old_skill"]["passed"] / entry["old_skill"]["runs"]]
        notes_path = case_dir / "grader_notes.md"
        cases.append({
            "id": row["id"], "prompt": meta.get("prompt", ""), "fixtures": fixtures,
            "stats": row["configs"], "statements": statements, "changed": changed,
            "verdicts": [entry for entry in benchmark["verdict_stability"] if entry["case"] == row["id"]],
            "grader_notes": markdown(read_text(notes_path)) if notes_path.is_file() else None,
            "runs": {config: [build_run(run_dir, fixtures, root) for run_dir in run_dirs(case_dir / config)]
                     for config in CONFIGS}})
    return {"cases": cases, "benchmark_html": markdown(read_text(root / "benchmark.md"))
            if (root / "benchmark.md").is_file() else "", "labels": LABEL,
            "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "folder": str(root)}


# ---------------------------------------------------------------- the page

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="/*POLICY*/"><title>Skill comparison review</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root { --bg:#fbfaf7; --panel:#fff; --ink:#1d1c1a; --soft:#5d5a55; --line:#dedad2; --accent:#1f5fa8;
        --good:#1e6b3a; --bad:#a3271f; --warn:#8a5a00; --goodbg:#e6f3ea; --badbg:#fbe9e7; --warnbg:#fff4d6; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#171615; --panel:#201f1d; --ink:#ece9e3; --soft:#a8a39a; --line:#3a3835; --accent:#7fb2ee;
          --good:#7fd19b; --bad:#f09a92; --warn:#e9c46a; --goodbg:#1d3326; --badbg:#3d201d; --warnbg:#3a3015; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; }
header { padding:14px 22px; border-bottom:1px solid var(--line); display:flex; gap:18px; align-items:baseline; flex-wrap:wrap; }
header h1 { font-size:18px; margin:0; } header span { color:var(--soft); font-size:13px; }
nav { display:flex; gap:6px; padding:10px 22px; border-bottom:1px solid var(--line); flex-wrap:wrap; }
button { font:inherit; color:var(--ink); background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:5px 11px; cursor:pointer; }
button.on { border-color:var(--accent); color:var(--accent); font-weight:600; }
main { max-width:1180px; margin:0 auto; padding:18px 22px 80px; }
section { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:14px 18px; margin:14px 0; }
h2 { font-size:17px; margin:0 0 8px; } h3 { font-size:15px; margin:16px 0 6px; } h4,h5,h6 { font-size:14px; margin:12px 0 4px; }
table { border-collapse:collapse; width:100%; margin:8px 0; font-size:13.5px; display:block; overflow-x:auto; }
th, td { border:1px solid var(--line); padding:4px 8px; text-align:left; vertical-align:top; }
th { background:var(--bg); font-weight:600; }
pre { background:var(--bg); border:1px solid var(--line); border-radius:6px; padding:10px; overflow:auto; font-size:12.5px; max-height:520px; white-space:pre-wrap; word-break:break-word; }
code { background:var(--bg); padding:1px 4px; border-radius:4px; font-size:12.5px; }
details { border:1px solid var(--line); border-radius:6px; margin:6px 0; padding:0 10px; }
details > summary { cursor:pointer; padding:7px 0; color:var(--soft); }
details[open] > summary { color:var(--ink); font-weight:600; }
.prompt { white-space:pre-wrap; color:var(--soft); margin:0 0 4px; }
.pill { display:inline-block; border-radius:10px; padding:0 8px; font-size:12.5px; margin-right:4px; }
.good { background:var(--goodbg); color:var(--good); } .bad { background:var(--badbg); color:var(--bad); } .warn { background:var(--warnbg); color:var(--warn); }
.cols { display:grid; grid-template-columns:1fr 1fr; gap:14px; } @media (max-width:860px) { .cols { grid-template-columns:1fr; } }
.muted { color:var(--soft); font-size:13px; } ul { margin:4px 0 8px 20px; padding:0; }
textarea { width:100%; min-height:90px; font:inherit; color:var(--ink); background:var(--bg); border:1px solid var(--line); border-radius:6px; padding:8px; }
.report { border-top:1px solid var(--line); margin-top:10px; padding-top:6px; }
#saved { color:var(--soft); font-size:12.5px; margin-left:8px; }
</style></head><body>
<header><h1>Skill comparison review</h1><span id="where"></span></header>
<nav id="nav"></nav><main id="main"></main>
<script nonce="/*NONCE*/">
const DATA = /*DATA*/null/*END*/;
const L = DATA.labels, CONFIGS = ["with_skill", "old_skill"];
let feedback = {}, view = {tab: 0, config: "with_skill", run: 0};
const el = (tag, attrs, ...kids) => { const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) { if (k === "html") n.innerHTML = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v); }
  for (const kid of kids.flat()) if (kid != null) n.append(kid); return n; };
const pct = r => r == null ? "n/a" : (r * 100).toFixed(0) + "%";
function nav() {
  const bar = document.getElementById("nav"); bar.replaceChildren();
  DATA.cases.forEach((c, i) => bar.append(el("button", {class: view.tab === i ? "on" : "", onclick: () => { view = {tab: i, config: "with_skill", run: 0}; draw(); }}, (i + 1) + ". " + c.id)));
  bar.append(el("button", {class: view.tab === -1 ? "on" : "", onclick: () => { view.tab = -1; draw(); }}, "Benchmark"));
}
function pillFor(entry, config) { const d = entry[config]; const cls = d.passed === d.runs ? "good" : d.passed === 0 ? "bad" : "warn";
  return el("span", {class: "pill " + cls}, d.passed + " of " + d.runs); }
function summary(c) {
  const box = el("section", {}, el("h2", {}, "Summary"), el("p", {class: "prompt"}, "Task: " + c.prompt));
  // What changed against the earlier skills.
  box.append(el("h3", {}, "What changed against the earlier skills"));
  const s = c.stats, runsLine = cfg => L[cfg] + ": " + s[cfg].run_passed.map(p => p + "/" + s[cfg].statements).join(", ") + " statements passed by run (mean " + pct(s[cfg].pass_rate.mean) + ")";
  box.append(el("p", {class: "muted"}, runsLine("with_skill") + ". " + runsLine("old_skill") + "."));
  if (c.changed.length) {
    const t = el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Statement that separates them"), el("th", {}, "Revised"), el("th", {}, "Earlier"))));
    const body = el("tbody"); c.changed.forEach(e => body.append(el("tr", {}, el("td", {}, e.text + (e.critical ? "  (critical)" : "")), el("td", {}, pillFor(e, "with_skill")), el("td", {}, pillFor(e, "old_skill")))));
    t.append(body); box.append(t);
  } else box.append(el("p", {}, "No statement separates the two versions in this case."));
  const same = c.statements.length - c.changed.length;
  box.append(el("p", {class: "muted"}, same + " of " + c.statements.length + " statements had the same result for both versions."));
  // Verdicts.
  if (c.verdicts.length) {
    box.append(el("h3", {}, "Verdicts, by run"));
    const t = el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Claim"), el("th", {}, "Revised"), el("th", {}, "Earlier"), el("th", {}, "Stable?"))));
    const body = el("tbody");
    c.verdicts.forEach(v => { const cell = cfg => v[cfg].labels.length ? v[cfg].labels.map((x, i) => x + (v[cfg].fetches[i] ? " [" + v[cfg].fetches[i] + "]" : "")).join("; ") : "none";
      const moved = CONFIGS.filter(cfg => v[cfg].label_changes).map(cfg => L[cfg].toLowerCase());
      const status = moved.length ? el("span", {class: "pill bad"}, "label changes between " + moved.join(" and ") + " runs") : v.label_differs_anywhere ? el("span", {class: "pill warn"}, "differs between versions") : el("span", {class: "pill good"}, "same in every run");
      body.append(el("tr", {}, el("td", {}, v.claim), el("td", {}, cell("with_skill")), el("td", {}, cell("old_skill")), el("td", {}, status))); });
    t.append(body); box.append(t, el("p", {class: "muted"}, "In brackets: the first 12 characters of the hash of the saved page text the verdict rested on."));
  }
  // What needs a person.
  box.append(el("h3", {}, "Needs a person to look"));
  const cols = el("div", {class: "cols"});
  CONFIGS.forEach(cfg => { const col = el("div", {}, el("strong", {}, L[cfg])); const ul = el("ul"); let n = 0;
    c.runs[cfg].forEach((r, i) => r.needs_person.forEach(item => { n++; ul.append(el("li", {}, "Run " + (i + 1) + ": " + item)); }));
    c.statements.filter(e => e[cfg].passed < e[cfg].runs).forEach(e => { n++; ul.append(el("li", {}, "Failed in " + (e[cfg].runs - e[cfg].passed) + " of " + e[cfg].runs + " runs: " + e.text)); });
    col.append(n ? ul : el("p", {class: "muted"}, "Nothing flagged.")); cols.append(col); });
  box.append(cols);
  if (c.grader_notes) box.append(el("details", {}, el("summary", {}, "Grader's notes on what the statements do not capture"), el("div", {html: c.grader_notes})));
  return box;
}
function rawFile(f) { const d = el("details", {}, el("summary", {}, f.name + "  (" + f.bytes.toLocaleString() + " bytes)")); let loaded = false;
  d.addEventListener("toggle", async () => { if (!d.open || loaded) return; loaded = true; const pre = el("pre", {}, "loading…"); d.append(pre);
    try { const r = await fetch("/file?path=" + encodeURIComponent(f.path)); pre.textContent = r.ok ? await r.text() : "Could not load (" + r.status + "). Open the file at: " + DATA.folder + "/" + f.path; }
    catch (e) { pre.textContent = "Open the file at: " + DATA.folder + "/" + f.path; } });
  return d; }
function reports(c) {
  const box = el("section", {}, el("h2", {}, "Reports"));
  const pick = el("div", {});
  CONFIGS.forEach(cfg => c.runs[cfg].forEach((r, i) => pick.append(el("button", {class: view.config === cfg && view.run === i ? "on" : "", onclick: () => { view.config = cfg; view.run = i; draw(); }}, L[cfg] + (c.runs[cfg].length > 1 ? ", run " + (i + 1) : "")), " ")));
  box.append(pick);
  const r = c.runs[view.config][view.run]; if (!r) return box;
  box.append(el("p", {class: "muted"}, (r.seconds != null ? Math.round(r.seconds) + " s, " : "") + (r.tokens != null ? r.tokens.toLocaleString() + " tokens, " : "") + (r.isolated ? "run outside the project" : "run inside the project")));
  r.reports.forEach((f, i) => { const d = el("details", i === 0 ? {open: ""} : {}, el("summary", {}, f.name), el("div", {class: "report", html: f.html})); box.append(d); });
  if (!r.reports.length) box.append(el("p", {}, "This run wrote no report."));
  if (r.grading) { const d = el("details", {}, el("summary", {}, "Formal grades for this run (" + r.grading.filter(g => g.passed).length + " of " + r.grading.length + " passed)"));
    const t = el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, ""), el("th", {}, "Statement"), el("th", {}, "Evidence")))); const body = el("tbody");
    r.grading.forEach(g => body.append(el("tr", {}, el("td", {}, el("span", {class: "pill " + (g.passed ? "good" : "bad")}, g.passed ? "pass" : "fail")), el("td", {}, g.text), el("td", {}, g.evidence || ""))));
    t.append(body); d.append(t); box.append(d); }
  const raw = el("details", {}, el("summary", {}, "Raw files (" + r.raw.length + "): script output, saved pages, JSON"));
  r.raw.forEach(f => raw.append(rawFile(f))); box.append(raw);
  box.append(el("p", {class: "muted"}, "Not listed: the test's own input files (" + c.fixtures.join(", ") + ")."));
  return box;
}
function feedbackBox(c) {
  const area = el("textarea", {placeholder: "Your notes on this case. Saved as you type."}); area.value = feedback[c.id] || "";
  const saved = el("span", {id: "saved"}); let timer;
  area.addEventListener("input", () => { feedback[c.id] = area.value; clearTimeout(timer); timer = setTimeout(async () => {
    const body = {reviews: DATA.cases.map(x => ({run_id: x.id, feedback: feedback[x.id] || "", timestamp: new Date().toISOString()})), status: "in_progress"};
    try { const r = await fetch("/api/feedback", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}); saved.textContent = r.ok ? "saved" : "not saved"; }
    catch (e) { saved.textContent = "not saved (page opened as a file)"; } }, 500); });
  return el("section", {}, el("h2", {}, "Your feedback", saved), area);
}
function draw() { nav(); const main = document.getElementById("main"); main.replaceChildren();
  if (view.tab === -1) { main.append(el("section", {html: DATA.benchmark_html})); return; }
  const c = DATA.cases[view.tab]; main.append(summary(c), reports(c), feedbackBox(c)); window.scrollTo(0, 0); }
document.getElementById("where").textContent = DATA.folder + "  ·  built " + DATA.generated;
fetch("/api/feedback").then(r => r.ok ? r.json() : {reviews: []}).then(d => { (d.reviews || []).forEach(x => feedback[x.run_id] = x.feedback); draw(); }).catch(draw);
</script></body></html>
"""


def policy(nonce: str) -> str:
    """Nothing from the network, and no script but the page's own: text from a run's
    output that reached the page as markup could not run."""
    return (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'")


def page(root: Path, nonce: str | None = None) -> str:
    nonce = nonce or secrets.token_urlsafe(16)
    # No "<" at all in the embedded data: "</script>" would end the script, and "<!--"
    # followed by "<script" would make the browser read on past its end.
    data = json.dumps(build(root)).replace("<", "\\u003c")
    return (PAGE.replace("/*POLICY*/", policy(nonce)).replace("/*NONCE*/", nonce)
            .replace("/*DATA*/null/*END*/", data))


class Handler(BaseHTTPRequestHandler):
    root: Path

    def _send(self, status: int, body: bytes, kind: str, nonce: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if nonce:
            self.send_header("Content-Security-Policy", policy(nonce))
        self.end_headers()
        self.wfile.write(body)

    def _own_page(self) -> bool:
        """True when the request is addressed to this server by its own name and, if it
        says where it comes from, comes from this server's page. Any other site open in
        the browser is refused: it could otherwise read the iteration's files (by naming
        this server under its own domain) or overwrite the feedback."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host", "") in hosts and (origin is None or origin in {f"http://{h}" for h in hosts}):
            return True
        self._send(403, b"refused: not a request from this review page", "text/plain")
        return False

    def do_GET(self) -> None:
        if not self._own_page():
            return
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/":
            try:
                nonce = secrets.token_urlsafe(16)
                self._send(200, page(self.root, nonce).encode("utf-8"), "text/html; charset=utf-8", nonce)
            except (OSError, ValueError, KeyError) as error:
                self._send(500, str(error).encode("utf-8"), "text/plain; charset=utf-8")
        elif url.path == "/api/feedback":
            path = self.root / "feedback.json"
            self._send(200, path.read_bytes() if path.is_file() else b'{"reviews": []}', "application/json")
        elif url.path == "/file":
            wanted = urllib.parse.parse_qs(url.query).get("path", [""])[0]
            target = (self.root / wanted).resolve()
            if self.root.resolve() not in target.parents or not target.is_file():
                self._send(404, b"not found", "text/plain")
            elif target.stat().st_size > 5_000_000:
                self._send(200, f"{target.stat().st_size:,} bytes: too large to show. Open {target}".encode(),
                           "text/plain; charset=utf-8")
            else:
                self._send(200, target.read_bytes(), "text/plain; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        if not self._own_page():
            return
        if self.path != "/api/feedback":
            self._send(404, b"not found", "text/plain")
            return
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            if not isinstance(data, dict) or not isinstance(data.get("reviews"), list):
                raise ValueError("reviews must be a list")
        except (ValueError, TypeError) as error:
            self._send(400, str(error).encode("utf-8"), "text/plain")
            return
        (self.root / "feedback.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self._send(200, b'{"ok": true}', "application/json")

    def log_message(self, format: str, *args: object) -> None:
        return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder")
    parser.add_argument("--port", type=int, default=3118)
    parser.add_argument("--static", default=None, help="write one HTML file and stop (no feedback saving)")
    args = parser.parse_args(argv)
    root = Path(args.folder).resolve()
    try:
        if args.static:
            Path(args.static).write_text(page(root), encoding="utf-8")
            print(f"wrote {args.static}")
            return 0
        page(root)                                  # fail now, not on the first request
    except (OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    Handler.root = root
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"review page: http://127.0.0.1:{args.port}  (this machine only; Ctrl-C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
