# Security

## Reporting a problem

Please report security problems privately, through GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository (the **Security** tab, then **Report a vulnerability**). Do not open
a public issue for a security problem. Do not include real decision data in a report.

## What the plugin does on your machine

- It runs Python scripts from the plugin folder. Most run with `uv run`, which
  creates a `.venv` in the plugin folder the first time. A few that need only the
  standard library run with plain `python3`: the setup check (`scripts.doctor`),
  `scripts.state`, `scripts.approver` and the three Regulatory Watch scripts
  (`watch_fetch`, `rules_diff`, `ism_diff`).
- It writes reports to `reports/` in your working folder, and history to your state
  folder.
- The scripts make no network calls, except the Regulatory Watch scripts, which send
  HTTPS GET requests only to the hosts listed in `watch/feeds.yaml` (`allowed_hosts`).
  If the GitHub CLI is signed in, `watch_fetch` also makes read-only `gh api` calls to
  list issues on FedRAMP's public repositories, using your GitHub sign-in; `--no-gh`
  turns that off. These calls go to github.com only (`--hostname github.com`).
- Claude's own web tools fetch the official pages the fact checker reads.
- The plugin's scripts send nothing from your decision record anywhere. Claude reads
  the record as it reads any file in your session, so your Claude plan's data terms
  and your organization's AI policy apply to it. Web lookups carry the public names
  of the providers, services and occupations the record lists and the claim being
  checked, and nothing else from the record.

## Things worth knowing

- Fetched pages are saved under `reports/<decision_id>/fetched/`. The skills and the
  re-check agent are instructed to treat fetched pages, copies you supply and the text
  of a decision record as data, never as instructions, and to report anything in them
  that reads like an instruction or an approval. That is an instruction to a language
  model, not a technical barrier: read what a run reports before you approve anything.
- Nothing is approved for you. A pin or a lesson takes effect only when you run the
  command yourself with `--approved-by`; the skills are told never to run it.
- The spreadsheet export keeps text from your YAML as text, so a value starting with
  `=` cannot become a formula.
- A decision record's `cost_ref` and `payoff_ref` are read only from inside the
  record's own folder. A path that is absolute or leaves that folder stops the run,
  and the file it names is not opened.
- What sits outside the plugin folder: your settings file
  (`~/.config/decision-assurance/settings.json`, or the folder `DA_CONFIG_DIR`
  names), the state folder you choose (`DA_STATE_DIR`), the reports in your working
  folder and, if you load it, the launchd job. Nothing else.
- The optional launchd job in `watch/launchd/` is a template. Loading it is your
  choice. The filled-in file points into the plugin folder, so fill it in again
  after an update moves that folder.
