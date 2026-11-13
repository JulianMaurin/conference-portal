"""Tests for SearchOptions: the whole-word and case-sensitive matching switches."""

import pytest
from django.test import RequestFactory

from talks.search import SearchOptions, whole_word_pattern


class TestFromRequest:
    """Verify how the query string maps onto the options."""

    def test_defaults_to_a_plain_substring_search(self) -> None:
        """Without the switches, nothing about today's behaviour changes."""
        options = SearchOptions.from_request(RequestFactory().get("/", {"q": "  ast  "}))
        assert options.query == "ast"
        assert options.whole_word is False
        assert options.case_sensitive is False

    def test_reads_both_switches(self) -> None:
        """Both switches are on only for the exact value the checkboxes submit."""
        request = RequestFactory().get("/", {"q": "ast", "whole_word": "1", "case_sensitive": "1"})
        options = SearchOptions.from_request(request)
        assert options.whole_word is True
        assert options.case_sensitive is True

    @pytest.mark.parametrize("value", ["", "0", "true", "on"])
    def test_ignores_any_other_switch_value(self, value: str) -> None:
        """A junk value is off, so a hand-edited URL cannot land in a half-on state."""
        request = RequestFactory().get("/", {"q": "ast", "whole_word": value})
        assert SearchOptions.from_request(request).whole_word is False


class TestMatches:
    """Verify the in-memory matcher the schedule uses."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Touring the AST", True),
            ("Fast enough", True),
            ("Astronomy at scale", True),
            ("Sebastian on typing", True),
            ("Nothing to see", False),
        ],
    )
    def test_substring_is_the_default(self, text: str, *, expected: bool) -> None:
        """Plain search matches anywhere, which is what makes "ast" so noisy."""
        assert SearchOptions(query="ast").matches(text) is expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Touring the AST", True),
            ("AST first", True),
            ("ends with AST", True),
            ("(AST)", True),
            ("Fast enough", False),
            ("Astronomy at scale", False),
            ("Sebastian on typing", False),
        ],
    )
    def test_whole_word(self, text: str, *, expected: bool) -> None:
        """Whole word matches at the edges of the text and around punctuation, not inside a word."""
        assert SearchOptions(query="ast", whole_word=True).matches(text) is expected

    def test_case_sensitive(self) -> None:
        """Case sensitivity alone still allows a match inside a longer word."""
        options = SearchOptions(query="AST", case_sensitive=True)
        assert options.matches("The AST module") is True
        assert options.matches("Fast enough") is False

    def test_both_switches(self) -> None:
        """Together the two switches spell "this exact word"."""
        options = SearchOptions(query="AST", whole_word=True, case_sensitive=True)
        assert options.matches("The AST module") is True
        assert options.matches("Asterisks everywhere") is False
        assert options.matches("the ast module") is False

    def test_empty_text_never_matches(self) -> None:
        """A talk with no speakers has an empty name string, which is not a hit."""
        assert SearchOptions(query="ast", whole_word=True).matches("") is False

    def test_regex_characters_are_literal(self) -> None:
        """A query is text: "C++" must not reach the engine as two quantifiers."""
        options = SearchOptions(query="C++", whole_word=True)
        assert options.matches("Writing C++ extensions") is True
        assert options.matches("Writing CCC extensions") is False


def test_whole_word_pattern_avoids_the_escapes_postgres_reads_differently() -> None:
    r"""
    The shared pattern sticks to syntax both regex engines agree on.

    ``\b`` is a word boundary in Python and a backspace in PostgreSQL, so a pattern using it would
    match in the SQLite development database and silently match nothing in production.
    """
    pattern = whole_word_pattern("ast")
    assert "\\b" not in pattern
    assert pattern == r"(^|[^\w])ast([^\w]|$)"
