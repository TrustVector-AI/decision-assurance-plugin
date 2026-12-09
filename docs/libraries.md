# Add-on libraries

The built-in registry covers FedRAMP, NIST, OMB, DoD, ASD ISM and IRAP, the EU GDPR
and NIS2, and the GAO cost guides. Add-on libraries add official sources for other
frameworks. All are **off** until you turn them on, so the fact checker never answers
a question about a framework you have not chosen. With a library off, a claim about
its framework is *Unverifiable*.

## The libraries

| Library | Covers | What you may need to supply |
| --- | --- | --- |
| `soc2` | SOC 2 and the five Trust Services Criteria (AICPA), with the proposed 2027 criteria | The Trust Services Criteria PDF (free AICPA account) and the SOC 2 guide (sold) |
| `iso-9001` | ISO 9001 | Your licensed copy |
| `iso-27001` | ISO/IEC 27001 | Your licensed copy |
| `iso-27701` | ISO/IEC 27701 | Your licensed copy |
| `iso-42001` | ISO/IEC 42001 | Your licensed copy |
| `gdpr` | UK GDPR, Data Protection Act 2018, Data (Use and Access) Act 2025, ICO guidance; Swiss FADP and FDPIC. The EU GDPR is built in | The Swiss act, saved from fedlex.admin.ch (it only renders in a browser) |
| `eu-ai-act` | Regulation (EU) 2024/1689, consolidated, and the Commission's page on its dates | Nothing |
| `dora` | Regulation (EU) 2022/2554, with EIOPA's and the EBA's lists of technical standards | Nothing |
| `aiuc-1` | The AIUC-1 standard for AI agents: release notes; the control library | An export of the control library, to check a control |
| `mtcs` | Singapore Multi-Tier Cloud Security, SS 584 | Your copy of SS 584 |

Every source in a library was fetched and read on the date it carries. Where a page
could not be read, the entry says so and holds no version label and no quote.

Some official sites refuse automated fetches some of the time (EUR-Lex, for example,
can return an empty response). The fact checker then uses another official source for
the same point if the library has one, says in the rationale which source the verdict
rests on, or returns *Unverifiable*.

## Turning them on and off

```text
/decision-assurance:setup libraries
```

or from the plugin folder:

```bash
uv run python -m scripts.libraries list
uv run python -m scripts.libraries enable soc2 iso-27001
uv run python -m scripts.libraries show soc2
uv run python -m scripts.libraries disable iso-27001
```

Which libraries are on is your setting, kept in your state folder.

## Guidance for the fact checker

A library can carry `guidance`: rules for judging claims about its framework, which
the fact checker reads before it starts. The `soc2` library's guidance, for example,
says:

- SOC 2 has **no prescribed set of controls**. The Trust Services Criteria say what a
  system must achieve; each organization designs its own controls. A claim that "SOC 2
  requires" a specific control is judged against the criterion text, and is not
  *Supported* unless the criterion names that control. The verdict names the
  criterion the control could serve.
- Vendor and consultancy control lists are T5: they can help find a criterion, never
  say what SOC 2 requires.
- A claim about one organization's SOC 2 report rests on that report or its bridge
  letter, not on a trust page.

## Copies you supply

Some sources cannot be fetched: ISO standards and parts of AICPA's material are sold,
and some official sites render only in a browser. Their entries are marked
`user_copy`.

1. Get a copy you are entitled to use. The plugin never downloads a paid standard.
2. Save it in your state folder as
   `library-copies/<library>/<entry-id>.pdf` (or `.txt`, `.md`, `.html`).
3. Run `uv run python -m scripts.libraries copies` from the plugin folder to see which copies are found and
   which are missing, with the exact path for each.

A verdict that rests on your copy names the edition printed on it, and is marked
*needs user confirmation*, because nobody checked your copy against the publisher.
Short quotes appear in your local reports; do not publish reports that quote a
licensed standard at length.

## Your own libraries

Put a library of your own in `<state folder>/my-libraries/<id>.yaml`, in the same
format as the shipped ones ([REGISTRY_FORMAT.md](../references/REGISTRY_FORMAT.md),
"Add-on libraries"). It is listed and turned on like a shipped library, but stays in
your state folder, so it is never published with the plugin. Use an id that no shipped
library uses.

A personal library is a good place for sources only you rely on, such as an internal
policy site or a consultancy's control mapping you find useful (as T5, context only).
