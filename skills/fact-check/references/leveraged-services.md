# Leveraged services and FedRAMP terminology

Two checks the Fact Checker runs when a decision is about building on someone else's
authorized services. Both follow the skill's rules: nothing from memory, a page
fetched in this run, a quote of 25 words or fewer, and Unverifiable when a fetch fails.

## 1. Leveraged services

A leveraged service is a cloud service the offering depends on: a model service, a
data platform, compute, storage. The record lists them under `leveraged_services`
(service, provider, region, models, role), and a claim can also be typed
`leveraged_service`. `uv run python -m schemas.intake <record> --claims` gives one
claim per entry with ids `LS1`, `LS2`, ... in the record's order.

The question for each one: **does a FedRAMP Marketplace listing, read in this run,
cover this service in the region and the role the record uses it in?**

### Steps

1. **Look the service up in the FedRAMP Marketplace**, registry id
   `fedramp-marketplace`. Fetch its `url` and `other_urls`; ask for the listing for
   the provider and service by name, verbatim. Save what came back to
   `<fetched folder>/fedramp-marketplace.txt` (every listing in the one file, each
   under a line `--- <url> ---`).
   - The Marketplace is the primary source. Read the registry entry's `notes` first:
     they say how the Marketplace could be read on the day it was last verified.
   - Search queries name the provider and the public service only. Nothing else from
     the record goes into a query. This is the one exception the "Data handling"
     guardrail names: the public names of providers and services the record lists.
2. **Record what the listing says**, in the listing's own words, in the verdict's
   `leveraged_service` block:

   | Field | What goes in it |
   | --- | --- |
   | `listing_found` | `true` a listing was read; `false` the Marketplace was read and has none under this name; `null` the Marketplace could not be read |
   | `listing_url`, `listing_name` | the listing's address and the offering's name as listed |
   | `certification_type` | `Rev5` or `20x` |
   | `certification_class` | the class or impact level, as listed |
   | `path` | Program or Agency, as listed |
   | `status` | the listing's status, as listed |
   | `region_in_scope` | `yes`, `no`, `not stated in the listing`, `not checked`, or `region unspecified; cannot confirm scope` |
   | `role_in_scope` | `yes`, `no`, `not stated in the listing` or `not checked` |
   | `secondary_sources` | the provider's own pages you read, each with what it supports |

   Leave a field `null` when the listing does not state it. Do not infer a class from
   a provider's reputation or a path from its size.
   `listing_url` must be an address on fedramp.gov. The quote is the listing's own
   words (for example its status as the Marketplace shows it), at least two words and
   12 characters.
3. **Region.** When the record's `region` is `TBD`, empty or missing, set
   `region_in_scope` to `region unspecified; cannot confirm scope` and write those
   words in the rationale. Do not choose a region for the user. A listing can be for one
   cloud region group and not another (a commercial region and a government region
   are often separate listings), so the region decides which listing applies.
4. **Role.** Compare the role the record gives (model inference, data warehouse,
   compute, ...) with the services the listing names. A listing for a provider's
   platform does not show that every service on the platform is covered.
5. **The provider's own page is secondary.** A provider's compliance or
   services-in-scope page can add detail the listing lacks, such as which models or
   regions are covered. Record it under `secondary_sources`. It cannot make
   `listing_found` true, cannot turn a scope answer into `yes`, and cannot carry the
   verdict.
6. **A service the provider runs itself** (provider `self`, or software the offering
   hosts inside its own boundary) has no listing to find. Look it up all the same, so
   the answer is on the record: `listing_found: false`, and say in the rationale that
   it sits inside the offering's own boundary and is assessed there.

### Verdict

| What was found | Verdict |
| --- | --- |
| Listing read; covers the record's region and role | Supported |
| Listing read; region `TBD`, or region or role not stated in the listing | Partially supported, `needs user confirmation` |
| Listing read; says the region or the role is not covered | Contradicted |
| No listing under this name, or the Marketplace could not be read | Unverifiable |

A listing that was not found is not a quote, so it cannot carry Contradicted: the
verdict is Unverifiable and the rationale says what was searched. An evidence verdict
cites `fedramp-marketplace` as its `source_id`, with the listing's URL and a quote
from the listing.

`summary.md` lists every leveraged service whose scope is not confirmed. A service's
scope counts as confirmed there only when its verdict is Supported.

## 2. Is this term FedRAMP's?

A decision record can use a phrase that reads like an official FedRAMP term and is
not one. Before judging a claim that leans on such a phrase, look it up:

```
cd "${CLAUDE_PLUGIN_ROOT}" && python3 -m scripts.rules_diff term "<the phrase>" --save <fetched folder>
```

It downloads the complete rules and the definitions file from fedramp.gov, checks
that they are one release, and prints:

- `is_defined`, and `defined`: the definition whose term or listed alternative is the
  phrase, with its identifier and JSON path;
- `is_used_in_the_rules`, and `used_in`: rules whose words contain the phrase as written;
- `closest`: the defined terms nearest to the phrase, best first, each with its
  identifier, JSON path and definition;
- `pin_status` and `notes`: whether a rules release is pinned. With no pin, copy the
  note into the rationale. With a pin on another release the lookup is not usable:
  report that and stop; the user reviews a new release before it is cited.

It saves `fedramp-terms-<phrase>.json` and `.txt`. The `.txt` holds FedRAMP's words
and is the `fetch_file` to quote from.

### Using the result

- **Defined**: use the definition from this release, not the everyday sense.
- **Used but not defined**: say so; quote the rule that uses it.
- **Neither**: the phrase is not FedRAMP's term. That alone does not decide the
  verdict: a faithful paraphrase of rule text can be Supported. Put the rule id and the
  rule's own words in `paraphrase_of` (the self-check finds them in the saved record)
  and set check_status to "needs user confirmation": whether the rule supports the claim
  is a judgment. Judge the claim's meaning and scope against the rules: a claim broader
  than what the rules cover is Partially supported, and the rationale gives the
  narrower sentence the rules do support. In the rationale, name the release and give the closest defined terms with
  their identifiers, and say which rules cover the subject if you found them
  (`rules_diff find "<the subject in plain words>"`, then `lookup`). `closest` is
  ranked by shared words and spelling: it shows where to look and is not a statement
  that the terms mean the same thing. Do not supply a meaning for the phrase.
- Add one entry to the verdict's `terminology` list for each phrase you looked up:
  `phrase`, `release`, `is_defined`, `used_in_rules`, `defined` or `closest` (copied
  from the saved lookup). The self-check compares it with the saved file.
- If the lookup is not usable (a fetch failed, mixed releases), leave `terminology`
  empty and say in the rationale that the term could not be checked.
