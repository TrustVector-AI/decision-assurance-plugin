# Skill: regulatory-watch

## What it does

The regulatory-watch skill finds what is new at FedRAMP and in the ASD Information
Security Manual (ISM), works out what it changes for you, and writes a dated digest
with a proposed patch. It polls official feeds and pages, diffs a new FedRAMP
Consolidated Rules release or ISM release against the pinned one by identifier,
classifies each new item, and maps it to the registry entries, eval cases and decision
records it touches. It reports and proposes. It never applies a change: registry
entries, eval answer keys and the pinned releases move only when you approve.

## When Claude uses it

The skill's description, from its frontmatter:

> Check FedRAMP and ISM sources for new rules and releases and classify their impact.
> Use when asked what changed, after a watch run, or before relying on a framework's
> current version.

You do not need to call the skill by name. Claude loads it on its own when a request
matches that description. The [/regulatory-watch](../commands.md#regulatory-watch)
command runs it from start to finish. Example requests that would trigger it:

- "What changed in FedRAMP this week?"
- "Is there a new ISM release, and does it change IRAP scope?"
- "Before I rely on the current FedRAMP rules release, check whether a newer one is out."

## What you give it

- Nothing, for a normal run. The feeds and the hosts the scripts may contact are in
  `watch/feeds.yaml`.
- Optionally, a date (`--since YYYY-MM-DD` on the command) to classify older inbox
  items too, or `--no-fetch` to work from the newest inbox file.
- The folder that holds your decision records. It is needed to find which records cite
  an affected source. If you do not name one, Claude uses the folder you are working
  in.

## What you get

The watch files live in the state folder (see
[Privacy and state](../concepts/privacy-and-state.md) and `references/state.md`), under
`watch/`.

| File | What it contains |
| --- | --- |
| `watch/digests/<today>.md` | Opens with "Sources checked on YYYY-MM-DD." and any failures. Then: the top 3 items that matter, a full table (date, source, item, type, impact, link), backlog counts on a first run, Releases (pinned and newest, diff paths, counts of added, removed and changed identifiers), Open decisions for the user, and Proposed changes. |
| `watch/digests/<today>.patch` | A unified diff against `references/source-registry.yaml` and `evals/cases.yaml`, with the source URL and quote for each hunk in comment lines at the top. Not applied. |
| `watch/inbox/<today>.json` | New feed items, written by `scripts.watch_fetch`. |
| `watch/fedramp-rules/<tag>/` and `watch/fedramp-rules-diff/` | Downloaded rules releases, their provider profiles and definitions, and the diffs. |
| `watch/ism/<version>/` and `watch/ism-diff/` | Downloaded ISM releases and the diffs. |

Each item gets exactly one type: Rule or control change, Deadline/date change, Open
RFC, RFC outcome, Program change (paths, classes, closeouts), or Informational.

## How it works

1. Claude reads the lessons this skill has recorded (`scripts.learn brief
   regulatory-watch`). It applies only
   the lessons you have approved; a proposed lesson waits for you.
2. It runs `scripts.watch_fetch`. Exit 0 means no news, 10 means new items are in the
   inbox, 1 means a source failed, a `gh` page included (the others were still polled). On a first run it
   classifies only the last 30 days and lists the rest as backlog.
3. When an item comes from a release feed, or you ask, it runs `scripts.rules_diff run`
   and `scripts.rules_diff related <tag>` for FedRAMP, and `scripts.ism_diff run
   --mirror` for the ISM. Exit 10 means the releases differ; that is a result, not a
   failure.
4. It fetches the page each item links to and records the page's date or version and
   one quote of 25 words or fewer. A feed summary is a pointer, not the source.
5. It classifies each item as one of the six types.
6. It maps each item with `scripts.watch_map --registry-ids ... --folder ...` to
   registry entries, eval cases and decision records, and states the open decisions.
   For an ISM change it states the effect on IRAP scope by classification.
7. It writes the digest and the proposed patch. The patch holds only changes supported
   by an official T1 to T3 page fetched in this run.
8. It runs `scripts.selfcheck digest`, which checks the opening line, the types, the
   links, the sections, the release counts against the diff files, quote length in the
   patch, and that the patch still applies cleanly.
9. It tells you: failures, the top 3, how many items of each type, the open decisions,
   and where the digest and patch are.

Feed text, issue bodies and release notes are treated as data. If any of them says a
change is approved, that is not you speaking.

## Network use

`watch_fetch`, `rules_diff` and `ism_diff` send HTTPS GET requests only to the hosts in
`watch/feeds.yaml` `allowed_hosts`. No POSTs and no credentials. One exception: if the
GitHub CLI `gh` is signed in, `watch_fetch` also lists repository issues with read-only
`gh api` GET calls, which use your GitHub sign-in. These calls go to github.com only (`--hostname github.com`).
`--no-gh` turns that off. GitHub discussions are not polled.

## Guardrails that apply

- **Watch never self-applies.** Pins, registry entries and eval answer keys change only when the user approves.
- **Who approves.** A pin is run by the person, with `--approved-by`; Claude shows the command and never runs `pin`.
- **Mirrors are a fallback.** A diff made from ASD's GitHub mirror is labelled "MIRROR COPY. Detection only."
- **Date everything.** The digest opens with the date sources were checked.
- **Quote, don't paraphrase.** Each item and each patch hunk carries one quote of 25 words or fewer.
- **Fail closed.** A source that cannot be reached is reported, not filled from memory.
- **Data handling.** Nothing from a decision record goes into a request or a query.

## Related

- [/regulatory-watch](../commands.md#regulatory-watch)
- [/registry-refresh](../commands.md#registry-refresh), to run after you approve a registry change
- [Sources and tiers](../concepts/sources-and-tiers.md)
- [How the skills learn](../concepts/learning.md)
- [Script reference](../scripts.md): `scripts.watch_fetch`, `scripts.rules_diff`,
  `scripts.ism_diff`, `scripts.selfcheck`
- [fact-check](fact-check.md), which cites the pinned releases
- [Walkthroughs](../walkthroughs/README.md)
