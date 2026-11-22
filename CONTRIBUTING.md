# Contributing to Kinlink

Thanks for helping. The most useful contributions right now are:

- **Name rules for more languages:** a YAML file in `src/kinlink/rules/` with honorifics and spelling variants, reviewed by a native speaker.
- **Field types** for identifiers and data your country uses.
- **Reports from real deployments:** what matched badly, and on which fields. Never send personal data; describe the pattern.

## Ground rules

- **Tests first.** Write a failing test, make it pass, then tidy up. Every change ships with tests.
- **Build what is needed now.** No options, flags or abstractions for an imagined future use.
- **Comments explain why, not what.** If the code already says it, leave the comment out.
- **Explicit imports at the top of the file.** No wildcards.
- **Keep it read-only.** Kinlink must never write to a programme's source data.
- **No real personal data** in issues, tests or examples. Use `kinlink generate`.

## Checks

```bash
.venv/bin/ruff check src tests contract benchmarks
.venv/bin/ruff format --check src tests contract benchmarks
.venv/bin/pytest
```

The MySQL and MongoDB tests need Docker. Skip them with `-m "not containers"`.

## Releasing

1. Set the version in `pyproject.toml` and add a `## <version>` section to `CHANGELOG.md`.
2. Run `python benchmarks/run.py` and update the results table in the README.
3. Tag the release commit `v<version>` and push the tag. The *Image and release* workflow checks the tag matches the version, pushes the multi-architecture image to `ghcr.io/teamscolah/kinlink`, and creates the GitHub release with the wheel and the changelog section.
