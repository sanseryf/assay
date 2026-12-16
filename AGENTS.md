# Assay agent instructions

This repository is Assay, a JSON payload error identifier. Assay runs layered checks,
groups findings by root cause, and produces terminal, JSON, HTML, SARIF, ticket and
Jira output. Switchyard is its sibling service in `../switchyard`.

## Commands

```powershell
uv sync --extra dev --extra api --extra jira
uv run python scripts/verify.py
```

`scripts/verify.py` runs formatting, lint, strict mypy and the test suite from any
shell. The individual commands are `uv run ruff format --check .`, `uv run ruff check .`,
`uv run mypy` and `uv run pytest`.

- The documentation gate is `tests/test_docs.py`; every module, class and function
  needs a docstring and every module must appear in `docs/MODULES.md`.
- UI source is `ui/src/main.js`; build with `cd ui; npm run build` after editing it.
  `ui/smoke.mjs` is an optional browser check and requires a running server and Chrome.
- Release only after the full suite, format, lint and mypy are clean and the changelog,
  README/ARCHITECTURE and version metadata agree.

## Invariants and landmines

- The HTTP API is stateless. It must not resolve external `$ref` values, read local
  files, enable USPS verification, or write reports to disk.
- CLI local refs are confined to the schema directory. Do not weaken containment.
- Request bodies and batches are capped before JSON parsing where possible. Keep the
  limits in sync with README and tests.
- Findings and fingerprints must not contain payload values. Redaction uses shapes,
  removes value-derived hints and must not leak raw values through batch messages.
- Paths use bracket quoting for non-identifier keys; JSONPath, ticket/UI parsers and
  fingerprint normalization must understand the quoted form.
- Redaction must stay fast for clean batches and for 10,000-payload batches.
- Schema depth and regex complexity are guarded; self-referential refs must become a
  controlled finding, not a stack overflow.
- Batch rules count distinct payloads for `min_records`, not array elements.
- Tests must never call live USPS or Jira, use real credentials, or probe third
  countries. Use fixtures and mocked transports.
- Do not commit secrets, tokens or production infrastructure values.
- A `$id` changes relative-ref resolution per JSON Schema; this is documented and
  intentional.

## Review and implementation protocol

- Read [docs/FINDINGS.md](docs/FINDINGS.md) before a new review. Findings have IDs and
  statuses; do not re-report a fixed item without a regression reproduction.
- Review mode is read-only for tracked files. Put probes, full reports and generated
  data under the workspace `_scratch/` directory. Implementation mode changes one
  issue-sized area at a time and adds a regression test.
- Report findings with file:line evidence, a concrete failure mode, a suggested fix,
  confidence and effort. Prefer measured evidence over speculation.
- For release work, run the full command set above, add a CHANGELOG entry, update the
  versions in `pyproject.toml`, `src/assay/__init__.py` and `ui/package.json`, and
  sync the lockfile.
