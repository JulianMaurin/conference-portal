"""Tests for SearchOptions: the whole-word and case-sensitive matching switches."""

import re

import pytest
from django.test import RequestFactory
from model_bakery import baker

from talks.models import Talk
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


TITLES = [
    "Deep learning in production",
    "A deep dive into learning",
    "deep-learning tricks",
    "Deep learners in the room",
    "The AST module",
    "Fast enough",
]
OPTIONS = [
    SearchOptions(query=query, whole_word=whole_word, case_sensitive=case_sensitive)
    for query in ("deep learning", "ast", "AST")
    for whole_word in (False, True)
    for case_sensitive in (False, True)
]


class TestPattern:
    """``SearchOptions.pattern`` is what the highlighter marks, so it must find what matched."""

    def test_a_phrase_is_one_term(self) -> None:
        """Several words are searched as a phrase, not as separate words."""
        found = SearchOptions(query="deep learning").pattern().findall("Deep learning, deep end")
        assert found == ["Deep learning"]

    @pytest.mark.parametrize("options", OPTIONS)
    def test_whole_word_agrees_with_the_database_pattern(self, options: SearchOptions) -> None:
        """The lookaround form finds a match exactly where the shared alternation form does."""
        flags = re.NOFLAG if options.case_sensitive else re.IGNORECASE
        shared = (
            whole_word_pattern(options.query) if options.whole_word else re.escape(options.query)
        )
        for title in TITLES:
            expected = re.search(shared, title, flags) is not None
            assert (options.pattern().search(title) is not None) is expected, title

    @pytest.mark.django_db
    @pytest.mark.parametrize("options", OPTIONS)
    def test_agrees_with_the_database_search(self, options: SearchOptions) -> None:
        """A title the database search finds is one the pattern finds, and the other way round."""
        for title in TITLES:
            baker.make(Talk, title=title)

        found = set(Talk.objects.filter(options.field_q("title")).values_list("title", flat=True))

        assert found == {title for title in TITLES if options.matches(title)}
