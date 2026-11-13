"""How a search term is matched: substring, whole word, and with or without case."""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db.models import Q


if TYPE_CHECKING:
    from django.http import HttpRequest


def whole_word_pattern(term: str) -> str:
    r"""
    Return a regex matching *term* only where a word starts and ends.

    Written with alternation rather than ``\b`` or a lookaround because the same pattern is handed
    to two engines: Python's ``re`` on SQLite and POSIX ARE on PostgreSQL. In ARE, ``\b`` is a
    backspace, not a boundary. Alternation and a negated ``\w`` class mean the same thing in both.

    The term is escaped, so nothing the visitor types becomes a quantifier or a group. That keeps
    the match linear in the length of the text: there is no backtracking to blow up.
    """
    return rf"(^|[^\w]){re.escape(term)}([^\w]|$)"


@dataclass(frozen=True)
class SearchOptions:
    """
    A search term plus the two switches that decide how strictly it matches.

    Substring matching is the default and finds "ast" inside "fast", "Sebastian" and "astronomy".
    Whole word and case sensitivity are how a visitor asks for the acronym instead.
    """

    query: str = ""
    whole_word: bool = False
    case_sensitive: bool = False

    @classmethod
    def from_request(cls, request: HttpRequest) -> SearchOptions:
        """Read the query and both switches off the query string."""
        return cls(
            query=(request.GET.get("q") or "").strip(),
            whole_word=request.GET.get("whole_word") == "1",
            case_sensitive=request.GET.get("case_sensitive") == "1",
        )

    def field_q(self, field: str) -> Q:
        """
        Return a Q matching *field* against the query under these options.

        Plain substring search stays on ``icontains`` so the common case keeps using the lookup the
        database optimizes for. Case-sensitive search goes through the regex lookup rather than
        ``contains``: SQLite's ``LIKE`` ignores case for ASCII, so ``contains`` there would quietly
        behave like ``icontains`` and the switch would do nothing in development.
        """
        if not (self.whole_word or self.case_sensitive):
            return Q(**{f"{field}__icontains": self.query})
        lookup = "regex" if self.case_sensitive else "iregex"
        pattern = whole_word_pattern(self.query) if self.whole_word else re.escape(self.query)
        return Q(**{f"{field}__{lookup}": pattern})

    def matches(self, text: str) -> bool:
        """
        Return True if *text* matches the query, the in-memory counterpart of ``field_q``.

        The schedule holds its talks in a list by the time it filters them, so it cannot ask the
        database. Both paths have to agree or the same search would return different talks in the
        list and the schedule.
        """
        if not text:
            return False
        if not (self.whole_word or self.case_sensitive):
            return self.query.lower() in text.lower()
        pattern = whole_word_pattern(self.query) if self.whole_word else re.escape(self.query)
        flags = re.NOFLAG if self.case_sensitive else re.IGNORECASE
        return re.search(pattern, text, flags) is not None
