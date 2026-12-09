# Contributing

Thank you for helping. Issues and pull requests are welcome.

## Before you open an issue

- **Never paste real decision data.** No client names, deal sizes, internal plans or
  real reports. Reproduce the problem with a fictional record (copy one from
  `examples/` and change it), and mark it `EXAMPLE`.
- Say which version you ran (`.claude-plugin/plugin.json`), the command, and what you
  expected.
- For a wrong verdict, give the claim, the source URL and the date you checked it.
  Sources change; the date matters.

## Making a change

```bash
uv sync
uv run pytest -q                                # must pass before and after
uv run python -m scripts.sync_guardrails --check
uv run python -m schemas.export --check
uv run python -m scripts.sync_readme --check
```

- Keep the guardrails. A change that lets a verdict rest on memory, a T5 source or an
  unsaved page will not be accepted.
- Add or update a test for every behaviour change.
- Edit the guardrails only in `references/guardrails.md`, then run
  `uv run python -m scripts.sync_guardrails`.
- After a schema change, run `uv run python -m schemas.export`.
- **These three scripts rewrite files when run with no arguments.**
  `scripts.sync_guardrails`, `scripts.sync_readme` and `schemas.export` take one
  optional argument, `--check`, which reports without writing and exits 1 when
  something is out of date. `--help` prints usage and any other argument is an error
  (exit 2); neither writes anything. Run with no arguments, they write: the guardrail
  block in every skill and in `docs/reference.md`, the sample report in
  `docs/reference.md`, and `schemas/json/`.
- Write plainly. The docs use short sentences and no marketing language.

## Sources and libraries

- A new registry entry or library entry must point at an official source and record
  what was read and when: the version label and short quotes from the page as you
  fetched it. If you could not read the page, say so and leave the version and quotes
  out.
- Never add a paid standard's text to the repository.
- Follow [REGISTRY_FORMAT.md](references/REGISTRY_FORMAT.md).

## Examples

Every organization in an example is fictional; see the rules at the end of
[PERSONAS.md](PERSONAS.md).

## Licence

By contributing you agree that your contribution is licensed under the
[MIT licence](LICENSE).
