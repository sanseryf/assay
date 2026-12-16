# Assay module map

This is the bridge between the code and the long-form documentation. Every module,
class and function has a docstring. For behaviour, read the README; for the design
record, read [ARCHITECTURE.md](../ARCHITECTURE.md).

| Module | Responsibility | Read next | Tests |
| --- | --- | --- | --- |
| `api.py` | FastAPI app: the web UI, `POST /assay`, the batch endpoint, HTML export | README: Web UI and HTTP API | `tests/test_api.py` |
| `cli.py` | Typer commands, exit-code contract, `assay ticket` | README: Quick start, Tickets and Jira | `tests/test_cli.py`, `tests/test_ticket_cli.py` |
| `pipeline.py` | Runs the layers per payload, groups the batch, applies limits | ARCHITECTURE: pipeline | `tests/test_pipeline.py` |
| `syntax.py` | Layer 1: encoding, JSON parse errors and human hints | README: Layer 1 | `tests/test_syntax.py` |
| `schema.py` | Layer 2: Draft 2020-12 validation, explicit formats and local file refs | README: Layer 2 | `tests/test_schema.py`, `tests/test_cli.py` |
| `setup.py` | Layer 3: compare, required-if, placeholders and batch observations | README: Layer 3 | `tests/test_setup.py`, `tests/test_rules.py` |
| `strings.py` | Layer 4: mojibake, zero-width, whitespace and script checks | README: Layer 4 | `tests/test_strings.py` |
| `geo/checks.py` | Layer 5 offline: address, ZIP, city, state and county agreement | README: Layer 5 | `tests/test_geo_checks.py` |
| `geo/store.py` | Bundled ZIP reference database and its queries | README: Layer 5 | `tests/test_geo_checks.py` |
| `geo/verify.py` | Optional USPS Addresses API v3 client, cache and throttle | README: Layer 5 | `tests/test_verify.py` |
| `geo/build.py` | Offline builder for the bundled ZIP database | NOTICE.md | `tests/test_geo_build.py` |
| `grouping.py` | Fingerprint grouping, impact ranking and correlation | README: What makes it different | `tests/test_grouping.py` |
| `fingerprint.py` | Normalizes paths and builds stable group fingerprints | ARCHITECTURE: grouping | `tests/test_grouping.py` |
| `models.py` | Findings, groups, reports, severities and JSON serialization | ARCHITECTURE: data model | `tests/test_pipeline.py`, `tests/test_report.py` |
| `report.py` | Terminal and JSON report rendering | README: Quick start | `tests/test_report.py` |
| `formats.py` | Standalone HTML and SARIF 2.1.0 | README: Exports | `tests/test_formats.py` |
| `redact.py` | Shape tokens, value scrubbing and derived-hint removal | README: Redaction | `tests/test_redact.py` |
| `loader.py` | Files, globs, directories, NDJSON and stdin | README: Quick start | `tests/test_pipeline.py` |
| `rules.py` | Pydantic models for the YAML rules file | README: Layer 3 | `tests/test_rules.py` |
| `hints.py` | Small text helpers shared by rule hints | README: Layer 3 | `tests/test_rules.py` |
| `paths.py`, `jsonpath.py` | JSON path parsing, evaluation and sibling paths | ARCHITECTURE: grouping | `tests/test_jsonpath.py` |
| `tickets.py` | Minimal repro, expected/actual values and ticket renderers | README: Tickets and Jira | `tests/test_tickets.py` |
| `jira.py` | Jira Cloud search, create and comment client | README: Tickets and Jira | `tests/test_tickets.py` |
| `ui/src/main.js` | CodeMirror editor, path mapping, filters and ticket copy | [ui/README.md](../ui/README.md) | `ui/smoke.mjs` |
| `templates/`, `static/` | HTML shell, stylesheet, bundle, fonts and favicon | README: Web UI and HTTP API | `tests/test_api.py` |

## Tests

The suite lives in `tests/`. `tests/fixtures/` contains broken payloads and the pinned
report snapshot; `tests/test_golden.py` fails if the report changes shape. The browser
smoke test is `ui/smoke.mjs` and is documented in [ui/README.md](../ui/README.md).

## Adding code

- Give new modules, classes and functions a docstring; `tests/test_docs.py` enforces it.
- Add the module to this table and link it from the README or ARCHITECTURE where it
  belongs.
- Add a test that fails without the change, then run `uv run pytest`,
  `uv run ruff check .` and `uv run mypy`.
