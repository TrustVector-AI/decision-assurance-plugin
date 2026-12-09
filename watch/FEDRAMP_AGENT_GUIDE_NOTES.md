# FedRAMP agent guide: what the pages say

> Status: test evidence for P13, not release sign-off. These notes record what the
> pages said and what the tests checked. They do not approve a release, a pin or
> a verdict. Verdicts that rest on an unpinned release wait on the user's confirmation.

retrieved_at: 2026-12-06T04:08:58Z to 2026-12-06T04:17:07Z (pages, through WebFetch);
2026-12-06T04:30Z to 04:35Z (JSON downloads, by `scripts/rules_diff.py`)

Sources: https://www.fedramp.gov/2026/sources/#agents , https://www.fedramp.gov/2026/llms.txt ,
https://www.fedramp.gov/2026/sources/rules/ . Everything below comes from those pages
and from the JSON files they list, fetched in the windows above. Nothing is from
memory. Where the pages are silent this file says "not documented".

The fetch replies behind each quotation are kept on this machine under
`reports/_p13/replies/` (not in git). "replies/sources-2" below means the file
`reports/_p13/replies/sources-2.txt`.

## In brief

| Question | What FedRAMP says | Where |
| --- | --- | --- |
| Which file for a provider with a known certification type and class? | "Select the provider profile for that type and class." | sources page, AGENTS, "Choose a rules download" |
| Which file for a definition? | "Use the definitions file from the same release." "Provider profiles omit definitions." | same |
| Which file for an agency, another actor, or a question across profiles? | "Use the complete consolidated rules." "Follow the rules interpretation guide for applicability, class overrides, and effective dates." | same |
| How is a release identified? | "Record the release as `info.meta.baseline` + `.v` + `info.version`, along with `info.last_updated`." | same |
| Must downloads match? | "Check that related downloads have the same release." | same |
| What does a citation contain? | "cite the release printed above, rule ID `AFC-CSO-INB`, and path `.FRR.AFC.data.all.CSO["AFC-CSO-INB"]` in the 20x Class A file." (release, rule ID, JSON path, file) | sources page, "Look Up a Record" |
| Narrative or JSON? | "Use narrative pages to explain the process and JSON records to establish obligations." | sources page, "Read the Narrative Guidance" |
| When they disagree? | "If the sources appear to disagree, identify the page and the versioned rule and describe the difference." | same |
| What are llms.txt and llms-full.txt for? | "Use the page index to find a page, or search the full narrative text." "...search the [full narrative text](llms-full.txt) and cite the published page URL." | sources page; llms.txt |

Every sentence in this table came back in the same words in two separate replies.

## What this project does with it

- `python3 -m scripts.rules_diff lookup <RULE-ID>` reads the provider profile when
  type and class are both given, otherwise the complete rules; downloads the
  definitions file with it; refuses the set unless every file reports one release
  and one `last_updated`; and prints the citation (release with last_updated, rule
  ID, JSON path, file, date retrieved).
- `python3 -m scripts.rules_diff related <tag>` stores the profiles and definitions
  beside a downloaded release, with a hash and time per file, under the same check.
- The fact checker rests every FedRAMP rule obligation on a JSON record; a narrative
  page alone is never Supported; a disagreement is reported as a
  "Narrative/JSON difference" with the verdict set from the JSON.
- Two things here go beyond what the pages say, and are this project's choices:
  the **date retrieved** in the citation (the pages ask only for `info.last_updated`),
  and the **dotted path** `FRR.FRC.data.all.APP.FRC-APP-MLF` beside FedRAMP's jq form
  `.FRR.FRC.data.all.APP["FRC-APP-MLF"]` (both are kept in every saved lookup).

## What the downloads showed (2026-12-06)

The Latest Rules page lists 16 links (8 files, each formatted and minified), all under
`https://www.fedramp.gov/2026/sources/latest/`. The seven formatted files below were
downloaded and stored under `watch/fedramp-rules/CR26.v33/`; the minified copies were
not downloaded (the page says "Formatted and minified files contain the same data.").

| Stored as | Release in the file | last_updated | Bytes | sha256 |
| --- | --- | --- | --- | --- |
| `definitions/fedramp-definitions.json` | CR26.v33 | 2026-12-03 | 65,390 | `sha256:7a77771092841ef168e6358051f11d637f252ecc41a346665b4262943516d312` |
| `profiles/fedramp-providers-20x-class-a-rules.json` | CR26.v33 | 2026-12-03 | 191,982 | `sha256:e13a0a389274f6616732b6b84d929394b566b5ff6b957f972ad8cdd7627b9f7a` |
| `profiles/fedramp-providers-20x-class-b-rules.json` | CR26.v33 | 2026-12-03 | 324,204 | `sha256:343c0d493c6e3fcec351e21fdff03bc77b86d5f456ed234626673f1b8d566f18` |
| `profiles/fedramp-providers-20x-class-c-rules.json` | CR26.v33 | 2026-12-03 | 324,237 | `sha256:b3909c3b89a828c68d3bf933f7e3ba27db11b5a15f731b5920a7ad51758ba58c` |
| `profiles/fedramp-providers-rev5-class-b-rules.json` | CR26.v33 | 2026-12-03 | 315,838 | `sha256:49becbde93a51b77d1968d48282674d15ec490a7d4821d0d8ca7a0289a67b1d4` |
| `profiles/fedramp-providers-rev5-class-c-rules.json` | CR26.v33 | 2026-12-03 | 359,787 | `sha256:9af858519667be0df0df00dd9b9c299e42cd0068ccbbb4c5d50c8c561ba0f53d` |
| `profiles/fedramp-providers-rev5-class-d-rules.json` | CR26.v33 | 2026-12-03 | 382,204 | `sha256:93833fab4ceb8f123d4ebac75edf141a85cac31056f97c9e599444c37cdf8886` |

- Every file reports release `CR26.v33`, `last_updated` 2026-12-03.
- Each profile's `info.meta.profiles` names its own type and class (for example
  `{"20x": ["a"]}`); the definitions file's is `{}`; all seven have
  `info.meta.generated: true` and `source: "Generated by FedRAMP/rules/profile-export.ts"`.
- The complete rules as served by fedramp.gov
  (`.../latest/fedramp-consolidated-rules.json`) have the same sha256 as the copy
  taken from the GitHub tag `CR26.v33` on 2026-12-05: `sha256:f3f4efc9a25ce2610e6a5469c43b7ee77afb8029601272f01a688b89f83e8de4`.
- The definitions file's `FRD` section is identical to the complete rules' `FRD`.
- A profile has no `varies_by_class`: the exporter has already put each class's
  fields in place and left out rules that do not apply. Paths are the same as in the
  complete rules.
- **Cross-check.** Reading the complete rules by the interpretation guide (subset
  applicability, `varies_by_class.<class>.applicable`, whole-field class overrides)
  reproduces every profile exactly:

| Profile | Rules in profile | Only in profile | Only by our reading | Rules with a differing field |
| --- | --- | --- | --- | --- |
| 20x-a | 71 | 0 | 0 | 0 |
| 20x-b | 161 | 0 | 0 | 0 |
| 20x-c | 161 | 0 | 0 | 0 |
| rev5-b | 166 | 0 | 0 | 0 |
| rev5-c | 166 | 0 | 0 | 0 |
| rev5-d | 166 | 0 | 0 | 0 |

- **No release is pinned.** `watch/pins.json` does not exist. Nothing in this work
  created or moved a pin. Pinning `CR26.v33` remains the user's decision:
  `python3 -m scripts.rules_diff pin CR26.v33 --approved-by "<your name>"`.

The interpretation guide the pages link to is
`https://github.com/FedRAMP/rules/blob/main/AGENTS.md#interpret-a-rule`, on the
`main` branch. This project read `AGENTS.md` at tag `CR26.v33` on 2026-12-05; what it
says is in `watch/RULES_REPO_NOTES.md`. The copy on `main` was not read for this
file and can drift from the tag.

---

# The reading in full

Read on 2026-12-06 between 04:08 and 04:18 UTC (2026-12-05 local). Everything below
comes from pages fetched in that window. Nothing is from memory.

## How this was read, and how far to trust it

Pages fetched, all on `www.fedramp.gov`:

| Short name | URL | Replies |
| --- | --- | --- |
| sources | https://www.fedramp.gov/2026/sources/ | `reports/_p13/replies/sources-1.txt` to `sources-11.txt` |
| sources (Markdown copy) | https://www.fedramp.gov/2026/sources/index.md | `reports/_p13/replies/sources-md-1.txt` |
| llms.txt | https://www.fedramp.gov/2026/llms.txt | `reports/_p13/replies/llms-txt-1.txt` to `llms-txt-4.txt` |
| llms-full.txt | https://www.fedramp.gov/2026/llms-full.txt | `reports/_p13/replies/llms-full-1.txt` (first 100,000 characters only) |
| rules | https://www.fedramp.gov/2026/sources/rules/ | `reports/_p13/replies/rules-1.txt` to `rules-7.txt` |
| rules (Markdown copy) | https://www.fedramp.gov/2026/sources/rules/index.md | `reports/_p13/replies/rules-md-1.txt`, `rules-md-2.txt` |
| using-rules | https://www.fedramp.gov/2026/rules/ | `reports/_p13/replies/using-rules-1.txt` (one check, see "Interpretation guide") |

**The fetch tool never returned a page in full.** Five requests for complete text
(one per page, plus the two Markdown copies) each came back as a summary. The tool
also limits each quotation to about 125 characters. So every passage below was
obtained by asking for it in short consecutive pieces, and is joined here from those
pieces. No passage carries the mark "full text".

Marks used:

- **seen twice**: the same words came back in two separate replies.
- **seen once (not confirmed)**: one reply only.
- **tool reported none**: the tool was asked whether the page mentions something and
  answered no. This is the weakest kind of evidence: a summariser's "no", once.

Each reply file records the URL, the UTC time and the exact request. Retrieval times
(UTC, all on 2026-12-06), by reply file, so that any item below can be dated from the
reply names beside it:

| Time | Reply files |
| --- | --- |
| 04:08:58 | sources-1, llms-txt-1, rules-1 |
| between 04:08:58 and 04:10:24 | sources-2, rules-2, llms-txt-2 |
| 04:10:24 | sources-md-1, rules-md-1 |
| 04:11:26 | sources-3, sources-4, sources-5 |
| 04:12:22 | sources-6, sources-7, rules-3 |
| 04:13:06 | rules-4, llms-txt-3, llms-full-1 |
| 04:13:59 | sources-8, sources-9, rules-5 |
| 04:15:16 | rules-6, rules-md-2, llms-txt-4 |
| 04:16:19 | sources-10, rules-7, using-rules-1 |
| 04:17:07 | sources-11 |

The clock was read as each batch of requests was sent; replies came back within
seconds. The fetch tool caches a page for 15 minutes, so the later replies about a
page were very likely answered from the copy fetched at the first time shown for it.
"Seen twice" therefore means two separate readings of the same fetched copy by the
tool's model, not two downloads of the page.

Not fetched in this reading: anything on `github.com` (the pages link there; URLs are
recorded only). The JSON downloads were made afterwards by script; see above.

---

## a. Which file to use

Page: https://www.fedramp.gov/2026/sources/ , heading "AGENTS" (anchor `#agents`),
sub-heading "Choose a rules download". The section opens with two sentences and then a
table with columns "Question" and "Download".

| Question (as worded on the page) | What the page says to use | Mark | Replies, time UTC |
| --- | --- | --- | --- |
| "Which rules apply to a provider with a known certification type and class?" | "Select the provider profile for that type and class." | seen twice | sources-2 (04:08:58 to 04:10:24), sources-7 (04:12:22) |
| "How does FedRAMP define a term?" | "Use the definitions file from the same release." and "Provider profiles omit definitions." | seen twice | sources-2, sources-7 |
| "What applies to an agency or another actor? How do rules differ across profiles?" | "Use the complete consolidated rules." then "Follow the rules interpretation guide for applicability, class overrides, and effective dates." | seen twice | sources-7, sources-8 (04:13:59) |

Other sentences in the same place:

- "Start at Latest Rules." (link to https://www.fedramp.gov/2026/sources/rules/) —
  seen twice (sources-2, sources-11 at 04:17:07).
- "Identify the affected party, certification type, class, path, and date relevant to
  the question." — seen twice (sources-2, sources-11).
- About the provider profile: "It contains the rules selected by the exporter for that
  profile." and "Check the remaining path, timing, and other conditions in each
  record." — seen twice (sources-2, sources-7).
- "Formatted and minified files contain the same data." — seen twice (sources-2,
  sources-7).

The interpretation guide link is `https://github.com/FedRAMP/rules/blob/main/AGENTS.md#interpret-a-rule`
(link text "rules interpretation guide"; URL seen in four replies: sources-1, -3, -7,
-8). It is on `github.com`, so it was **not fetched**. Note it points at the `main`
branch, not at a release tag.

llms.txt says the same in brief (https://www.fedramp.gov/2026/llms.txt, seen twice:
llms-txt-3 at 04:13:06, llms-txt-4 at 04:15:16):

- "For provider questions, download the JSON for the certification type and class from
  [Latest Rules](sources/rules/)."
- "That page also lists definitions and the complete rules for other actors and
  cross-profile questions."

## b. How a release is identified

Page: https://www.fedramp.gov/2026/sources/ , "Choose a rules download", after the
table.

- "Record the release as `info.meta.baseline` + `.v` + `info.version`, along with
  `info.last_updated`." — seen twice (sources-2, sources-7).
- "Check that related downloads have the same release." — seen twice (sources-2,
  sources-7).
- "For a historical release, use its versioned files or release ZIP." (link on "release
  ZIP": https://github.com/FedRAMP/rules/releases) — seen twice (sources-2, sources-7).
  Where "its versioned files" are is not stated.
- "To validate the consolidated dataset, use the schema from that release or the
  matching rules commit." — seen twice (sources-2, sources-7). No schema URL is given.

The page's own example builds the label the same way, in jq (seen twice: sources-6,
sources-8):

    .info | {release: (.meta.baseline + ".v" + .version), last_updated, profiles: .meta.profiles}

Page: https://www.fedramp.gov/2026/sources/rules/ , "Changes in This Release", "Schema".

- "The dataset records its baseline and two-digit version separately:
  `info.meta.baseline` is `CR26` and `info.version` is the string `33`." — seen twice
  (rules-6 at 04:15:16, rules-7 at 04:16:19).
- "New `info.meta` fields identify the baseline, source, covered profiles, and whether
  the file was generated." — seen once (not confirmed) (rules-6).

So `CR26` + `.v` + `33` gives `CR26.v33`, which is the label in the page heading
(item f). The pages give no rule for how a dated label of the older kind is formed.

## c. What a citation contains

Page: https://www.fedramp.gov/2026/sources/ , "Look Up a Record". The section has four
sentences and one code sample, in this order.

1. "For example, download the minified 20x Class A provider profile linked on Latest
   Rules." — seen twice (sources-2, sources-11).
2. "Confirm the profile metadata and look up the security inbox rule with its ruleset
   and subset metadata." — seen twice (sources-2, sources-11).
3. The code sample (below).
4. "Read the statement, force, audience, conditions, and supporting information
   together." — seen twice (sources-2, sources-11).
5. "In an answer about the provider’s inbox obligation, cite the release printed above,
   rule ID `AFC-CSO-INB`, and path `.FRR.AFC.data.all.CSO["AFC-CSO-INB"]` in the 20x
   Class A file." — seen twice (sources-6 at 04:12:22, sources-8 at 04:13:59).

So the page's example citation has four parts: the release (as printed by the jq
command, i.e. baseline + `.v` + version), the rule ID, the JSON path, and which file
it was read from. A date is not named in the citation sentence; the date the page asks
you to record is `info.last_updated` (item b).

The code sample, as returned (seen twice: sources-6, sources-8; the same characters
both times):

    curl -fsSL https://www.fedramp.gov/2026/sources/latest/fedramp-providers-20x-class-a-rules-min.json -o profile.json
    jq -e '.info | {release: (.meta.baseline + ".v" + .version), last_updated, profiles: .meta.profiles}' profile.json
    jq -e '.FRR.AFC | {status: .info.status, effective: .info.effective,   subset: .info.subsets.CSO, rule: .data.all.CSO["AFC-CSO-INB"]} | select(.rule != null)' profile.json

Caution: the tool received the sample as one run of text and said the line breaks
above are its own reconstruction. The three spaces before `subset:` suggest the page
has a line break there. Do not treat the line layout as the page's.

For narrative pages the citation is the page URL (item e).

## d. Narrative pages against JSON records

Page: https://www.fedramp.gov/2026/sources/ , "Read the Narrative Guidance".

- "Use narrative pages to explain the process and JSON records to establish
  obligations." — seen twice (sources-2, sources-4 at 04:11:26).
- "For example, cite the 20x provider overview when explaining how a provider selects
  its class reference, and the profile record above when stating what that provider
  must do about its inbox." (link on "20x provider overview": `../providers/20x/`,
  which resolves to https://www.fedramp.gov/2026/providers/20x/) — seen twice
  (sources-4, sources-8).
- When they disagree: "If the sources appear to disagree, identify the page and the
  versioned rule and describe the difference." — seen twice (sources-2, sources-4).

The page does not say which side prevails beyond the first sentence above (JSON
records "establish obligations"). It says to report the difference.

## e. What llms.txt and llms-full.txt are for

Page: https://www.fedramp.gov/2026/sources/ , "Read the Narrative Guidance".

- "Use the page index to find a page, or search the full narrative text." ("page index"
  links to https://www.fedramp.gov/2026/llms.txt ; "full narrative text" links to
  https://www.fedramp.gov/2026/llms-full.txt) — seen twice (sources-4, sources-8).
- "Each full-text entry identifies the source file, title, and published page URL." —
  seen twice (sources-2, sources-4).
- "Generated rule-page Markdown links back here for the JSON." — seen twice (sources-2,
  sources-4).

Page: https://www.fedramp.gov/2026/llms.txt , the lines between the blockquote and
"## Pages" (five sentences in two paragraphs; all seen twice: llms-txt-3, llms-txt-4):

- "Follow the [agent guide](sources/#agents) to identify the release and cite a rule."
- "Use the page index below to find guidance, or search the [full narrative
  text](llms-full.txt) and cite the published page URL."
- "Markdown exports of generated rule pages point back to the agent guide for the
  machine-readable records."

So: llms.txt is a page index; llms-full.txt is the narrative text to search; narrative
found through either is cited by the **published page URL**.

About the two files themselves:

- **llms.txt**: first line `# FedRAMP Consolidated Rules for 2026` (seen twice:
  llms-txt-2, llms-txt-3); third line
  `> This site contains FedRAMP's Consolidated Rules for 2026.` (seen once, llms-txt-2);
  last line `- [FedRAMP Trigrams](<https://www.fedramp.gov/2026/trigrams/index.md>)`
  (seen twice: llms-txt-2, llms-txt-4). Headings: the title and `## Pages` only. The
  index entries are links to `.../index.md` copies of each page. The tool counted
  about 296 lines and 289 links (its own estimate) and said the file ends cleanly. The
  tool refused to return the file in full, so I have not seen the whole file; there
  was no truncation notice from the fetch tool (it gave one for llms-full.txt at
  100,000 characters), which suggests the text it read was shorter than that.
- **llms-full.txt**: exists. The fetch tool's own note gives its length as **381,349
  characters** (as converted to text by the tool; not a byte count from the server).
  Only the first 100,000 were read and none of it was saved. Each entry starts with
  `---` and then three lines; the first entry's are `Source: content/advisors/index.md`,
  `Title: Advisory Services`, `URL: https://www.fedramp.gov/2026/advisors/` — seen once
  (not confirmed) (llms-full-1 at 04:13:06).

## f. Downloads on the Latest Rules page

Page: https://www.fedramp.gov/2026/sources/rules/

- Heading: "Latest Consolidated Rules for 2026 (CR26.v33)" — seen twice (rules-2,
  rules-3). **Release label shown: `CR26.v33`.**
- "CR26.v33 was released on 2026-12-03." — seen twice (rules-3 at 04:12:22, rules-5 at
  04:13:59).
- "Providers should update to this release at their earliest convenience and note the
  version of the rules they are following in their Security Decision Record." — seen
  twice (rules-3, rules-5).
- Two tables. "Complete Rules and Definitions" has columns Dataset, Formatted,
  Minified. "Provider Rules by Certification Type and Class" has columns Certification
  type, Class, Formatted, Minified.
- Between the tables: "These JSON files contain machine-generated FedRAMP Rules and
  Practices for cloud service providers based on certification type and class." and
  "Definitions are available separately above." — seen twice (rules-5, rules-6).

All 16 links, each **seen twice** (rules-2 and rules-4, same href, size and token count
both times). The page writes every link as a relative href `../latest/<file>`; the
full URLs below are that href resolved against the page URL. Host for all:
`www.fedramp.gov`. Base: `https://www.fedramp.gov/2026/sources/latest/`. Link text is
"JSON" in the Formatted column and "Minified" in the Minified column.

| Row | What it is | Formatted file (size, tokens) | Minified file (size, tokens) |
| --- | --- | --- | --- |
| Complete Consolidated Rules | complete rules | `fedramp-consolidated-rules.json` (722.8 KiB, ~159k) | `fedramp-consolidated-rules-min.json` (433.8 KiB, ~113k) |
| Definitions Only | definitions | `fedramp-definitions.json` (63.9 KiB, ~14k) | `fedramp-definitions-min.json` (47.7 KiB, ~11k) |
| 20x, Class A | provider profile | `fedramp-providers-20x-class-a-rules.json` (187.5 KiB, ~41k) | `fedramp-providers-20x-class-a-rules-min.json` (117.2 KiB, ~30k) |
| 20x, Class B | provider profile | `fedramp-providers-20x-class-b-rules.json` (316.6 KiB, ~65k) | `fedramp-providers-20x-class-b-rules-min.json` (199.9 KiB, ~48k) |
| 20x, Class C | provider profile | `fedramp-providers-20x-class-c-rules.json` (316.6 KiB, ~65k) | `fedramp-providers-20x-class-c-rules-min.json` (199.9 KiB, ~48k) |
| Rev5, Class B | provider profile | `fedramp-providers-rev5-class-b-rules.json` (308.4 KiB, ~63k) | `fedramp-providers-rev5-class-b-rules-min.json` (190.5 KiB, ~45k) |
| Rev5, Class C | provider profile | `fedramp-providers-rev5-class-c-rules.json` (351.4 KiB, ~74k) | `fedramp-providers-rev5-class-c-rules-min.json` (211.4 KiB, ~52k) |
| Rev5, Class D | provider profile | `fedramp-providers-rev5-class-d-rules.json` (373.2 KiB, ~80k) | `fedramp-providers-rev5-class-d-rules-min.json` (222.1 KiB, ~56k) |

The same list is in `reports/_p13/downloads.json` (local, not in git).

Against the list asked for: complete rules **listed**; 20x Classes A, B, C **listed**;
Rev5 Classes B, C, D **listed**; definitions **listed**. Nothing asked for is missing.

**Not listed on this page** (rules-4, tool reported none): a schema file, an
interpretation guide, a ZIP, a checksum or hash, and any versioned (non-`latest`) copy.
The only pointer to older releases is a sidebar entry under "Previous Rule Versions":
"See FedRAMP/rules releases on GitHub for historical releases." linking to
https://github.com/FedRAMP/rules/releases/ — seen twice (rules-6, rules-7; also
sources-10).

Three cautions:

1. The label `CR26.v33` is in the heading, not in any file name or URL. Every URL is
   under `/latest/` and will serve whatever release is current on the day.
2. One of these URLs appears on the site in absolute form: the Source Data page's
   example uses
   `https://www.fedramp.gov/2026/sources/latest/fedramp-providers-20x-class-a-rules-min.json`
   (seen twice). That supports the resolution of the other fifteen but does not
   prove each one.
3. None of the files was requested during this reading. The seven formatted files were
   downloaded afterwards (see "What the downloads showed" above); the minified ones were not.
   20x Class B and 20x Class C show identical sizes (316.6 KiB and 199.9 KiB); that is
   what both replies returned, not a copying slip.

The Markdown copy of this page, https://www.fedramp.gov/2026/sources/rules/index.md
(the URL that llms.txt lists for "Latest Rules (CR26.v33)"), has **no download tables
and no release notes**. Its one line is "Access the machine-readable FedRAMP rules and
instructions for agents.", linking to https://www.fedramp.gov/2026/sources/#agents —
seen twice (rules-md-1 at 04:10:24, rules-md-2 at 04:15:16). A tool that needs the
download list must read the HTML page, not the Markdown copy.

## g. Anything else addressed to agents, automation or scrapers

On https://www.fedramp.gov/2026/sources/ , "Read the Narrative Guidance":

- "For a branch review, read the Markdown under `content/` at the site revision under
  review alongside the rules revision used for that build." — seen twice (sources-4,
  sources-8).
- "The website source and consolidated rules source track development on `main`."
  (links: https://github.com/FedRAMP/2026/tree/main/content and
  https://github.com/FedRAMP/rules/tree/main) — seen twice (sources-4, sources-8).
- "Use the site download’s metadata to identify the rules served by a particular
  build." — seen twice (sources-2, sources-4).

The page's example fetches a file with plain `curl -fsSL` from the `/latest/` URL and
reads it with `jq -e` (item c). That is the only stated method of retrieval.

Rate limits, request frequency, polling interval, User-Agent, caching, ETag,
robots.txt, crawling, scraping, API or API key, sitemap or feed, checksum or
signature, licence or terms, and anything agents must not do: **tool reported none**
on the sources page (sources-9 at 04:13:59) and on the rules page for rate limits,
polling, User-Agent and caching (rules-5); for llms.txt it was asked only about rate
limits and crawling and reported none (llms-txt-4).

## h. "For humans", and where agents should go

Page: https://www.fedramp.gov/2026/sources/ , heading "Background for Humans" (anchor
`#background-for-humans`). Four sentences.

1. "This site contains narratives that have been written for humans along with a simple
   set of human-readable rules." — the first clause, through "written for humans", seen
   twice (sources-5 at 04:11:26, sources-9); the rest seen once (not confirmed).
2. "It's important for folks to remember that the rules are generated dynamically from
   machine-readable source and that this site is intended only for easy/quick
   reference at the beginning of your FedRAMP journey - once you start taking any
   steps to prepare for a FedRAMP Certification, you should work directly from the
   original machine-readable rules using a GRC engineering approach." — seen twice
   (sources-5, sources-10 at 04:16:19). The page shows "only" in bold.
3. "It is effectively impossible for a human to keep the scope of all applicable
   FedRAMP rules in mind and to track completeness based on this site." — seen twice
   (sources-5, sources-10).
4. "Use the machine-readable rules!" — seen twice (sources-5, sources-10, and others).

This passage is addressed to people ("folks"), not to agents. It does not use the
words "AI" or "agent". The pages send agents to the "AGENTS" section in three places:

- llms.txt: "Follow the [agent guide](sources/#agents) to identify the release and cite
  a rule." — seen twice. Resolves to https://www.fedramp.gov/2026/sources/#agents .
- The Markdown copy of the Latest Rules page: "Access the machine-readable FedRAMP
  rules and instructions for agents." linking to
  https://www.fedramp.gov/2026/sources/#agents — seen twice.
- llms.txt: "Markdown exports of generated rule pages point back to the agent guide for
  the machine-readable records." — seen twice.

There is no text directly under the "AGENTS" heading; it goes straight to "Choose a
rules download" (sources-11, seen once).

## Interpretation guide

The guide the pages point to is on GitHub
(`https://github.com/FedRAMP/rules/blob/main/AGENTS.md#interpret-a-rule`) and was not
fetched. None of the three pages points to an interpretation guide on
`www.fedramp.gov`.

The site navigation has a page "Using the Consolidated Rules" at
https://www.fedramp.gov/2026/rules/ . I fetched it once to see whether it is such a
guide. Its heading is "Using the FedRAMP Consolidated Rules". According to the tool it
does not explain applicability, `varies_by_class` or effective dates for the JSON
files, does not mention agents, and offers no download. The nearest sentences it
returned: "Applicability varies by ruleset, subset, and individual rules." and that
the GitHub repository is "the machine-readable source of truth for these rules". All
of this is seen once (not confirmed) (using-rules-1 at 04:16:19). It is not an
interpretation guide for the JSON.

What the Latest Rules page's release notes say about the same three subjects (they are
change notes, not a guide; rules-6, with the first and third seen twice via rules-7):

- "For process rules, `varies_by_class.<class>.applicable` overrides subset membership:
  true includes the class and false excludes it." — seen twice.
- "An omitted flag inherits subset membership." — seen once (not confirmed).
- "Rules and indicators can now define common content once and override individual
  fields by class in `varies_by_class`." — seen once (not confirmed) in full; its first
  nine words also appear in rules-5.
- "An override replaces the whole field, including a list or object." and "Omitted
  fields inherit the common value." — seen once (not confirmed).
- "Class-specific content can include supporting text, artifacts, schema references,
  control lists, effective dates, and timeframes." — seen once (not confirmed).

---

## Not documented on these pages

- Rate limits, how often to poll, or how to detect a new release.
- A User-Agent to send, caching rules, ETag or Last-Modified.
- robots.txt, crawling or scraping rules; anything agents must not do.
- A checksum, hash or signature for any download.
- A schema file or schema URL on `www.fedramp.gov` (the page says only to "use the
  schema from that release or the matching rules commit").
- Versioned or dated URLs for the JSON files on `www.fedramp.gov`. Where "its versioned
  files" for a historical release live is not stated; the only link is the GitHub
  releases page.
- What the release ZIP contains, its file name, or the host it is served from.
- The meaning of an older, dated release label.
- How applicability, class overrides and effective dates are resolved. The page hands
  that to the GitHub guide, which was not read in this task.
- Which side prevails when a narrative page and a JSON record disagree, beyond "JSON
  records to establish obligations" and "describe the difference".
- A retrieval date as part of a citation. The citation example names release, rule ID,
  path and file; the only date the page asks for is `info.last_updated`.
- A citation format (order, punctuation). Only the parts are named.
- Profiles for assessors, agencies or advisors, for 20x Class D or for Rev5 Class A.
  The page says agencies and other actors use the complete rules.
- A licence or terms of use for the data.
- Whether the `/latest/` files always equal a tagged GitHub release. The page says the
  sources "track development on `main`" and to use "the site download’s metadata to
  identify the rules served by a particular build".
- The exact line layout of the code sample (the tool flattened it).
- The byte size of llms.txt or llms-full.txt. The only figure is the tool's character
  count for llms-full.txt.

## Differences from watch/RULES_REPO_NOTES.md

The existing notes were written from the GitHub repository at tag `CR26.v33`. These
pages are the website. I found **no direct contradiction on a point of fact**. There
are three places where the pages change what the notes conclude, and several
additions.

### Where the pages change a conclusion in the notes

1. **A documented download URL on an allowed host now exists.**
   Notes: "This path is **not documented** by FedRAMP as a consumer URL; it worked for
   both tags." (about `raw.githubusercontent.com/FedRAMP/rules/<tag>/...`), and
   "fedramp.gov has only an unversioned `/2026/sources/` area and no dated URLs."
   Pages: "Start at Latest Rules." and sixteen JSON links under
   `https://www.fedramp.gov/2026/sources/latest/`, with the page's own example
   `curl -fsSL https://www.fedramp.gov/2026/sources/latest/fedramp-providers-20x-class-a-rules-min.json`.
   The notes' second sentence still holds (the area is unversioned). What changes is
   that FedRAMP documents these unversioned URLs as the place for agents to start, for
   the current release only.

2. **The complete file is not the first choice for a provider question.**
   Notes: "**Canonical file:** `fedramp-consolidated-rules.json` at the repository
   root. The README calls it 'the canonical rules dataset'."
   Pages: "Select the provider profile for that type and class." and, for the complete
   file, only when the question is "What applies to an agency or another actor? How do
   rules differ across profiles?".
   Not a contradiction (the complete file may still be canonical), but a tool following
   the pages picks a profile first.

3. **The class list may be wider than the notes say.**
   Notes: "**Class variation:** `varies_by_class`, with lowercase keys `a` to `d` (CTL:
   `b` to `d`)."
   Page (rules, release notes): "The shared class vocabulary now includes G." — seen
   once (not confirmed). Whether `g` can be a `varies_by_class` key is not stated.

### Where both agree (quoted so the match can be checked)

- Release label. Notes: "join `info.meta.baseline` and the two-digit `info.version`
  with `.v`. For example, `"CR26"` and `"33"` identify release `CR26.v33`." Pages:
  "Record the release as `info.meta.baseline` + `.v` + `info.version`, along with
  `info.last_updated`."
- Schema pairing. Notes: "Use the schema shipped with the dataset version you consume."
  Pages: "To validate the consolidated dataset, use the schema from that release or the
  matching rules commit."
- Class overrides. Notes: "Each override replaces the entire field." and "missing
  fields inherit the top-level value." Page: "An override replaces the whole field,
  including a list or object." and "Omitted fields inherit the common value."
- `applicable`. Notes: "true includes the class, false excludes it, omitted inherits
  the subset". Page: "true includes the class and false excludes it." and "An omitted
  flag inherits subset membership."
- Historical releases. Notes: "Download a pinned asset from
  `/releases/download/$VERSION/fedramp-consolidated-rules-$VERSION.zip`". Pages: "For a
  historical release, use its versioned files or release ZIP."
- Path shape. Notes: "`FRR.<process>.data.<bucket>.<subset>.<id>`". Page example:
  `.FRR.AFC.data.all.CSO["AFC-CSO-INB"]`.

### What the pages add that the notes lack

- **Provider profiles and a definitions file as separate downloads**, with file names
  (item f). The notes do not mention them. "Provider profiles omit definitions."
- **A same-release check across files**: "Check that related downloads have the same
  release." The notes pair only data and schema by tag.
- **`info.last_updated` in the release record.** The notes list the field but not that
  it should be recorded with the label.
- **`info.meta.profiles`** (in the jq example) and "New `info.meta` fields identify the
  baseline, source, covered profiles, and whether the file was generated." The notes
  name only `meta.baseline`.
- **`.FRR.<process>.info.status`** (the example reads `.info.status` beside
  `.info.effective` and `.info.subsets.CSO`). The notes mention `current_status` under
  `info.effective` only.
- **Citation parts.** Notes: "Cite the stable ID and JSON path for each finding", for
  example `.FRR.AFC.data.all.FRP["AFC-FRP-VRE"]`, "and to record the release name when
  comparing revisions". Pages: "cite the release printed above, rule ID `AFC-CSO-INB`,
  and path `.FRR.AFC.data.all.CSO["AFC-CSO-INB"]` in the 20x Class A file." The pages
  put the release and the file into every citation, not only when comparing
  revisions, and use a different example rule.
- **How to read a record**: "Read the statement, force, audience, conditions, and
  supporting information together." and "Check the remaining path, timing, and other
  conditions in each record."
- **The narrative rule**: "Use narrative pages to explain the process and JSON records
  to establish obligations." and "If the sources appear to disagree, identify the page
  and the versioned rule and describe the difference." Nothing like it is in the notes.
- **llms.txt and llms-full.txt**, and citing narrative by "the published page URL".
- **The interpretation guide is linked at `main`**, not at a tag:
  `https://github.com/FedRAMP/rules/blob/main/AGENTS.md#interpret-a-rule`. The notes
  read `AGENTS.md` at tag `CR26.v33`. The two can drift apart.
- **Build identity**: "Use the site download’s metadata to identify the rules served by
  a particular build." The notes discuss the moving `2026` Git tag; the pages add that
  the website's own files have to be identified from their metadata.
- **Release date**: "CR26.v33 was released on 2026-12-03." The notes say only that the
  repository "showed two releases on 2026-12-05".
- **Sizes and token counts** for each download (item f).

### What the notes have that these pages do not

Record identifier patterns, the `force` values, the `info.effective` date fields, the
per-record `updated` changelog, record counts, the dated tag `2026.11.02.01`, the
moving `2026` tag, the ZIP URL pattern, the `release-assets.githubusercontent.com`
redirect, and the schema-check results. None of these is on the three pages.

## Download hosts against `watch/feeds.yaml`

`allowed_hosts` in `watch/feeds.yaml`: `www.fedramp.gov`, `fedramp.gov`, `github.com`,
`raw.githubusercontent.com`, `fedramp.github.io`, `www.cyber.gov.au`, `cyber.gov.au`.

- **`www.fedramp.gov`**: host of all 16 downloads on the Latest Rules page, and of
  llms.txt and llms-full.txt. **In `allowed_hosts`.**
- **`github.com`**: host of the links to the interpretation guide, the releases page
  ("release ZIP", "historical releases") and the two source trees. **In
  `allowed_hosts`.** These are pages, not files listed as downloads.
- **No host named on these pages is outside `allowed_hosts`.**
- Not stated on these pages: which host actually serves a release ZIP once the GitHub
  releases page is followed. The existing notes record that it redirects to
  `release-assets.githubusercontent.com`, which is **not in `allowed_hosts`**. That
  comes from the existing notes, not from this reading.
