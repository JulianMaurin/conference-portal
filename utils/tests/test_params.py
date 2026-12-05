"""Tests for utils.params."""

import pytest

from utils.params import MAX_DB_ID, parse_id, parse_int


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("7", 7),
        (" 42 ", 42),
        (str(MAX_DB_ID), MAX_DB_ID),
    ],
)
def test_parse_id_accepts_ids(raw: str, expected: int) -> None:
    """Plain ASCII digits within bigint's range are ids."""
    assert parse_id(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [None, "", "abc", "-1", "0", "1.5", "²", "١٢", str(MAX_DB_ID + 1), "9" * 5000],
    ids=[
        "none",
        "empty",
        "letters",
        "negative",
        "zero",
        "decimal",
        "superscript",
        "arabic-indic",
        "past-bigint",
        "past-int-str-limit",
    ],
)
def test_parse_id_rejects_everything_else(raw: str | None) -> None:
    """Anything int() or the database would choke on reads as "no id" instead of raising."""
    assert parse_id(raw) is None


@pytest.mark.parametrize(
    ("raw", "bounds", "expected"),
    [("0", {}, 0), ("5", {"high": 4}, None), ("3", {"low": 1, "high": 4}, 3)],
    ids=["zero-by-default", "above-high", "inside"],
)
def test_parse_int_honours_its_bounds(
    raw: str, bounds: dict[str, int], expected: int | None
) -> None:
    """Zero is allowed by default, and the caller can narrow the range."""
    assert parse_int(raw, **bounds) == expected
