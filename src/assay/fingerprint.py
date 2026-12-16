"""Fingerprints: collapse per-record findings to per-root-cause groups.

The fingerprint is ``layer:rule:normalized-path:signature`` and deliberately
contains **no values**. That is what lets ``members[847].zip`` and
``members[12].zip`` land in one group, and it is also why redaction (a later
milestone) cannot change how a batch is grouped.
"""

from __future__ import annotations

import re

from .models import Finding

_INDEX = re.compile(r"\[\d+\]")


def normalize_path(path: str) -> str:
    """Replace every concrete array index with ``[*]`` outside quoted keys."""
    out: list[str] = []
    position = 0
    quote: str | None = None
    escaped = False
    while position < len(path):
        char = path[position]
        if quote is not None:
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            position += 1
            continue
        if char in {"'", '"'}:
            quote = char
            out.append(char)
            position += 1
            continue
        if char == "[":
            match = _INDEX.match(path, position)
            if match is not None:
                out.append("[*]")
                position = match.end()
                continue
        out.append(char)
        position += 1
    return "".join(out)


def fingerprint(finding: Finding) -> str:
    """Build the stable identity of a finding's root cause."""
    parts = [finding.layer.value, finding.rule, normalize_path(finding.path)]
    if finding.signature:
        parts.append(finding.signature)
    return ":".join(part for part in parts if part)
