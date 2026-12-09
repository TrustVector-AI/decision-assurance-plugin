# FedRAMP rules repository: what the sources say

Read on 2026-12-05. Sources, all at tag `CR26.v33` of `github.com/FedRAMP/rules`:
`README.md`, `AGENTS.md`, `tools/release/README.md`, the two release pages, and the
dataset and schema files themselves for `CR26.v33` and `2026.11.02.01`. The README,
agent guide and release guide were first read through WebFetch and then downloaded
from `raw.githubusercontent.com` so the quotes below are from the files' own text.
Where a point is not in those sources, this file says "not documented".

## Canonical file and schema

- **Canonical file:** `fedramp-consolidated-rules.json` at the repository root. The
  README calls it "the canonical rules dataset".
- **Schema:** `schemas/fedramp-consolidated-rules.schema.json`, JSON Schema draft
  2020-12. The README: "Use the schema shipped with the dataset version you consume."
- The data file does not name its schema (no `$schema` key). Pairing is by taking both
  from the same tag.
- The agent guide: "parse the JSON and validate it against the matching consolidated
  schema before relying on automated results. If validation fails or cannot run,
  identify the limitation."
- The README also says schema validity "alone does not prove source agreement or
  compliance": applicability resolution and CTL agreement need their own checks.

## Sections

| Section | Path to a record | Identifier pattern (from the schema) | Statement field |
| --- | --- | --- | --- |
| `info` | `info` | n/a | release metadata (`version`, `last_updated`, `meta.baseline`) |
| `FRD` definitions | `FRD.data.<bucket>.<id>` | `FRD-XXX` | `definition`, with `term` and `alts` |
| `FRR` rules | `FRR.<process>.data.<bucket>.<subset>.<id>` | `XXX-XXX-XXX` | `statement`, `following_information` |
| `KSI` indicators | `KSI.<theme>.indicators.<id>` | `KSI-XXX-XXX` | `statement` |
| `CTL` controls | `CTL.<family>.<id>` | `AC-02`, `AC-02-01` | `guidance`; the README calls CTL "an optional schema section" |

- Buckets are `all`, `20x` and `rev5`.
- `force` is one of MUST, MUST NOT, SHOULD, SHOULD NOT, MAY.
- **Class variation:** `varies_by_class`, with lowercase keys `a` to `d` (CTL: `b` to
  `d`). The README: "A class entry replaces only the fields it contains; missing
  fields inherit the top-level value." and "Each override replaces the entire field."
- **Applicability:** `FRR.<process>.info.subsets.<subset>.applicability` holds
  `types`, `paths`, `classes` and `affects`; a framework bucket can declare its own
  subsets under `info.20x` or `info.rev5`. A class entry may carry `applicable`
  (true includes the class, false excludes it, omitted inherits the subset).
- **Effective dates:** `info.effective` on a process (or `info.20x.effective` and
  `info.rev5.effective`), with `is`, `current_status`, and `date.obtain`,
  `date.maintain`, `date.optional_adoption`, `date.grace.default`,
  `date.grace.until_next_assessment`.
- **Per-record changelog:** `updated`, a list of `{date, comment}`. The README warns
  that "Historical `updated` comments may still mention former field names; those
  comments are not the current contract."
- **Citing:** the agent guide says "Cite the stable ID and JSON path for each
  finding", for example `.FRR.AFC.data.all.FRP["AFC-FRP-VRE"]`, and to record the
  release name when comparing revisions.

Counted in the downloaded files: `CR26.v33` has 81 definitions, 243 rules, 46
indicators and 409 controls; `2026.11.02.01` has 81, 245, 46 and 79.

## Release tags

- **Current format:** the README: "join `info.meta.baseline` and the two-digit
  `info.version` with `.v`. For example, `"CR26"` and `"33"` identify release
  `CR26.v33`."
- **Dated format:** one earlier release is tagged `2026.11.02.01`. The release guide
  says only that "Historical dated versions retain their original tags, filenames,
  and date checks." What the four parts mean is **not documented**; there is one
  example.
- **Moving tag:** "The `2026` Git tag follows the newest published release." It is
  not a release of its own. Both Atom feeds list it, sometimes first, and the feeds
  are not in date order. `rules_diff.py` ignores any tag that is not `CRnn.vnn` or
  `nnnn.nn.nn.nn` and picks the highest version (a `CRnn.vnn` tag ranks above every dated tag); the tag is
  read from the entry's link and id, never from its title or timestamp.
- The repository showed two releases on 2026-12-05. Where releases before
  `2026.11.02.01` live is not documented.

## Download URL

- **Documented:** the release guide: "Download a pinned asset from
  `/releases/download/$VERSION/fedramp-consolidated-rules-$VERSION.zip`", and
  "Find the latest release at `/releases/latest`".
- **Not permanent in the strict sense:** the same guide says a forced replacement
  "changes the bytes consumers receive at a pinned URL."
- **What the script does instead, and why:** the documented ZIP URL redirects to
  `release-assets.githubusercontent.com`, which is not in `allowed_hosts`. So
  `rules_diff.py` reads the two files at the release's Git tag:
  `https://raw.githubusercontent.com/FedRAMP/rules/<tag>/fedramp-consolidated-rules.json`
  and `.../<tag>/schemas/fedramp-consolidated-rules.schema.json`. This path is **not
  documented** by FedRAMP as a consumer URL; it worked for both tags. The agent guide
  says "To reproduce a published release, use the rules and schema from its release
  ZIP", so the ZIP is the stricter source. Adding the asset host to `allowed_hosts`
  is the user's decision.
- Because a tag can be moved, the script records the sha256 of what it downloaded,
  and `fetch --refresh` reports if the same tag later serves different bytes.
- fedramp.gov has only an unversioned `/2026/sources/` area and no dated URLs.

## Diff hazards

- The schema changed between `2026.11.02.01` and `CR26.v33` (the two schema files
  have different hashes). Per-class wording moved out of statements into
  `varies_by_class`, and `CTL` grew from 79 to 409 entries. Many differences between
  those two releases are restructuring. The `updated` comment beside each change is
  FedRAMP's own description of it.
- The README says the current schema rejects `force_by_class` and rule-level
  `applicability`; older data may use them.

## Checks this project can and cannot make

`scripts/mini_jsonschema.py` checks each release against its own schema and names any
schema keyword it does not enforce. For `CR26.v33` that is `format`; for
`2026.11.02.01` it is `format`, `dependentRequired` and `dependentSchemas`. Both
releases passed every keyword that is enforced.

See also `watch/FEDRAMP_AGENT_GUIDE_NOTES.md` (read 2026-12-06): what fedramp.gov tells agents to do with these
files, the provider profiles and definitions file it publishes, and where that reading differs from this one.
