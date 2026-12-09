# Examples

Every organization here is **fictional**, and every figure is invented
([PERSONAS.md](../PERSONAS.md)). Each folder holds a record you can run and, under
`sample-output/`, the reports version 0.4.0 of the plugin wrote from it on 2026-12-09
(UTC; each report carries its own date). Official sources are quoted as they read
then; run the example yourself and the verdicts may differ.

| Folder | Organization | What it shows | Walkthrough |
| --- | --- | --- | --- |
| [`quickstart/`](quickstart/) | none (placeholders) | The smallest complete record; `/assure --fast` | [Quickstart](../docs/walkthroughs/quickstart.md) |
| [`kestrel/`](kestrel/) | Kestrel Systems | A full `/assure`: build versus buy, switch point, CFO brief | [A full decision check](../docs/walkthroughs/kestrel-full-assure.md) |
| [`fernhill/`](fernhill/) | Fernhill Docs | Inputs left blank: the run stops before any math; FedRAMP rule claims; leveraged services | [Inputs left blank](../docs/walkthroughs/fernhill-missing-inputs.md) |
| [`quarry/`](quarry/) | Quarry Health | A claims-only fact check with the SOC 2, ISO 27001, GDPR and EU AI Act libraries; an *Outdated* and a *Disputed* verdict | [A sales deck's claims](../docs/walkthroughs/quarry-sales-deck.md) |

## What is in a folder

```text
<example>/
  decision.yaml        the decision record
  costs/               cost models the record points at (none for quarry)
  sample-output/       reports from a real run; local paths replaced; fetched pages and
                       the cost engine's saved output left out
```

## Using an example as a template

Copy the folder to a working folder of your own, replace every `EXAMPLE` value, and
check the record, from the plugin folder, with the record's full path:

```bash
uv run python -m schemas.validate decision /full/path/to/your/decision.yaml
```

Leave a value `null` if you do not know it yet. The plugin will say what is missing
and will not fill it in.
