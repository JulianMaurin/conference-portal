"""Template filter to highlight matched search terms using the mark element."""

import re

from django import template
from django.utils.html import format_html

from talks.search import SearchOptions


register = template.Library()


def _compile_pattern(
    terms: list[str],
    *,
    whole_word: bool = False,
    case_sensitive: bool = False,
) -> re.Pattern[str] | None:
    words = [t for t in (term.strip() for term in terms) if t]
    if not words:
        return None
    escaped = [re.escape(w) for w in words]
    if whole_word:
        # A lookbehind and a lookahead, not the alternation that ``search.whole_word_pattern``
        # uses: this pattern only has to run in Python, and consuming the character next to the
        # term would put that character inside the mark element.
        escaped = [rf"(?<!\w){w}(?!\w)" for w in escaped]
    pattern = r"(" + "|".join(escaped) + r")"
    flags = re.NOFLAG if case_sensitive else re.IGNORECASE
    return re.compile(pattern, flags=flags)


@register.filter(name="highlight")
def highlight(text: str, query: str | SearchOptions | None) -> str:
    """
    Wrap query terms in the mark element with a Tailwind-friendly class.

    Usage: {{ value|highlight:search_query }}, or pass the view's ``SearchOptions`` instead of the
    bare text to have the marks follow the whole-word and case switches.
    """
    options = query if isinstance(query, SearchOptions) else SearchOptions(query=query or "")
    if not text or not options.query:
        return text or ""
    pattern = _compile_pattern(
        options.query.split(),
        whole_word=options.whole_word,
        case_sensitive=options.case_sensitive,
    )
    if not pattern:
        return text

    try:
        # Build a safe string by interleaving escaped text and formatted highlights
        parts: list[str] = []
        args: list[str] = []
        last = 0
        for m in pattern.finditer(text):
            parts.append("{}")
            parts.append("{}")
            args.append(text[last : m.start()])
            args.append(
                format_html(
                    '<mark class="bg-yellow-200 text-black rounded px-0.5">{}</mark>',
                    m.group(0),
                ),
            )
            last = m.end()
        parts.append("{}")
        args.append(text[last:])
        highlight_template = "".join(parts)
        return format_html(highlight_template, *args)
    except re.error:  # pragma: no cover
        return text
