"""Layer 2: schema.

``Draft202012Validator.iter_errors`` yields every violation instead of raising on
the first one; the work here is turning each ``ValidationError`` into a finding a
person can act on: what was expected, what arrived, and the most likely fix.

The format checker is passed explicitly. jsonschema treats ``format`` as an
annotation unless one is supplied, which is the most common silent gap in JSON
Schema validation: ``"03/14/1990"`` passes a ``date`` field by default.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError, ValidationError
from jsonschema.exceptions import best_match as closest_sub_error
from jsonschema.validators import extend
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
from referencing.jsonschema import DRAFT202012

from .hints import (
    FORMAT_EXAMPLES,
    closest_match,
    is_leading_zero_candidate,
    join_choices,
    json_type,
    preview,
)
from .models import Finding, Layer, Severity
from .paths import format_path, join

_QUOTED = re.compile(r"'([^']+)'")
_REQUIRED = re.compile(r"'([^']+)' is a required property")
_NESTED_QUANTIFIER = re.compile(r"\((?:[^()]|\([^()]*\))*[+*][^()]*\)\s*(?:[+*]|\{\d+(?:,\d*)?\})")
MAX_SCHEMA_DEPTH = 64
MAX_PATTERN_LENGTH = 200


def _check_schema_guards(schema: dict[str, Any]) -> None:
    """Reject schemas that are too deep or carry obvious regex hazards."""
    stack: list[tuple[Any, int]] = [(schema, 1)]
    while stack:
        value, depth = stack.pop()
        if depth > MAX_SCHEMA_DEPTH:
            raise SchemaError(f"schema nesting exceeds {MAX_SCHEMA_DEPTH} levels")
        if isinstance(value, dict):
            patterns: list[str] = []
            pattern = value.get("pattern")
            if isinstance(pattern, str):
                patterns.append(pattern)
            pattern_properties = value.get("patternProperties")
            if isinstance(pattern_properties, dict):
                patterns.extend(str(key) for key in pattern_properties)
            for candidate in patterns:
                if len(candidate) > MAX_PATTERN_LENGTH:
                    raise SchemaError(f"schema pattern exceeds {MAX_PATTERN_LENGTH} characters")
                if _NESTED_QUANTIFIER.search(candidate):
                    raise SchemaError(
                        "schema pattern uses nested quantifiers; rewrite it without "
                        "catastrophic backtracking"
                    )
                try:
                    re.compile(candidate)
                except re.error as exc:
                    raise SchemaError(f"schema pattern is not valid: {exc}") from exc
            stack.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            stack.extend((child, depth + 1) for child in value)


def _file_retriever(base_dir: Path) -> Any:
    """Build a cached retriever for local refs confined to ``base_dir``."""
    root = base_dir.resolve()
    cache: dict[str, Resource] = {}

    def retrieve(uri: str) -> Resource:
        """Read one local schema file referenced by a relative or file URI."""
        parsed = urlparse(uri)
        if parsed.scheme not in {"", "file"}:
            raise NoSuchResource(uri)
        if parsed.scheme == "file":
            if parsed.netloc not in {"", "localhost"}:
                raise NoSuchResource(uri)
            path = Path(url2pathname(unquote(parsed.path)))
        else:
            path = root / unquote(parsed.path)
        try:
            resolved = path.resolve()
            resolved.relative_to(root)
        except (OSError, ValueError) as exc:
            raise NoSuchResource(uri) from exc
        if not resolved.is_file():
            raise NoSuchResource(uri)
        key = str(resolved)
        if key not in cache:
            try:
                document = json.loads(resolved.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise NoSuchResource(uri) from exc
            cache[key] = Resource.from_contents(document, default_specification=DRAFT202012)
        return cache[key]

    return retrieve


def _preview_value(value: Any) -> str | None:
    """Preview for an unexpected field's value; containers are noise, not samples."""
    if isinstance(value, dict | list):
        return None
    return preview(value)


def _exact_multiple_of(
    validator: Any,
    divisor: Any,
    instance: Any,
    schema: Any,
) -> Any:
    """Validate ``multipleOf`` with decimal arithmetic, not binary floats."""
    if not validator.is_type(instance, "number"):
        return
    try:
        if Decimal(str(instance)) % Decimal(str(divisor)) == 0:
            return
    except (InvalidOperation, ZeroDivisionError):
        pass
    yield ValidationError(
        f"{instance!r} is not a multiple of {divisor}",
        validator="multipleOf",
        validator_value=divisor,
        instance=instance,
        schema=schema,
    )


ExactValidator = extend(Draft202012Validator, {"multipleOf": _exact_multiple_of})


class SchemaLayer:
    """Check documents against one compiled JSON Schema."""

    def __init__(
        self,
        schema: dict[str, Any],
        *,
        schema_id: str = "schema",
        base_dir: Path | None = None,
    ) -> None:
        """Compile the schema and formats once for reuse.

        ``base_dir`` enables local ``$ref`` files (the CLI passes the schema file's
        directory). It is deliberately off for the HTTP API: a request schema must not
        be able to make the server read arbitrary local files.
        """
        # Compiled once and reused for every payload in a batch: compiling a
        # validator walks and resolves the whole schema.
        _check_schema_guards(schema)
        try:
            Draft202012Validator.check_schema(schema)
        except RecursionError as exc:
            raise SchemaError("schema nesting exceeds the supported depth") from exc
        self.schema = schema
        self.schema_id = schema_id
        # Always pass an explicit registry. With none, jsonschema falls back to a
        # remote-aware registry that can fetch http(s) and file refs; the HTTP API
        # must never do that. The CLI opts into local files through base_dir.
        registry = (
            Registry(retrieve=_file_retriever(base_dir))  # type: ignore[call-arg]
            if base_dir
            else Registry()
        )
        self.validator = ExactValidator(
            schema,
            format_checker=FormatChecker(),
            registry=registry,
        )

    def check(self, document: Any, payload_id: str = "") -> list[Finding]:
        """Every violation in the document, ordered by path for stable reports."""
        try:
            errors = list(self.validator.iter_errors(document))
        except RecursionError:
            return [
                Finding(
                    layer=Layer.SCHEMA,
                    rule="schema-ref-recursion",
                    severity=Severity.ERROR,
                    path="$",
                    message="schema $ref recursion exceeded the supported depth",
                    hint="replace a self-referential or mutually recursive $ref with a bounded schema.",
                    payload_id=payload_id,
                )
            ]
        findings: list[Finding] = []
        for error in errors:
            findings.extend(self._findings(error, payload_id))
        findings.sort(key=lambda finding: (finding.path, finding.rule))
        return findings

    def _findings(self, error: ValidationError, payload_id: str) -> list[Finding]:
        """One schema error can describe several missing or unknown fields.

        ``required`` is emitted once per missing field, but ``additionalProperties``
        names every unexpected field in a single message, so both cases are expanded
        into one finding per field: a report has to point at a field, not a set.
        """
        parent = format_path(list(error.absolute_path))

        if error.validator == "required":
            missing = _missing_fields(error)
            return [self._make(error, payload_id, path=join(parent, name)) for name in missing]

        if error.validator in {"additionalProperties", "unevaluatedProperties"}:
            unknown = _unknown_fields(error)
            findings: list[Finding] = []
            for name in unknown:
                preview = None
                if isinstance(error.instance, dict):
                    preview = _preview_value(error.instance.get(name))
                findings.append(
                    self._make(
                        error,
                        payload_id,
                        path=join(parent, name),
                        value_preview=preview,
                    )
                )
            return findings

        return [self._make(error, payload_id, path=parent)]

    def _make(
        self,
        error: ValidationError,
        payload_id: str,
        *,
        path: str,
        value_preview: str | None = None,
    ) -> Finding:
        """Create a Draft 2020-12 validator with explicit format checking."""
        return Finding(
            layer=Layer.SCHEMA,
            rule=error.validator or "schema",
            severity=Severity.ERROR,
            path=path,
            message=_message(error),
            signature=_signature(error),
            hint=_hint(error, path),
            value_preview=value_preview if value_preview is not None else _preview(error),
            payload_id=payload_id,
        )


def _missing_fields(error: ValidationError) -> list[str]:
    """The field(s) this particular ``required`` error is about.

    jsonschema emits one error per missing property, but ``validator_value`` lists
    the whole ``required`` array, so the message is the only place that says which
    field this error refers to.
    """
    match = _REQUIRED.search(error.message)
    if match:
        return [match.group(1)]
    required = error.validator_value if isinstance(error.validator_value, list) else []
    instance = error.instance if isinstance(error.instance, dict) else {}
    return [name for name in required if name not in instance]


def _unknown_fields(error: ValidationError) -> list[str]:
    """Every field the object has that the schema does not allow.

    ``additionalProperties`` puts all unexpected names in one message, so they are
    read back out; if the message format ever changes, fall back to the difference
    between the instance and the schema's known properties.
    """
    names = _QUOTED.findall(error.message)
    if names:
        return names
    schema = error.schema if isinstance(error.schema, dict) else {}
    known = set(schema.get("properties", {}))
    patterns = list(schema.get("patternProperties", {}))
    return [
        name
        for name in (error.instance or {})
        if name not in known and not any(re.search(pattern, name) for pattern in patterns)
    ]


def _message(error: ValidationError) -> str:
    """A short, value-free description, suitable for a report column."""
    validator = error.validator
    expected = error.validator_value

    if validator == "type":
        expected_text = expected if isinstance(expected, str) else " or ".join(map(str, expected))
        return f"{json_type(error.instance)}, expected {expected_text}"
    if validator == "required":
        return "missing required field"
    if validator == "enum":
        return "value not in allowed set"
    if validator in {"additionalProperties", "unevaluatedProperties"}:
        return "unknown field"
    if validator == "format":
        return f"not a valid {expected}"
    if validator == "pattern":
        return "does not match the expected pattern"
    if validator == "minLength":
        return f"shorter than {expected} characters"
    if validator == "maxLength":
        return f"longer than {expected} characters"
    if validator == "minimum":
        return f"below the minimum of {expected}"
    if validator == "maximum":
        return f"above the maximum of {expected}"
    if validator == "exclusiveMinimum":
        return f"must be greater than {expected}"
    if validator == "exclusiveMaximum":
        return f"must be less than {expected}"
    if validator == "multipleOf":
        return f"not a multiple of {expected}"
    if validator == "uniqueItems":
        return "duplicate items in the array"
    if validator == "minItems":
        return f"fewer than {expected} items"
    if validator == "maxItems":
        return f"more than {expected} items"
    if validator in {"minProperties", "maxProperties"}:
        return f"{validator} violated ({expected})"
    if validator == "const":
        return "does not match the required constant"
    if validator == "dependentRequired":
        return "missing a field required by another field"
    if validator == "oneOf":
        return "matches more than one allowed variant"
    if validator == "anyOf":
        return "matches no allowed variant"
    if validator == "not":
        return "matches a forbidden variant"
    return f"violates {validator}"


def _signature(error: ValidationError) -> str:
    """The shape of the problem, without the value: groups must not split per record."""
    validator = error.validator
    expected = error.validator_value
    if validator == "type":
        expected_text = expected if isinstance(expected, str) else "|".join(map(str, expected))
        return f"type:{json_type(error.instance)}→{expected_text}"
    if validator == "format":
        return f"fmt:{expected}"
    if validator == "pattern":
        pattern = str(expected)
        return f"pattern:{pattern[:60]}"
    if validator in {"minLength", "maxLength", "minItems", "maxItems", "minimum", "maximum"}:
        return f"{validator}:{expected}"
    return str(validator)


def _hint(error: ValidationError, path: str) -> str | None:
    """The "what to do about it" line."""
    validator = error.validator
    expected = error.validator_value

    if validator == "type":
        if json_type(error.instance) in {"integer", "number"} and expected == "string":
            if is_leading_zero_candidate(path):
                return (
                    "a number here usually means leading zeros were stripped upstream "
                    "(07030 became 7030); send the field as a string."
                )
            return "wrap the value in quotes, or fix the serializer that dropped them."
        return "convert the value, or loosen the schema if the type really is mixed."

    if validator == "required":
        return "check the field mapping; a missing field here usually means an empty source column."

    if validator == "enum":
        allowed = [str(choice) for choice in expected] if isinstance(expected, list) else []
        hint = f"allowed values: {join_choices(allowed)}."
        suggestion = closest_match(str(error.instance), allowed)
        if suggestion:
            hint += f" Did you mean {suggestion!r}?"
        return hint

    if validator in {"additionalProperties", "unevaluatedProperties"}:
        unknown = _unknown_fields(error)
        schema = error.schema if isinstance(error.schema, dict) else {}
        properties = list(schema.get("properties", {}))
        if unknown and properties:
            suggestion = closest_match(unknown[0], properties)
            if suggestion:
                return f"unknown field {unknown[0]!r}. Did you mean {suggestion!r}?"
            return f"unknown field {unknown[0]!r}; allowed fields: {join_choices(properties)}."
        return "remove the field, or declare it in the schema."

    if validator == "format":
        example = FORMAT_EXAMPLES.get(str(expected))
        return f"expected {expected}" + (f" such as {example}" if example else "") + "."

    if validator == "pattern":
        return f"expected the value to match {expected!r}."

    if validator == "const":
        return f"expected {preview(expected)}."

    if validator == "dependentRequired":
        dependencies = error.validator_value if isinstance(error.validator_value, dict) else {}
        for trigger, required in dependencies.items():
            if isinstance(error.instance, dict) and trigger in error.instance:
                return f"when {trigger!r} is present, {join_choices(required)} must be too."
        return "fill in the fields this one depends on."

    if validator in {"oneOf", "anyOf"} and error.context:
        best = closest_sub_error(error.context)
        if best is not None:
            return f"closest variant failed with: {best.message}"

    if validator == "uniqueItems":
        return "deduplicate the array before sending it."

    return None


def _preview(error: ValidationError) -> str | None:
    """The offending value, so the report can show samples per group."""
    if error.validator in {"required", "uniqueItems", "dependentRequired"}:
        return None
    if isinstance(error.instance, dict | list):
        return None  # a preview of a whole object is noise, not a sample
    return preview(error.instance)
