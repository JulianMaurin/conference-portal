"""Property-based tests for ``render_markdown`` sanitization and ``grid_utils`` slice math."""

# ruff: noqa: PLR2004

import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

from hypothesis import (
    given,
    strategies as st,
)

from talks.grid_utils import build_grid_slices, build_time_labels
from talks.templatetags.markdown_tags import (
    ALLOWED_ATTRIBUTES,
    ALLOWED_TAGS,
    ALLOWED_URL_SCHEMES,
    render_markdown,
)


if TYPE_CHECKING:
    from talks.models import Talk


class _TagAuditParser(HTMLParser):
    """Collect every emitted tag and attribute for security assertions."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.attrs: list[tuple[str, str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record each opening tag and its attributes."""
        self.tags.append(tag.lower())
        for name, value in attrs:
            self.attrs.append((tag.lower(), name.lower(), value))


_xss_chunks = st.sampled_from(
    [
        "<script>alert(1)</script>",
        '<img src=x onerror="alert(1)">',
        '<a href="javascript:alert(1)">click</a>',
        '<a href="data:text/html,<script>alert(1)</script>">data</a>',
        "<iframe src='https://evil.example'></iframe>",
        "<svg onload=alert(1)></svg>",
        "[link](javascript:alert(1))",
        "[safe](https://example.com)",
        "**bold** _italic_ `code`",
        "\n\n# Heading\n\n- item 1\n- item 2\n",
    ],
)


class TestMarkdownSanitizationProperties:
    """Untrusted Markdown + HTML never emits disallowed tags, handlers, or schemes."""

    @given(
        parts=st.lists(st.one_of(_xss_chunks, st.text(max_size=60)), min_size=1, max_size=8),
    )
    def test_rendered_html_contains_only_allowed_tags_attrs_and_schemes(
        self,
        parts: list[str],
    ) -> None:
        """Parse output HTML and assert strict tag, attribute, and URL-scheme allowlists."""
        rendered = str(render_markdown(" ".join(parts)))
        auditor = _TagAuditParser()
        auditor.feed(rendered)

        for tag in auditor.tags:
            assert tag in ALLOWED_TAGS

        for tag, attr_name, attr_value in auditor.attrs:
            assert not attr_name.startswith("on")
            allowed_for_tag = ALLOWED_ATTRIBUTES.get(tag, set()) | {"rel"}
            assert attr_name in allowed_for_tag
            if attr_name == "href" and attr_value and ":" in attr_value:
                scheme = attr_value.split(":", maxsplit=1)[0].strip().lower()
                if scheme.isalpha():
                    assert scheme in ALLOWED_URL_SCHEMES


_HEIGHT_RE = re.compile(r"minmax\((\d+)px, auto\)")


class TestGridUtilsProperties:
    """CSS grid slice math stays sorted, bounded, and crash-free across arbitrary timings."""

    @given(
        entries=st.lists(
            st.tuples(
                st.integers(min_value=0, max_value=1439),
                st.integers(min_value=5, max_value=180),
            ),
            min_size=0,
            max_size=12,
        ),
    )
    def test_grid_slices_and_time_labels_invariants(
        self,
        entries: list[tuple[int, int]],
    ) -> None:
        """Boundaries are strictly increasing, gap heights >= 20px, and labels stay unique."""
        base = datetime(2026, 4, 15, 0, 0, tzinfo=UTC)
        fake_talks = [
            cast(
                "Talk",
                SimpleNamespace(
                    start_time=base + timedelta(minutes=offset),
                    duration=timedelta(minutes=duration),
                ),
            )
            for offset, duration in entries
        ]

        bounds, rows_css = build_grid_slices(fake_talks)
        assert bounds == sorted(set(bounds))
        if len(bounds) < 2:
            assert rows_css == ""
            assert build_time_labels(bounds) == []
            return

        heights = [int(m.group(1)) for m in _HEIGHT_RE.finditer(rows_css)]
        assert len(heights) == len(bounds) - 1
        assert all(height >= 20 for height in heights)

        labels = build_time_labels(bounds)
        label_names = [item["name"] for item in labels]
        assert len(label_names) == len(set(label_names))
        assert len(labels) <= len(bounds) - 1
