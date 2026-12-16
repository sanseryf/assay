"""Path formatting and parsing, including keys that need bracket quoting."""

from __future__ import annotations

from assay.fingerprint import normalize_path
from assay.jsonpath import parse, resolve, sibling
from assay.paths import format_path, join
from assay.tickets import parse_path


def test_simple_paths_keep_the_dotted_form() -> None:
    assert format_path(["members", 3, "dob"]) == "members[3].dob"
    assert join("members[3]", "dob") == "members[3].dob"


def test_dotted_keys_are_bracket_quoted() -> None:
    assert format_path(["members", "home.zip", "zip"]) == "members['home.zip'].zip"
    assert join("members", "home.zip") == "members['home.zip']"
    assert join("$", "home.zip") == "['home.zip']"


def test_jsonpath_parses_and_resolves_quoted_keys() -> None:
    tokens = parse("$.members['home.zip'].zip")
    assert tokens == ["members", "home.zip", "zip"]
    assert resolve({"members": {"home.zip": {"zip": "75071"}}}, "$.members['home.zip'].zip") == [
        ("members['home.zip'].zip", "75071")
    ]


def test_a_quoted_wildcard_is_a_key_not_a_wildcard() -> None:
    assert resolve({"*": 1, "other": 2}, "$['*']") == [("['*']", 1)]


def test_sibling_handles_quoted_keys() -> None:
    assert sibling("members['home.zip'].type", "relationship") == (
        "members['home.zip'].relationship"
    )


def test_normalize_path_does_not_touch_quoted_keys() -> None:
    assert normalize_path("a['x[0]'].b[3]") == "a['x[0]'].b[*]"


def test_ticket_path_parser_round_trips_quoted_keys() -> None:
    parts = parse_path("members['home.zip'].zip")
    assert [(part.kind, part.value) for part in parts] == [
        ("key", "members"),
        ("key", "home.zip"),
        ("key", "zip"),
    ]
