"""Redaction: shape tokens instead of values.

``--redact`` is for reports that leave the machine. Paths, types and signatures stay,
values do not: ``"John Smith"`` becomes ``"J*** S****"``, ``"75071"`` becomes
``"#####"``, and a date keeps its separators so the shape is still readable.

Grouping is unaffected because fingerprints never contained values in the first place.
Two hints are removed entirely rather than redacted, because they are *derived* from a
value and a substring scrub cannot know the derived form: the repaired text in a
mojibake hint and the standardized address in a USPS hint.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from .models import Finding
from .paths import walk

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}")
_SHAPE_HINTS = frozenset({"mojibake", "address-corrected"})
_MIN_SCRUB_LENGTH = 3
_DIGITS = str.maketrans("0123456789", "##########")


class Scrubber:
    """One compiled matcher for a set of values, reused across findings.

    Building a replacement per value, per finding, is quadratic in a batch. This
    compiles the longest-first alternation once and maps each match back to its shape.
    Shapes are computed lazily: most collected values never appear in finding text.
    """

    def __init__(self, values: Iterable[str]) -> None:
        """Compile the matcher for values long enough to scrub safely."""
        unique = {value for value in values if len(value) >= _MIN_SCRUB_LENGTH}
        self._shapes: dict[str, str] = {}
        ordered = sorted(unique, key=len, reverse=True)
        self._direct = len(ordered) <= 64
        self._ordered = ordered
        self._pattern = (
            None if self._direct else re.compile("|".join(re.escape(value) for value in ordered))
        )

    def _shape_of(self, value: str) -> str:
        """Return the cached shape for one value."""
        shaped = self._shapes.get(value)
        if shaped is None:
            shaped = shape(value)
            self._shapes[value] = shaped
        return shaped

    def scrub(self, text: str) -> str:
        """Replace every known value in ``text`` with its shape."""
        if not text or not self._ordered:
            return text
        if self._direct:
            for value in self._ordered:
                text = text.replace(value, self._shape_of(value))
            return text
        if self._pattern is None:
            return text
        return self._pattern.sub(lambda match: self._shape_of(match.group(0)), text)


def shape(value: Any) -> str:
    """A stable shape token for one value."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int | float):
        return "#" * len(str(value))
    text = str(value)
    if not text:
        return ""
    if _DATE.fullmatch(text) or text.replace("-", "").isdigit():
        return text.translate(_DIGITS)
    shaped: list[str] = []
    previous_word = False
    for char in text:
        word = char.isalnum() or char == "_"
        shaped.append("*" if word and previous_word else char)
        previous_word = word
    return "".join(shaped)


def collect_values(document: Any) -> set[str]:
    """Every scalar in a payload, as text, long enough to scrub safely."""
    values: set[str] = set()
    for _, node in walk(document):
        if isinstance(node, str) and len(node) >= _MIN_SCRUB_LENGTH:
            values.add(node)
        elif isinstance(node, int | float) and not isinstance(node, bool):
            text = str(node)
            if len(text) >= _MIN_SCRUB_LENGTH:
                values.add(text)
    return values


def scrub_text(text: str, values: Iterable[str]) -> str:
    """Replace known payload values inside free text with their shapes."""
    return Scrubber(values).scrub(text)


def redact_finding(finding: Finding, values: Iterable[str] | Scrubber) -> Finding:
    """A copy of the finding with previews shaped and values scrubbed from its text."""
    scrubber = values if isinstance(values, Scrubber) else Scrubber(values)
    hint = finding.hint
    if finding.rule in _SHAPE_HINTS:
        hint = None
    elif hint:
        hint = scrubber.scrub(hint)
    return replace(
        finding,
        message=scrubber.scrub(finding.message),
        hint=hint,
        value_preview=shape(finding.value_preview) if finding.value_preview else None,
    )
