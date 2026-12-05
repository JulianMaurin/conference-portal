"""Template filter to highlight matched search terms using the mark element."""

import re
from dataclasses import replace

from django import template
from django.utils.html import format_html

from talks.search import SearchOptions


register = template.Library()


@register.filter(name="highlight")
def highlight(text: str, query: str | SearchOptions | None) -> str:
    """
    Wrap query terms in the mark element with a Tailwind-friendly class.

    Usage: {{ value|highlight:search_query }}, or pass the view's ``SearchOptions`` instead of the
    bare text to have the marks follow the whole-word and case switches.

    The marks come from ``SearchOptions.pattern``, the same rules the search matched with. The
    whole query is one term there, so a search for "deep learning" marks that phrase and not every
    "deep" and "learning" in a title that matched for another reason.
    """
    options = query if isinstance(query, SearchOptions) else SearchOptions(query=query or "")
    options = replace(options, query=options.query.strip())
    if not text or not options.query:
        return text or ""
    pattern = options.pattern()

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
