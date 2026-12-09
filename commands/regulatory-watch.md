---
description: Check FedRAMP and ASD ISM sources for news, diff any new rules or ISM release against the pinned one, and write a dated digest with a proposed patch. Never applies a change.
argument-hint: "[--no-fetch] [--since YYYY-MM-DD]"
---

# /regulatory-watch

Arguments: `$ARGUMENTS`

Run the `regulatory-watch` skill from start to finish.

- With no arguments: fetch the feeds now, check for a new FedRAMP rules release and a
  new ISM release, classify what is new, and write `watch/digests/<today>.md` and
  `watch/digests/<today>.patch` in the state folder (`references/state.md`).
- `--no-fetch`: skip the fetch and work from the newest file in `watch/inbox/` (for
  example after the daily scheduled run has already found news).
- `--since YYYY-MM-DD`: also classify items in the inbox published on or after that
  date, not only today's.

Rules that do not bend:

- The only requests the scripts make are HTTPS GETs to the hosts in
  `watch/feeds.yaml` `allowed_hosts` (and, when `gh` is signed in and `--no-gh` is
  not given, read-only `gh api` GETs that list issues on FedRAMP's repositories
  with the user's GitHub sign-in. These calls go to github.com only (`--hostname github.com`).)
  Pages are read with WebFetch on official domains. Nothing from a decision record goes into a request or a query.
- The digest and the patch are proposals. Do not apply the patch, do not edit
  `references/source-registry.yaml` or `evals/cases.yaml`, and do not run
  `rules_diff pin` or `ism_diff pin`. The user decides each of those, and runs the
  pin command themselves. In a scheduled or unattended run nothing waits for an
  answer: the digest and the patch are the result.
- If a source cannot be reached, say which and how it failed. Do not fill the gap
  from memory. A diff made from the ISM mirror is labelled as the mirror's.

Finish by telling the user: any failures; the three items that matter most; the open
decisions that are theirs; and the paths of the digest and the patch.

The daily fetch can run on its own through launchd; see `watch/launchd/README.md`.
That job only fetches. Classifying and writing the digest happen here.
