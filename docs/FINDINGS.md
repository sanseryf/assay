# Assay findings ledger

This ledger is the durable record of review findings. New reviews add IDs and evidence;
fixed items keep their ID and move to Fixed so they are not re-reported without a
regression. Current release: 1.10.0.

## Fixed in 1.8.0

| ID | Severity | Finding | Evidence / regression test |
| --- | --- | --- | --- |
| AS-001 | High | Redaction was superlinear and compiled scrubbers for clean payloads. | `demo10k_redact` dropped from about 63 s to 4.6 s; clean 2k redacted about 4.2 s. `Scrubber` caches shapes and avoids regex for small value sets; batch hints no longer carry raw values. |
| AS-002 | High | Deep, self-referential schemas caused `RecursionError`/500 and caller patterns could trigger catastrophic backtracking. | Schema depth capped at 64; nested-quantifier and overlong patterns rejected at construction; recursive refs become `schema-ref-recursion` findings. Residual: validation still runs in-process without authentication or rate limiting, so process isolation or a killable worker remains a future hardening step. `tests/test_schema.py`. |
| AS-003 | High | Lone UTF-16 surrogates crashed CLI output/validation paths. | `syntax.py` reports `invalid-unicode`; API still rejects raw text/payload surrogates with 400. `tests/test_syntax.py`, `tests/test_api.py`. |
| AS-004 | Medium | Batch `min_records` ignored `type_inconsistency` and counted array elements instead of payloads. | All batch finalizers count distinct payload IDs. `tests/test_setup.py`. |
| AS-005 | Medium | A reused `Pipeline` leaked geo batch findings into the next run. | `Pipeline.run` creates fresh setup/geo state. `tests/test_pipeline.py`. |
| AS-006 | Medium | Browser report state was not bound to schema/rules/redaction; stale or unredacted reports could be downloaded. | Schema, rules and redaction changes invalidate the report; failed runs clear it; summary shows verdict and redaction mode. |
| AS-007 | Medium | Browser ticket labels could claim redaction when raw values were shown; uploaded BOMs and malformed NDJSON boundary records were mishandled. | Ticket labels follow `report.redacted`; uploads preserve BOM; two parseable lines keep a malformed boundary record in the batch. |
| AS-008 | Medium | HTML exports lacked verdict, label, fingerprint and explicit redaction state. | HTML summary/footer/group cards now carry verdict, label, fingerprint and redaction state. |

## Fixed in 1.10.0

| ID | Severity | Finding | Evidence / regression test |
| --- | --- | --- | --- |
| AS-013 | Medium | Browser ticket copy was a second renderer and did not resolve every expected-value form like the CLI. | `POST /assay/ticket` uses the CLI ticket builder and renderer; the browser copy buttons call it. `tests/test_api.py`, browser smoke. |
| AS-014 | Medium | Jira create/update is CLI-only while reports live in the browser. | Decided product boundary: browser copies a canonical ticket; Jira credentials and writes stay in the CLI (`assay ticket --push`) so they never enter the stateless browser API. Documented in README/changelog. |
| AS-015 | Medium | Docs/tests are not run in a browser in CI; architecture and module-map references still drift. | CI browser job builds the UI, starts the real server and runs strict smoke assertions; local docs/module gate remains in `tests/test_docs.py`. |

## Fixed in 1.9.0

| ID | Severity | Finding | Evidence / regression test |
| --- | --- | --- | --- |
| AS-009 | High | Geo fingerprints and labels included input ZIP/state values and survived redaction. | Zip-code/state signatures removed; redacted geo finding fingerprint, label, hint and message contain no ZIP. `tests/test_redact.py`. |
| AS-010 | High | `multipleOf` used binary floats and rejected exact decimal multiples. | Exact `Decimal` validation; `0.3` passes `0.1`, `0.35` fails. `tests/test_schema.py`. |
| AS-011 | Medium | Offline geo heuristics false-positive on street words and rural routes; city hints contradicted themselves. | Unit-token boundary, rural-route support, city prefix normalization and duplicate suggestion suppression. `tests/test_geo_checks.py`. |
| AS-018 | Medium | A delayed check response could overwrite Clear or a newer edit; Ctrl+Enter bypassed the disabled button. | Run IDs and `AbortController`; edits, schema/rules/redaction changes and Clear cancel the request; Ctrl+Enter uses the running guard. `ui/smoke.mjs` slow-response case. |
| AS-019 | Medium | "Show N records" silently showed at most the 50 occurrences the API returns. | Button now reads `Show first N of M records` when the occurrence list is capped. |
| AS-020 | Low | Primary editor had no accessible label, summary used invalid `dt`/`dd` grouping, and the 320 px action row overhung its panel. | Editor content carries `aria-label="Payloads"`, summary is a `<dl>`, action row wraps. `ui/smoke.mjs` checks label and summary tag. |
| AS-017 | High | The 10,000 clean typical-payload target measured 20.9 seconds against an under-10-second budget. | ASCII string fast path and surrogate-scan fast path; the 10,000-record typical batch measured 8.27 seconds locally. |
| AS-012 | Medium | Unescaped path formatting merged distinct keys and JSONPath rejected quoted or dotted keys. | Non-identifier keys use bracket quoting in display, JSONPath and fingerprints; ticket/UI parsers, normalize_path and sibling paths understand quoted keys. `tests/test_paths.py`. |
| AS-016 | Low | Schema `$id` breaks sibling-file resolution and was only documented. | README now states the file-base requirement beside the HTTP API and limitations sections; no external ref resolution is attempted. |

## Open

No open items at 1.10.0. New findings will be added here with an ID.

## Review protocol

1. Read this file before reviewing. Do not re-report a fixed ID without a reproduction.
2. Put probes and full reports under the workspace `_scratch/` directory.
3. Add new findings with severity, file:line, evidence, recommendation, confidence and
   effort. Update status when a fix ships.
