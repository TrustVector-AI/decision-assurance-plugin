# Walkthroughs

Each walkthrough follows one fictional organization ([PERSONAS.md](../../PERSONAS.md))
through a real run of the plugin; the fifth shows the Regulatory Watch. The output
shown was written by version 0.4.0 of the plugin on 2026-12-09 (UTC; each report
carries its own "Sources checked on" date), from an install with no lessons and
nothing pinned, and is kept beside each example under `sample-output/`. Only local
file paths were replaced.

Official sources change. Run the examples yourself and you may get different
verdicts; that is the plugin working.

| Walkthrough | You will see |
| --- | --- |
| [Quickstart](quickstart.md) | The smallest complete record, `/assure --fast`, and each report file |
| [Kestrel: a full decision check](kestrel-full-assure.md) | Fact check, cost and ROI check, expected value, switch point, the question worth asking first, CFO brief |
| [Fernhill: inputs left blank](fernhill-missing-inputs.md) | The run stopping before any math, FedRAMP rule claims checked against rule records, leveraged services |
| [Quarry: a sales deck's claims](quarry-sales-deck.md) | Plain-words request, add-on libraries, an *Outdated* claim, a *Disputed* claim, paid standards |
| [Regulatory watch](regulatory-watch.md) | Finding new FedRAMP and ISM releases, and what they affect |

## Running them yourself

```bash
cp -R /path/to/plugin/examples/quarry ~/work/quarry && cd ~/work/quarry
claude
```

Then follow the walkthrough. Start Claude Code in a working folder of your own, not in
the plugin folder: reports are written to `reports/` where you start.
