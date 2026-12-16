"""The HTTP interface: one endpoint and a paste-in page."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from assay.api import create_app

SCHEMA = {
    "type": "object",
    "properties": {
        "members": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"zip": {"type": "string"}},
            },
        }
    },
}

BAD = {"members": [{"zip": 7030}]}
GOOD = {"members": [{"zip": "75071"}]}


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_index_serves_the_paste_in_page(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "textarea" in response.text
    assert "Assay" in response.text


def test_clean_payload(client: TestClient) -> None:
    response = client.post("/assay", json={"payload": GOOD, "schema": SCHEMA})
    assert response.status_code == 200
    report = response.json()
    assert report["payloads_scanned"] == 1
    assert report["payloads_clean"] == 1
    assert report["groups"] == []


def test_errors_are_grouped(client: TestClient) -> None:
    response = client.post("/assay", json={"payload": BAD, "schema": SCHEMA})
    assert response.status_code == 200
    report = response.json()
    assert report["groups"][0]["path"] == "members[*].zip"
    assert report["errors"] == 1


def test_rules_are_applied(client: TestClient) -> None:
    rules = {
        "rules": [
            {
                "id": "dates",
                "kind": "compare",
                "left": "$.start",
                "op": "<=",
                "right": "$.end",
            }
        ]
    }
    response = client.post(
        "/assay",
        json={
            "payload": {"start": "2024-09-01", "end": "2024-01-01"},
            "schema": {"type": "object"},
            "rules": rules,
        },
    )
    assert response.status_code == 200
    assert response.json()["groups"][0]["layer"] == "setup"


def test_invalid_rules_are_a_400(client: TestClient) -> None:
    response = client.post(
        "/assay", json={"payload": GOOD, "schema": SCHEMA, "rules": {"nope": True}}
    )
    assert response.status_code == 400
    assert "invalid rules" in response.json()["detail"]


def test_missing_schema_is_a_422(client: TestClient) -> None:
    response = client.post("/assay", json={"payload": GOOD})
    assert response.status_code == 422


def test_redaction_applies_to_the_api(client: TestClient) -> None:
    response = client.post("/assay", json={"payload": BAD, "schema": SCHEMA, "redact": True})
    report = response.json()
    assert report["redacted"] is True
    assert report["groups"][0]["sample_values"] == ["####"]


def test_index_serves_the_application_shell(client: TestClient) -> None:
    page = client.get("/").text
    assert 'id="editor"' in page
    assert 'id="schema"' in page
    assert 'id="run"' in page
    assert 'id="layer-filter"' in page
    assert 'id="format-payload"' in page
    assert 'id="clear-payload"' in page
    assert 'id="theme-toggle"' in page
    assert 'name="theme-color"' in page
    assert "/static/app.js" in page


def test_static_assets_are_served(client: TestClient) -> None:
    response = client.get("/static/app.css")
    assert response.status_code == 200
    assert "--accent" in response.text
    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "/assay/batch" in script.text
    font = client.get("/static/fonts/inter-latin.woff2")
    assert font.status_code == 200
    assert font.content[:4] == b"wOF2"
    favicon = client.get("/static/favicon.svg")
    assert favicon.status_code == 200


def test_batch_endpoint_checks_every_payload(client: TestClient) -> None:
    response = client.post("/assay/batch", json={"payloads": [GOOD, BAD], "schema": SCHEMA})
    assert response.status_code == 200
    report = response.json()
    assert report["payloads_scanned"] == 2
    assert report["payloads_clean"] == 1
    assert report["groups"][0]["path"] == "members[*].zip"


def test_batch_endpoint_needs_a_payload(client: TestClient) -> None:
    response = client.post("/assay/batch", json={"payloads": [], "schema": SCHEMA})
    assert response.status_code == 400


def test_batch_accepts_rules_yaml(client: TestClient) -> None:
    rules = """
rules:
  - id: dates
    kind: compare
    left: "$.start"
    op: "<="
    right: "$.end"
"""
    response = client.post(
        "/assay/batch",
        json={
            "payloads": [{"start": "2024-09-01", "end": "2024-01-01"}],
            "schema": {"type": "object"},
            "rules_yaml": rules,
        },
    )
    assert response.status_code == 200
    assert response.json()["groups"][0]["layer"] == "setup"


def test_batch_rejects_two_rule_forms(client: TestClient) -> None:
    response = client.post(
        "/assay/batch",
        json={
            "payloads": [GOOD],
            "schema": SCHEMA,
            "rules": {"rules": []},
            "rules_yaml": "rules: []",
        },
    )
    assert response.status_code == 400
    assert "not both" in response.json()["detail"]


def test_batch_rejects_invalid_rules_yaml(client: TestClient) -> None:
    response = client.post(
        "/assay/batch",
        json={
            "payloads": [GOOD],
            "schema": SCHEMA,
            "rules_yaml": "rules:\n  - id: broken\n    kind: nope\n",
        },
    )
    assert response.status_code == 400
    assert "invalid rules" in response.json()["detail"]


def test_batch_includes_occurrences_for_the_ui(client: TestClient) -> None:
    response = client.post("/assay/batch", json={"payloads": [BAD], "schema": SCHEMA})
    group = response.json()["groups"][0]
    assert group["occurrences"][0]["payload_id"] == "payload-1"
    assert group["occurrences"][0]["path"] == "members[0].zip"
    assert group["occurrences_total"] == 1


def test_export_html_is_a_download(client: TestClient) -> None:
    response = client.post("/assay/export/html", json={"payloads": [BAD], "schema": SCHEMA})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "assay-report.html" in response.headers["content-disposition"]
    assert "members[*].zip" in response.text


def test_invalid_schema_is_a_400_not_a_500(client: TestClient) -> None:
    for endpoint, body in (
        ("/assay", {"payload": BAD, "schema": {"type": "nonsense"}}),
        ("/assay/batch", {"payloads": [BAD], "schema": {"type": "nonsense"}}),
    ):
        response = client.post(endpoint, json=body)
        assert response.status_code == 400
        assert "invalid schema" in response.json()["detail"]


def test_batch_accepts_raw_text_for_the_syntax_layer(client: TestClient) -> None:
    broken = '{"members": [{"zip": 7030},]}'
    response = client.post("/assay/batch", json={"texts": [broken], "schema": SCHEMA})
    assert response.status_code == 200
    report = response.json()
    assert report["groups"][0]["layer"] == "syntax"
    assert report["groups"][0]["occurrences"][0]["line"] == 1


def test_batch_rejects_both_payload_sources(client: TestClient) -> None:
    response = client.post(
        "/assay/batch",
        json={"payloads": [BAD], "texts": ['{"members": []}'], "schema": SCHEMA},
    )
    assert response.status_code == 422


def test_export_html_accepts_raw_text(client: TestClient) -> None:
    response = client.post(
        "/assay/export/html",
        json={"texts": ['{"members": [{"zip": 7030},]}'], "schema": SCHEMA},
    )
    assert response.status_code == 200
    assert "syntax" in response.text


def test_ticket_endpoint_uses_the_canonical_renderer(client: TestClient) -> None:
    schema = {
        "type": "object",
        "properties": {"home.zip": {"$ref": "#/$defs/zip"}},
        "$defs": {"zip": {"type": "string", "pattern": "^[0-9]{5}$"}},
    }
    texts = ['{"home.zip": 123}']
    batch = client.post("/assay/batch", json={"texts": texts, "schema": schema}).json()
    group = batch["groups"][0]
    response = client.post(
        "/assay/ticket",
        json={
            "texts": texts,
            "schema": schema,
            "fingerprint": group["fingerprint"],
            "target": "markdown",
        },
    )
    assert response.status_code == 200
    assert "Path: ['home.zip']" in response.text
    assert "Expected: string, matching ^[0-9]{5}$" in response.text
    assert "Actual: 123" in response.text
    missing = client.post(
        "/assay/ticket",
        json={
            "texts": texts,
            "schema": schema,
            "fingerprint": "not-a-group",
            "target": "markdown",
        },
    )
    assert missing.status_code == 404


def test_unresolved_schema_reference_is_a_400(client: TestClient) -> None:
    schema = {
        "type": "object",
        "required": ["zip"],
        "properties": {"zip": {"$ref": "defs.json#/$defs/zip"}},
    }
    response = client.post("/assay/batch", json={"payloads": [{"zip": 7030}], "schema": schema})
    assert response.status_code == 400
    assert "unresolved schema reference" in response.json()["detail"]


def test_api_never_reads_file_refs(client: TestClient, tmp_path) -> None:
    target = tmp_path / "secret.json"
    target.write_text('{"$defs": {"zip": {"type": "string"}}}', encoding="utf-8")
    schema = {"required": ["zip"], "properties": {"zip": {"$ref": target.as_uri() + "#/$defs/zip"}}}
    response = client.post("/assay/batch", json={"payloads": [{"zip": 7030}], "schema": schema})
    assert response.status_code == 400
    assert "unresolved schema reference" in response.json()["detail"]


def test_api_never_fetches_http_refs(client: TestClient) -> None:
    schema = {
        "required": ["zip"],
        "properties": {"zip": {"$ref": "http://127.0.0.1:9/defs.json#/$defs/zip"}},
    }
    response = client.post("/assay/batch", json={"payloads": [{"zip": 7030}], "schema": schema})
    assert response.status_code == 400


def test_api_rules_cannot_enable_usps(client: TestClient) -> None:
    response = client.post(
        "/assay",
        json={
            "payload": GOOD,
            "schema": SCHEMA,
            "rules": {"geo": {"verify": {"enabled": True}}},
        },
    )
    assert response.status_code == 400
    assert "CLI-only" in response.json()["detail"]


def test_api_rejects_lone_surrogates(client: TestClient) -> None:
    response = client.post(
        "/assay",
        content=b'{"payload": "\\ud800", "schema": {"type": "object"}}',
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 400
    assert "surrogate" in response.json()["detail"]


def test_request_body_limit_is_enforced_before_parsing() -> None:
    from assay.api import create_app

    restricted = TestClient(create_app(max_request_bytes=64))
    response = restricted.post("/assay", json={"payload": {"x": "y" * 200}, "schema": {}})
    assert response.status_code == 413
