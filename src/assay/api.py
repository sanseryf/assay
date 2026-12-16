"""HTTP interface: a web UI, the batch endpoint and the single-payload API.

``GET /`` serves the GUI. ``POST /assay/batch`` takes a list of payloads and returns the
same grouped report the CLI prints. ``POST /assay`` stays for single payloads and for
programmatic callers, as described in the architecture document.

The service is stateless: nothing is written to disk, payloads are not logged, and the
report is the only response.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jsonschema.exceptions import SchemaError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from referencing.exceptions import Unresolvable
from starlette.types import Message, Receive, Scope, Send

from . import __version__
from .formats import to_html
from .geo.store import GeoDataError
from .geo.verify import VerificationError
from .loader import Payload
from .models import Report
from .pipeline import Limits, Pipeline
from .rules import ConfigError, RulesConfig, parse_config
from .tickets import build_ticket, render

PACKAGE_DIR = Path(__file__).parent
MAX_BATCH_PAYLOADS = 2_000
MAX_BATCH_BYTES = 10 * 1024 * 1024
MAX_REQUEST_BYTES = 21 * 1024 * 1024


class _BodyLimitMiddleware:
    """Buffer at most ``max_bytes`` of an HTTP request before FastAPI parses it."""

    def __init__(
        self,
        app: Callable[[Scope, Receive, Send], Awaitable[None]],
        *,
        max_bytes: int,
    ) -> None:
        """Wrap the ASGI app with a request-body byte limit."""
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Reject oversized bodies before the JSON parser or Pydantic sees them."""
        if scope["type"] != "http" or scope.get("method") not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        declared = next(
            (value for key, value in scope["headers"] if key == b"content-length"),
            None,
        )
        if declared is not None:
            try:
                if int(declared) > self.max_bytes:
                    await self._too_large(send)
                    return
            except ValueError:
                pass
        chunks: list[bytes] = []
        size = 0
        while True:
            message: Message = await receive()
            if message["type"] != "http.request":
                break
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_bytes:
                await self._too_large(send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        replayed = False

        async def replay() -> Message:
            """Return the buffered body once, then disconnect."""
            nonlocal replayed
            if not replayed:
                replayed = True
                return {
                    "type": "http.request",
                    "body": body,
                    "more_body": False,
                }
            return {"type": "http.disconnect"}

        await self.app(scope, replay, send)

    async def _too_large(self, send: Send) -> None:
        """Send a small JSON 413 response."""
        payload = json.dumps({"detail": f"request body exceeds {self.max_bytes:,} bytes"}).encode(
            "utf-8"
        )
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(payload)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})


class AssayRequest(BaseModel):
    """One payload checked against one schema."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    payload: Any
    schema_: dict[str, Any] = Field(alias="schema")
    rules: dict[str, Any] | None = None
    rules_yaml: str | None = None
    redact: bool = False

    @field_validator("schema_")
    @classmethod
    def _schema_is_an_object(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Reject an empty schema before the pipeline sees it."""
        if not value:
            raise ValueError("schema must not be empty")
        return value


class BatchRequest(BaseModel):
    """A batch of payloads from the GUI or from an API client.

    ``payloads`` carries already-parsed JSON values. ``texts`` carries the exact
    source text, which is what the editor sends: it preserves duplicate keys, BOMs,
    trailing commas and broken encoding so the syntax layer can report them.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    payloads: list[Any] | None = None
    texts: list[str] | None = None
    schema_: dict[str, Any] = Field(alias="schema")
    rules: dict[str, Any] | None = None
    rules_yaml: str | None = None
    redact: bool = False

    @field_validator("schema_")
    @classmethod
    def _schema_is_an_object(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Reject an empty schema before the pipeline sees it."""
        if not value:
            raise ValueError("schema must not be empty")
        return value

    @model_validator(mode="after")
    def _one_payload_source(self) -> BatchRequest:
        """Require exactly one of parsed payloads or raw texts."""
        if self.payloads is not None and self.texts is not None:
            raise ValueError("send payloads or texts, not both")
        if self.payloads is None and self.texts is None:
            raise ValueError("send at least one payload: payloads or texts")
        return self


class TicketRequest(BatchRequest):
    """A batch plus the group and format requested for a canonical ticket."""

    fingerprint: str = Field(min_length=1)
    target: Literal["markdown", "jira", "adf", "json"] = "markdown"


def create_app(*, max_request_bytes: int = MAX_REQUEST_BYTES) -> FastAPI:
    """Build the FastAPI app with the web UI, batch API and HTML export."""
    templates = Jinja2Templates(directory=str(PACKAGE_DIR / "templates"))
    app = FastAPI(
        title="Assay",
        version=__version__,
        summary="Check JSON payloads and group the errors by root cause.",
    )
    app.add_middleware(_BodyLimitMiddleware, max_bytes=max_request_bytes)
    app.mount("/static", StaticFiles(directory=str(PACKAGE_DIR / "static")), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        """Serve the single-page editor."""
        return templates.TemplateResponse(request, "index.html", {"version": __version__})

    @app.get("/health")
    def health() -> dict[str, str]:
        """Report process health and version."""
        return {"status": "ok", "version": __version__}

    @app.post("/assay")
    def assay(request: AssayRequest) -> dict[str, Any]:
        """Check one payload and return the grouped report."""
        rules = _rules(request.rules, request.rules_yaml)
        _ensure_offline(rules)
        raw = _encode_payload(request.payload)
        if len(raw) > MAX_BATCH_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"payload is larger than {MAX_BATCH_BYTES // (1024 * 1024)} MB",
            )
        pipeline = _pipeline(request.schema_, rules, request.redact)
        return _run(pipeline, [Payload(payload_id="request", raw=raw)])

    @app.post("/assay/batch")
    def assay_batch(request: BatchRequest) -> dict[str, Any]:
        """Check a batch and include per-group occurrences."""
        report = _batch(request)
        return report.to_dict(include_occurrences=True)

    @app.post("/assay/ticket")
    def assay_ticket(request: TicketRequest) -> Response:
        """Build one ticket from the same renderer the CLI uses."""
        report, payloads = _batch_with_payloads(request)
        group = next(
            (item for item in report.groups if item.fingerprint == request.fingerprint),
            None,
        )
        if group is None:
            raise HTTPException(status_code=404, detail="group not found in this batch")
        ticket = build_ticket(group, payloads, request.schema_, redact=request.redact)
        return Response(
            content=render(ticket, request.target),
            media_type="text/plain; charset=utf-8",
        )

    @app.post("/assay/export/html")
    def assay_export_html(request: BatchRequest) -> Response:
        """Check a batch and return the standalone HTML report as an attachment."""
        report = _batch(request)
        return Response(
            content=to_html(report),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="assay-report.html"'},
        )

    return app


def _batch(request: BatchRequest) -> Report:
    """Validate the batch request, enforce limits and run the pipeline."""
    report, _ = _batch_with_payloads(request)
    return report


def _batch_with_payloads(request: BatchRequest) -> tuple[Report, list[Payload]]:
    """Run a batch and keep the parsed payloads for ticket rendering."""
    items: list[Any] | None = request.texts if request.texts is not None else request.payloads
    if not items:
        raise HTTPException(status_code=400, detail="send at least one payload")
    if len(items) > MAX_BATCH_PAYLOADS:
        raise HTTPException(
            status_code=413,
            detail=f"at most {MAX_BATCH_PAYLOADS:,} payloads per request",
        )
    rules = _rules(request.rules, request.rules_yaml)
    _ensure_offline(rules)
    if request.texts is not None:
        payloads = [
            Payload(payload_id=f"payload-{index}", raw=_encode_text(text))
            for index, text in enumerate(request.texts, 1)
        ]
    else:
        payloads = [
            Payload(
                payload_id=f"payload-{index}",
                raw=_encode_payload(item),
            )
            for index, item in enumerate(request.payloads or [], 1)
        ]
    total = sum(len(payload.raw) for payload in payloads)
    if total > MAX_BATCH_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"batch is larger than {MAX_BATCH_BYTES // (1024 * 1024)} MB",
        )
    pipeline = _pipeline(request.schema_, rules, request.redact)
    return _report(pipeline, payloads), payloads


def _pipeline(schema: dict[str, Any], rules: RulesConfig, redact: bool) -> Pipeline:
    """Build a pipeline and map schema and geography errors to HTTP errors."""
    try:
        return Pipeline(
            schema=schema,
            rules=rules,
            redact=redact,
            limits=Limits(max_bytes=MAX_BATCH_BYTES),
        )
    except SchemaError as exc:
        raise HTTPException(status_code=400, detail=f"invalid schema: {exc.message}") from exc
    except GeoDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except VerificationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _run(pipeline: Pipeline, payloads: list[Payload]) -> dict[str, Any]:
    """Run payloads through a pipeline and serialize the report."""
    report = _report(pipeline, payloads)
    return report.to_dict(include_occurrences=True)


def _report(pipeline: Pipeline, payloads: list[Payload]) -> Report:
    """Run the pipeline and map data or credential failures to 503."""
    try:
        return pipeline.run(payloads)
    except Unresolvable as exc:
        raise HTTPException(
            status_code=400,
            detail=f"unresolved schema reference: {exc}. Inline external $ref schemas or use the CLI with local files.",
        ) from exc
    except GeoDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except VerificationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _rules(document: dict[str, Any] | None, yaml_text: str | None) -> RulesConfig:
    """Parse inline or YAML rules, rejecting conflicting sources."""
    if document is not None and yaml_text:
        raise HTTPException(status_code=400, detail="send rules or rules_yaml, not both")
    if yaml_text:
        try:
            return parse_config(yaml_text, source="rules")
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if document is None:
        return RulesConfig()
    try:
        return RulesConfig.model_validate(document)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise HTTPException(status_code=400, detail=f"invalid rules: {details}") from exc


def _ensure_offline(rules: RulesConfig) -> None:
    """USPS verification is a CLI opt-in; the HTTP service stays stateless."""
    if rules.geo.verify.enabled:
        raise HTTPException(
            status_code=400,
            detail="USPS verification is CLI-only; remove geo.verify from API rules",
        )


def _encode_text(text: str) -> bytes:
    """Encode text, returning 400 for an unpaired surrogate instead of a 500."""
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise HTTPException(
            status_code=400,
            detail="payload text contains an unpaired surrogate",
        ) from exc


def _encode_payload(payload: Any) -> bytes:
    """Serialize a parsed payload, returning 400 for unpaired surrogates."""
    return _encode_text(json.dumps(payload, ensure_ascii=False))


app = create_app()
