# Documentation

New here? Read [Getting started](getting-started.md), then pick a
[walkthrough](walkthroughs/README.md) close to your own work.

## Guides

- [Getting started](getting-started.md): install, setup, your first run, where your
  settings and history live.
- [Walkthroughs](walkthroughs/README.md): four worked examples with the output they
  produced, and the Regulatory Watch.
- [Add-on libraries](libraries.md): SOC 2, ISO, privacy law, the EU AI Act, DORA and
  others; copies you supply; your own libraries.
- [FAQ](faq.md).

## Skills

Skills are what Claude loads on its own when a task matches. Each page says when that
happens, what it needs, and what it writes.

| Skill | Use it to |
| --- | --- |
| [fact-check](skills/fact-check.md) | Check compliance claims against official sources fetched live |
| [cost-roi-verify](skills/cost-roi-verify.md) | Check a compliance budget, ROI or staffing estimate |
| [decision-tree](skills/decision-tree.md) | Compare options by expected value, value of information and switch points |
| [regulatory-watch](skills/regulatory-watch.md) | Find out what changed in FedRAMP or the ISM, and what it affects |

## Commands

[Commands](commands.md) run only when you type them: `/assure`, `/setup`,
`/registry-refresh`, `/regulatory-watch`, `/learn-review`. Each is typed with the
plugin's prefix, for example `/decision-assurance:assure`.

## Concepts

| Page | Explains |
| --- | --- |
| [Sources and tiers](concepts/sources-and-tiers.md) | Which sources can support a claim, and why a vendor page never can on its own |
| [Verdicts](concepts/verdicts.md) | Supported, Partially supported, Contradicted, Outdated, Disputed, Unverifiable |
| [Decision records](concepts/decision-records.md) | The YAML file you write: options, claims, uncertainties, assumptions, gates |
| [Cost models](concepts/cost-models.md) | Cost lines, anchors, revenue, risks and scenarios |
| [Learning](concepts/learning.md) | How the plugin checks itself and learns from your corrections |
| [Privacy and state](concepts/privacy-and-state.md) | What is fetched, what a web lookup carries, what Claude reads, and where your data is kept |

## Reference

- [Scripts](scripts.md): the command-line tools behind the skills.
- [Full reference](reference.md): every field, rule and guardrail in one page.
- [Source registry format](../references/REGISTRY_FORMAT.md) and
  [state folder](../references/state.md).
