# Fictional organizations used in the examples

Every company, person, plan, figure and quote attributed to a company in this
repository is **invented**. The examples exist to show what the plugin does with a
realistic record. They are not advice, they describe no real organization, and the
figures in them are not benchmarks.

Real things do appear, on purpose:

- **Official sources** (fedramp.gov, the FedRAMP Consolidated Rules, the GAO Cost
  Estimating Guide, legislation.gov.uk, the ICO, EUR-Lex, AICPA and ISO pages). The
  sample reports quote them as they read on the day of the run, with the date.
- **Public product and cloud-service names** in the Fernhill record (for example
  Amazon S3 or Okta). They are there to show the FedRAMP Marketplace check;
  their status in the sample output is what the Marketplace showed on the run date and
  may have changed since.

| Example | Organization | Shows |
| --- | --- | --- |
| [`examples/quickstart/`](examples/quickstart/) | none (placeholders) | The smallest complete record: two options, two cost models, two claims |
| [`examples/kestrel/`](examples/kestrel/) | Kestrel Systems | A full `/assure` run: fact check, cost and ROI check, decision tree, CFO brief |
| [`examples/fernhill/`](examples/fernhill/) | Fernhill Docs | A record with its inputs left blank: the run stops before any math and says what is missing |
| [`examples/quarry/`](examples/quarry/) | Quarry Health | A fact check of a sales deck's SOC 2, ISO 27001, UK GDPR and EU AI Act claims, using the add-on libraries |

## Kestrel Systems

A fictional infrastructure-software company of about 300 people that sells to US
state agencies and wants a first federal customer. Its leadership must decide whether
to stand up an authorized federal environment before any agency has committed, and if
so whether to build it, buy hardened images, or use a third-party authorization
platform. Every name, probability and price in its record is a placeholder marked
EXAMPLE, including the vendor names.

## Fernhill Docs

A fictional document-workflow SaaS company of about 120 people. Its product routes
documents through review and signing steps, and reads scanned pages with a text
extraction service. A federal records office has asked about FedRAMP. The Head of
Security must choose between putting the whole product through FedRAMP 20x and
certifying a smaller federal edition that leaves out text extraction and e-signature.
The record names the cloud services the product is built on, but every cost,
probability and assumption value is left blank (`null`), because nobody at Fernhill
has supplied them yet. That is the point of the example: the plugin will not guess
them.

## Quarry Health

A fictional health-data analytics company of about 60 people, selling to clinics in
the UK and the EU. Its sales deck makes six compliance statements about SOC 2, ISO/IEC
27001, the UK GDPR and the EU AI Act. Some are right, and some are wrong on purpose.
The Head of Compliance wants each one checked before the deck goes out.

## Rules for writing an example

If you add an example (see [CONTRIBUTING.md](CONTRIBUTING.md)):

- Invent the organization, add it to this file, and mark the record `EXAMPLE` in its
  header comment and its `question`.
- Never base an example on a real engagement, client, deal or person, even with the
  names changed.
- Do not make up a quote and attribute it to a real organization. Claims in a record
  are the fictional company's own statements; only the plugin's sample reports quote
  official sources, and only from a page fetched in the run.
