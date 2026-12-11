# Decision Assurance

A Claude Code plugin that checks a GRC or compliance decision before it goes to
leadership. You write down the decision, its claims, its costs and its assumptions.
The plugin:

- **fact-checks every claim** against an official source fetched during the run, and
  returns a dated verdict with a short quote;
- **verifies the cost and ROI**: every number must trace to a published rate, a
  written quote, or an assumption with a named owner;
- **evaluates the options**: expected value, what each open question is worth
  answering, and the probability at which the best option changes;
- **watches FedRAMP and the Australian ISM** for new rules and releases, and says
  which decisions each change touches.

It never supplies a number or a fact from memory. A claim it cannot check is
*Unverifiable*, a cost without a source is *Unanchored*, and a judgment stays an
*assumption* with an owner.

> **Status:** early release (0.4.4). Free and open source under the [MIT licence](LICENSE).
> It is a checking aid, not legal, audit or financial advice.

The tool can be wrong. A *Supported* verdict means the quoted source said so on the
date shown, not that a requirement has been met. Every verdict carries its quote, link
and date so that you can check it.

## What it covers

| Area | Sources |
| --- | --- |
| Built in | FedRAMP (Consolidated Rules, 20x and Rev5, Marketplace, notices), NIST, OMB, DoD/CMMC, ASD ISM and IRAP, EU GDPR and NIS2, GAO cost guides |
| Add-on libraries (off until you turn them on) | SOC 2 and the Trust Services Criteria, ISO 9001, ISO/IEC 27001, 27701 and 42001, UK and Swiss data protection, EU AI Act, DORA, AIUC-1, Singapore MTCS |

Standards that are sold (ISO, parts of AICPA) are never downloaded: you supply your
own licensed copy, and verdicts that rest on it wait for your confirmation. See
[Add-on libraries](docs/libraries.md).

## Quick start

Requirements: [Claude Code](https://claude.com/claude-code), Python 3.13 and
[`uv`](https://docs.astral.sh/uv/).

```text
/plugin marketplace add TrustVector-AI/decision-assurance-plugin
/plugin install decision-assurance@decision-assurance
```

Restart Claude Code and run `/decision-assurance:setup`. It checks your machine, asks
what to call you, and offers the add-on libraries. There is no separate install step
for Python: the first command that needs it runs `uv run`, which creates the
environment, so `uv` must be installed. Then try the smallest example (the examples
are in the plugin folder; `claude plugin list --json` shows its `installPath`):

```text
/decision-assurance:assure /full/path/to/examples/quickstart/decision.yaml --fast
```

Reports are written to `reports/<decision_id>/` in the folder you started Claude Code
in. [Getting started](docs/getting-started.md) has the details, including where your
own settings and history are kept.

## How you use it

- **Ask in plain words.** The skills load on their own when a task matches: "Is this
  SOC 2 claim in our proposal right?", "Check this FedRAMP budget", "Which of these
  two options should we pick?". Claude also reaches for the fact checker before it
  states a compliance requirement or deadline as fact.
- **Run the whole check** on a decision record with `/decision-assurance:assure`. You
  get a one-page summary and a CFO brief, with every claim, cost and assumption
  traced.
- **Keep watch** with `/decision-assurance:regulatory-watch`, which reports new
  FedRAMP notices, rules releases and ISM releases as a proposed change for you to
  approve.

## Documentation

| Start here | |
| --- | --- |
| [Getting started](docs/getting-started.md) | Install, setup, your first run |
| [Walkthroughs](docs/walkthroughs/README.md) | Four worked examples with their sample output, and the Regulatory Watch |
| [Example records](examples/README.md) | Fictional companies and their sample reports |

| Reference | |
| --- | --- |
| [Skills](docs/README.md#skills) | fact-check, cost-roi-verify, decision-tree, regulatory-watch |
| [Commands](docs/commands.md) | `/assure`, `/setup`, `/registry-refresh`, `/regulatory-watch`, `/learn-review` |
| [Concepts](docs/README.md#concepts) | Sources and tiers, verdicts, decision records, cost models, learning, privacy |
| [Add-on libraries](docs/libraries.md) | Other frameworks, and copies you supply |
| [Scripts](docs/scripts.md) | The command-line tools behind the skills |
| [Full reference](docs/reference.md) | Every field, rule and guardrail in one page |
| [FAQ](docs/faq.md) | Common questions |
| [For bots and agents](robots.md) | How an AI agent installs and uses the plugin |

## What it will not do

- Give a verdict from memory. No fetched page, no verdict.
- Treat a vendor blog, a sales deck or a list price as evidence for a requirement or
  a cost.
- Estimate a vendor's price, a team size or a schedule for you.
- Change a pinned source, a lesson or an answer key without your approval.
- Upload your decision record. The plugin's scripts send none of it anywhere, and
  reports stay in your working folder. Claude reads the record as it reads any file
  in your session, so your Claude plan's data terms and your organization's AI
  policy apply. Web lookups carry the public names of the providers, services and
  occupations you list and the claim being checked, and nothing else. See
  [Privacy and state](docs/concepts/privacy-and-state.md).

## Contributing

Issues and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Report a
security problem as [SECURITY.md](SECURITY.md) describes. Every organization in the
examples is fictional ([PERSONAS.md](PERSONAS.md)).
