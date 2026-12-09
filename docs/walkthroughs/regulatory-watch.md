# Walkthrough: regulatory watch

**Shows:** finding out what changed in FedRAMP and the Australian ISM, and what the
change touches, without the plugin changing anything by itself.

## Why

A fact check is only as current as the sources it reads. FedRAMP publishes its
Consolidated Rules as versioned releases; ASD publishes the ISM as versioned OSCAL
catalogs. A new release can change what a rule or a control says. The watch tells you
when that happens and what it affects.

## 1. Fetch the news

```text
/decision-assurance:regulatory-watch
```

or, from the plugin folder, the fetcher on its own:

```bash
python3 -m scripts.watch_fetch --no-gh
```

The fetcher polls the feeds and pages in `watch/feeds.yaml` by HTTPS GET, only on the
hosts listed there, and writes new items to `watch/inbox/` in your state folder. The
first run lists everything as new. For example, on 2026-12-08:

```text
[fedramp-rules-releases] 2026-12-03T13:25:43Z  CR26.v33
[fedramp-rules-releases] 2026-11-05T16:32:58Z  2026.11.02.01
[asd-ism-oscal-releases] 2026-09-03T23:51:36Z  v2026.09.4
[asd-ism-oscal-releases] 2026-06-18T09:23:52Z  v2026.06.18
```

Later runs list only what appeared since. Exit code 0 means no news, 10 means news.

`--no-gh` leaves out the optional step that lists issues on FedRAMP's public
repositories through the GitHub CLI.

## 2. Read the digest

The command (or the regulatory-watch skill, when you ask "what changed in FedRAMP?")
then:

1. classifies each item as exactly one of six types: Rule or control change,
   Deadline/date change, Open RFC, RFC outcome, Program change, or Informational;
2. for a new release, **diffs it against the release you have pinned**, rule by rule
   or control by control: added, removed, changed;
3. maps each change to what it touches: registry entries, eval answer keys, and your
   past decisions whose claims cited the changed rule;
4. writes a dated digest and a **proposed patch** under `watch/digests/` in your state
   folder.

## 3. Decide

Nothing is applied. The digest ends with **Open decisions for the user**, such as:

- pin the new release, so fact checks cite it from now on;
- accept a changed registry entry;
- re-run a past decision's fact check, because a rule it cited changed.

Pinning is done by a person, by name:

```bash
python3 -m scripts.rules_diff pin <release> --approved-by "<your name>"
python3 -m scripts.ism_diff pin <release> --approved-by "<your name>"
```

Replace `<your name>` with your own name. A placeholder, "the user" or the name of an
assistant or a tool is refused. A new install has nothing pinned;
until you pin a release, FedRAMP rule verdicts rest on the release fedramp.gov serves
that day and wait for your confirmation.

## 4. Optional: run it every day

`watch/launchd/` holds a macOS launchd template that runs the fetcher once a day. Its
README shows how to fill in the plugin folder and load it. Loading it is your choice;
the fetcher only gathers news, and reading it is still the command above. The
filled-in job points into the plugin folder, so fill it in again after an update of
an installed copy.

## Related

- [regulatory-watch skill](../skills/regulatory-watch.md)
- [Sources and tiers](../concepts/sources-and-tiers.md#machine-readable-records-come-first)
- [Privacy and state](../concepts/privacy-and-state.md)
