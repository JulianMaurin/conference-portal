"""
Render a talk's Markdown description as sanitized HTML.

``talk.description`` comes from Pretalx, from whatever a speaker typed into a third-party form, and
this filter is the one place the site emits it as unescaped HTML. So the sanitizer pass below is
load-bearing: nh3 keeps only the tags, attributes and URL schemes listed here and drops the rest,
including every event handler and any ``javascript:`` URL.
"""

import markdown
import nh3
from django import template
from django.utils.safestring import SafeString, mark_safe


register = template.Library()

#: Tags a description may use. Anything else is removed and its text kept, except a script or a
#: style element, which nh3 removes with its content.
ALLOWED_TAGS = frozenset(
    {
        "a",
        "abbr",
        "acronym",
        "b",
        "blockquote",
        "code",
        "em",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "i",
        "li",
        "ol",
        "p",
        "pre",
        "strong",
        "ul",
    },
)

#: Attributes kept per tag. Every other attribute, a style or an onclick too, is removed.
ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "abbr": {"title"},
    "acronym": {"title"},
}

#: URL schemes a link may use. A relative URL is kept as well.
ALLOWED_URL_SCHEMES = frozenset({"http", "https", "mailto"})

#: ``extra`` brings abbreviations, footnotes and fenced code. ``magiclink`` turns a bare URL into a
#: link, as speakers expect from Pretalx.
_MARKDOWN_EXTENSIONS = ["extra", "pymdownx.magiclink"]


def _markdown_parser() -> markdown.Markdown:
    """
    Return a parser for one description.

    A Markdown instance keeps state between documents (footnotes, abbreviations), so each call gets
    a new one. magiclink would also turn a bare email address into a mailto link; it stays plain
    text, as it was before, so a speaker's address is not made easier to harvest.
    """
    parser = markdown.Markdown(extensions=_MARKDOWN_EXTENSIONS)
    parser.inlinePatterns.deregister("magic-mail")
    return parser


@register.filter
def render_markdown(text: str | None) -> SafeString:
    """Convert *text* from Markdown to HTML, keeping only the allowed tags and links."""
    html = _markdown_parser().convert(text or "")
    clean = nh3.clean(
        html,
        tags=set(ALLOWED_TAGS),
        attributes={tag: set(names) for tag, names in ALLOWED_ATTRIBUTES.items()},
        url_schemes=set(ALLOWED_URL_SCHEMES),
    )
    return mark_safe(clean)  # noqa: S308  # nosec: B308, B703  # nh3 sanitized it on the line above
