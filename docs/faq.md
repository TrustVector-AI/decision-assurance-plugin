# FAQ

### Is this legal, audit or financial advice?

No. It checks statements against official sources and checks arithmetic against
stated inputs. Decisions, and the judgments behind them, stay with you and your
advisers.

### Can it be wrong?

Yes. A *Supported* verdict means the quoted source said so on the date shown, not
that a requirement has been met, and the tool can misread a source or pick the wrong
one. Every verdict carries its quote, link and date so that you can check it.

### Why did a claim I know is true come back *Unverifiable*?

Because the plugin could not show it from an official source fetched in the run. The
usual reasons: the fetch failed or was blocked; the claim is about a framework whose
library is off; the only source is sold (an ISO standard) and you have not supplied a
copy; or the only page that says it is a vendor's. The rationale says which. It will
not fall back on what the model remembers.

### Why does it insist on a JSON record for FedRAMP rules?

FedRAMP's own instructions for AI agents say to use narrative pages to explain the
process and JSON records to establish obligations. The plugin follows that: a claim
about what a FedRAMP rule requires rests on the rule's record in the Consolidated
Rules, downloaded in the run.

### Can it estimate the cost for me?

No. It checks your estimate: every line must trace to a published rate, a written
quote or an assumption you own. Leave a value blank and it will tell you what is
missing; it will not fill it in.

### Does Claude use it without being asked?

The skills, yes. Claude Code shows each skill's description to Claude, and Claude
loads a skill when your task matches: checking a compliance claim, reviewing a
compliance budget, choosing between options, or asking what changed in FedRAMP.
Commands such as `/assure` run only when you type them.

### Does it send my data anywhere?

The plugin's scripts send none of your record anywhere, and reports stay in your
working folder. Claude reads the record as it reads any file in your session, so
your Claude plan's data terms and your organization's AI policy apply. Web lookups
carry the public names of the providers, services and occupations you list and the
claim being checked, and nothing else. See
[Privacy and state](concepts/privacy-and-state.md).

### Does it work in Cursor or Codex?

It is built for Claude Code. The skills are Markdown and the scripts are plain Python,
so parts of it can be used elsewhere, but the commands, questions and the re-check
subagent rely on Claude Code.

### Why is a verdict marked "needs user confirmation"?

It rests on something a person should look at. Every *Disputed*, *Unverifiable* and
*Partially supported* verdict waits on you, and so does a verdict whose source has
changed since it was last verified, one that rests on a copy you supplied or on the
ISM mirror, a paraphrase of a rule, two fetches of a page that gave different words,
and a check for a newer release that failed. See
[Verdicts](concepts/verdicts.md#waiting-on-you).

### How do I keep the sources current?

Run `/decision-assurance:registry-refresh` now and then. It re-fetches every source
and reports what changed. Run `/decision-assurance:regulatory-watch` for FedRAMP and
ISM news. Neither applies a change without you.

### Where do I report a wrong verdict?

Tell Claude in the session; the skill records the correction for
`/decision-assurance:learn-review`. Any lesson it proposes waits for your approval. If the plugin itself is wrong, open an issue with a
fictional record that shows it (see [CONTRIBUTING.md](../CONTRIBUTING.md)).
