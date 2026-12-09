# Source registry format

`references/source-registry.yaml` is the one list of official sources that the
skills read at run time. Every verdict and every rate anchor traces back to an entry
here, or it is labelled as an assumption. The file is validated by
`schemas/registry.py` (`SourceRegistry`).

## Entry

```yaml
- id: fedramp-deadlines
  title: FedRAMP Rev5 deadlines
  tier: T2
  url: https://www.fedramp.gov/2026/providers/updating/deadlines/rev5/
  other_urls: []                                # more official pages for the same source
  topics: [fedramp, rev5, timeline]
  doc_version: "Consolidated Rules for 2026"    # as shown on the page
  last_verified: 2026-12-05
  content_hash: sha256:...                      # change detection
  access: ok                                    # ok | restricted | unreachable
  pinned_quotes:                                # verbatim, 25 words or fewer each
    - "..."
  supersedes: []                                # e.g. legacy playbook pages
  notes: Pin the exact clause text used in verdicts
```

| Field | Meaning |
| --- | --- |
| `id` | Stable id. Cost lines (`anchor`) and uncertainties (`basis: source:<id>`) refer to it. |
| `title` | Title as the source shows it. |
| `tier` | `T1` law and regulation, `T2` binding policy, `T3` official program guidance, `T4` oversight, `T5` industry, `rate-anchor` published rate data, `method` estimating method, `T2-derived` generated from a T2 source (never cited alone; cite the T2 source), `detection-only` a mirror or feed used only to notice change (never cited). |
| `url` | The exact canonical URL that was fetched. |
| `other_urls` | Further official URLs for the same source (PDF, companion pages). |
| `topics` | Tags the Fact Checker routes claims by. |
| `doc_version` | The source's own version, revision or date label, exactly as shown. Null if the page shows none. |
| `last_verified` | Date the entry was last fetched and read. |
| `content_hash` | `sha256:` of the normalised fetched text. Null when the source could not be read. |
| `access` | `ok`, `restricted` (paywalled or blocked to automated fetches) or `unreachable`. |
| `pinned_quotes` | Short verbatim excerpts that must still be present on re-fetch. |
| `supersedes` | Older official pages this entry replaces. Citing one of those is an *Outdated* trap. |
| `notes` | Anything a reviewer needs to know. |

## Add-on libraries

`libraries/<id>.yaml` holds the entries for one framework, off until the user turns
it on (`uv run python -m scripts.libraries enable <id>` from the plugin folder, or
`/decision-assurance:setup`).
Which libraries are on is the user's setting, in the state folder (`libraries.yaml`),
so a published copy ships with none enabled. `load_registry()` adds the enabled
libraries' entries to the core registry; `registry_update` writes the core file only.

```yaml
library: soc2                       # must match the file name
title: SOC 2 Type 2 and the five Trust Services Criteria
publisher: AICPA & CIMA
description: what it covers, and what the user must supply
covers: [security, availability, processing-integrity, confidentiality, privacy]
entries: [ ...registry entries, same format as above... ]
```

Two entry fields matter most here:

| Field | Meaning |
| --- | --- |
| `user_copy` | The full text is not public (sold, licensed, or not readable by a fetch). The user may put a copy they are entitled to in `<state folder>/library-copies/<library>/<entry-id>.pdf` (or `.txt`, `.md`, `.html`). A verdict that rests on it saves the passages as `fetched/<entry-id>.user-copy.txt` and waits on the user's confirmation (self-check code `user-copy-unconfirmed`). |
| `library` | Set by the loader to the library's id. Left out in the files. |

A standard (an ISO standard, the Trust Services Criteria, AIUC-1, SS 584) is tier T2
for claims about what that standard requires of those certifying to it. It says
nothing about what the law requires.

## Rules

- **Nothing is invented.** If a page is paywalled or unreachable, the entry keeps its
  `url`, sets `access` to `restricted` or `unreachable`, and leaves `content_hash`
  null. `pinned_quotes` stay empty unless an official public excerpt was read (for
  example a publisher's sample PDF or a description page); the notes then say exactly
  what was read. A claim that depends on text that was not read is *Unverifiable*.
- **Python never fetches.** Claude fetches pages with WebFetch and saves the text.
  `scripts/registry_check.py` only hashes and compares what it is given.
- **A changed source is never auto-accepted.** The check reports; a person updates the
  entry.

## How change detection works

The fetch tool returns extracted text, not the raw bytes of a page, so the same page
can produce slightly different text on two fetches. A whole-page hash alone would
raise false alarms. Each entry therefore carries two signals:

1. `content_hash`: sha256 of the fetched text after Unicode normalisation (NFKC) and
   whitespace collapsing.
2. `pinned_quotes`: verbatim excerpts that are checked for presence in the new text.

`registry_check.py` reports one status per entry:

| Status | Meaning | What to do |
| --- | --- | --- |
| `unchanged` | Hash matches. For an entry with no hash, every pinned quote is still present and its version label, if it has one, is in the text. | Nothing. |
| `hash-changed` | Text differs, every pinned quote is still present. | Review. Often extraction noise or an unrelated edit. |
| `quote-missing` | A pinned quote, or the quote behind a deadline read from this entry, is gone. | Treat the source as changed. Re-read it and re-check dependent verdicts. |
| `version-not-seen` | No stored hash, every pinned quote present, but the version label is not in the text. | Review. The quotes alone do not show this is the same version. |
| `new-text` | A previously unreadable entry now has text. | Review and pin it. |
| `not-fetched` | No text was supplied for a readable entry (`access: ok`, or any entry with a stored hash). | The fetch failed or was skipped. |
| `no-baseline` | Restricted or unreachable, and still no text. | Nothing to compare. |
| `unknown-id` | Text supplied for an id that is not in the registry. | Fix the id or add the entry. |

Exit codes: `0` nothing to review, `10` something needs review, `1` error.

## Deadlines

Dated cut-offs are read from fetched pages and stored in the registry, so no date is
hard-coded in Python. The cost red-flag checks read this list.

```yaml
deadlines:
  - id: rev5-example
    date: 2027-01-01
    description: What the cut-off is, in the source's terms
    source: fedramp-deadlines        # registry id the date was read from
    quote: "..."                     # verbatim, 25 words or fewer
```
