"""Tests for template tags: highlight, stat_tags, svg_tags, time_filters."""

import re
from pathlib import Path
from typing import TYPE_CHECKING

from django.conf import settings
from django.test import override_settings

from talks.search import SearchOptions
from talks.templatetags.highlight import highlight
from talks.templatetags.stat_tags import stat_card
from talks.templatetags.svg_tags import svg
from talks.templatetags.time_filters import format_seconds


if TYPE_CHECKING:
    from pytest_mock import MockerFixture


# ---------------------------------------------------------------------------
# highlight
# ---------------------------------------------------------------------------
class TestHighlight:
    """Tests for the highlight template filter."""

    def test_highlight_match(self) -> None:
        """Wrap matching terms in <mark> tags to highlight search results."""
        result = highlight("Hello world", "world")
        assert "<mark" in result
        assert "world" in result

    def test_highlight_no_match(self) -> None:
        """Return the text unchanged when the query does not match."""
        result = highlight("Hello world", "python")
        assert "<mark" not in result
        assert result == "Hello world"

    def test_highlight_empty_text(self) -> None:
        """Return an empty string when the input text is empty."""
        assert highlight("", "query") == ""

    def test_highlight_empty_query(self) -> None:
        """Return the text unchanged when the query is empty."""
        assert highlight("Hello", "") == "Hello"

    def test_highlight_none_text(self) -> None:
        """Return an empty string when the input text is None."""
        assert highlight(None, "query") == ""  # type: ignore[arg-type]

    def test_highlight_none_query(self) -> None:
        """Return the text unchanged when the query is None."""
        assert highlight("Hello", None) == "Hello"

    def test_highlight_marks_the_whole_phrase(self) -> None:
        """A query of several words is one term, as in the search, so only the phrase is marked."""
        result = highlight("Deep learning, the deep end of learning", "deep learning")
        assert result.count("<mark") == 1
        assert ">Deep learning<" in result

    def test_highlight_does_not_mark_words_of_a_phrase_on_their_own(self) -> None:
        """A title that matched through another field gets no marks for the separate words."""
        assert "<mark" not in highlight("A deep dive into learning", "deep learning")

    def test_highlight_whitespace_only_query(self) -> None:
        """Return the text as-is when all query terms are whitespace."""
        assert highlight("Hello", "   ") == "Hello"

    def test_highlight_strips_the_bare_query(self) -> None:
        """Spaces around a bare query are not part of the term, as in ``SearchOptions``."""
        assert highlight("Hello world", " world ").count("<mark") == 1

    def test_highlight_whole_word_skips_substrings(self) -> None:
        """With whole word on, only the standalone word is marked."""
        result = highlight("Fast AST walks", SearchOptions(query="ast", whole_word=True))
        assert result.count("<mark") == 1
        assert ">AST<" in result

    def test_highlight_case_sensitive(self) -> None:
        """With case sensitivity on, a lowercase query leaves the acronym alone."""
        assert "<mark" not in highlight("The AST", SearchOptions(query="ast", case_sensitive=True))

    def test_highlight_whole_word_marks_only_the_word(self) -> None:
        """The mark wraps the term alone, not the spaces or punctuation around it."""
        result = highlight("(AST)", SearchOptions(query="AST", whole_word=True))
        assert ">AST<" in result
        assert "(" in result.split("<mark")[0]


# ---------------------------------------------------------------------------
# stat_tags
# ---------------------------------------------------------------------------
class TestStatCard:
    """Verify the stat_card inclusion tag returns title and value context."""

    def test_stat_card_returns_context(self) -> None:
        """Return a dict with title and numeric value for template rendering."""
        result = stat_card("Total Talks", 42)
        assert result == {"title": "Total Talks", "value": 42}

    def test_stat_card_string_value(self) -> None:
        """Accept string values in addition to numeric ones."""
        result = stat_card("Status", "Active")
        assert result["title"] == "Status"
        assert result["value"] == "Active"


# ---------------------------------------------------------------------------
# svg_tags
# ---------------------------------------------------------------------------
class TestSvgTag:
    """Verify the svg tag reads SVG files and injects optional CSS classes."""

    def test_svg_file_not_found(self) -> None:
        """Return an empty string when the SVG file does not exist."""
        result = svg("nonexistent_icon")
        assert result == ""

    @override_settings(BASE_DIR=Path("/tmp/test_svg_project"))  # noqa: S108
    def test_svg_with_css_class(self, tmp_path: Path) -> None:
        """Inject a class attribute into the SVG root element."""
        svg_dir = tmp_path / "assets" / "svg"
        svg_dir.mkdir(parents=True)
        svg_file = svg_dir / "test.svg"
        svg_file.write_text('<svg viewBox="0 0 24 24"><path d="M0 0"/></svg>')

        with override_settings(BASE_DIR=tmp_path):
            result = svg("test", "h-4 w-4")
            assert 'class="h-4 w-4"' in result

    @override_settings(BASE_DIR=Path("/tmp/test_svg_project"))  # noqa: S108
    def test_svg_without_css_class(self, tmp_path: Path) -> None:
        """Return the raw SVG markup without adding a class attribute."""
        svg_dir = tmp_path / "assets" / "svg"
        svg_dir.mkdir(parents=True)
        svg_file = svg_dir / "icon.svg"
        svg_file.write_text('<svg viewBox="0 0 24 24"><path d="M0 0"/></svg>')

        with override_settings(BASE_DIR=tmp_path):
            result = svg("icon")
            assert "<svg" in result
            assert "class=" not in result

    def test_a_name_outside_the_svg_directory_is_refused(self, tmp_path: Path) -> None:
        """An event's logo name comes from the admin, so it must not reach other files."""
        (tmp_path / "assets" / "svg").mkdir(parents=True)
        (tmp_path / "assets" / "secret.svg").write_text("<svg>secret</svg>")

        with override_settings(BASE_DIR=tmp_path):
            assert svg("../secret") == ""

    def test_a_repeated_icon_does_not_touch_the_disk_again(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        """A talk list renders hundreds of icons; only the first of each may cost system calls."""
        svg_dir = tmp_path / "assets" / "svg"
        svg_dir.mkdir(parents=True)
        (svg_dir / "star.svg").write_text("<svg></svg>")
        with override_settings(BASE_DIR=tmp_path):
            svg("star", "h-4")
            resolve = mocker.spy(Path, "resolve")

            assert svg("star", "h-4") == '<svg class="h-4"></svg>'

        assert resolve.call_count == 0

    def test_every_icon_a_template_asks_for_exists(self) -> None:
        """
        A misspelled or missing icon renders as nothing at all.

        The tag returns "" for a file it cannot read, by design: one absent icon should not take a
        page down with it. The cost is that the mistake is invisible, and three icons had been
        missing for a while, leaving bare text and odd gaps where they should have been. Only
        literal names can be checked here; ``{% svg item.icon %}`` in the tab bar is covered by the
        navigation tests.
        """
        template_root = Path(settings.BASE_DIR) / "templates"
        svg_dir = Path(settings.BASE_DIR) / "assets" / "svg"

        missing = {
            f"{name} ({path.relative_to(template_root)})"
            for path in template_root.rglob("*.html")
            for name in re.findall(r"{%\s*svg\s+'([^']+)'", path.read_text(encoding="utf-8"))
            if not (svg_dir / f"{name}.svg").is_file()
        }

        assert not missing, (
            f"templates reference icons with no file in assets/svg/: {sorted(missing)}"
        )


# ---------------------------------------------------------------------------
# time_filters
# ---------------------------------------------------------------------------
class TestFormatSeconds:
    """Verify format_seconds converts numeric seconds into h:mm:ss display format."""

    def test_zero(self) -> None:
        """Format zero seconds as '0:00'."""
        assert format_seconds(0) == "0:00"

    def test_minutes_and_seconds(self) -> None:
        """Format seconds into m:ss when under one hour."""
        assert format_seconds(103) == "1:43"

    def test_hours(self) -> None:
        """Include hours when the value is 3600 seconds or more."""
        assert format_seconds(3700) == "1:01:40"

    def test_string_input(self) -> None:
        """Parse a numeric string before formatting."""
        assert format_seconds("3600") == "1:00:00"

    def test_negative(self) -> None:
        """Prefix the result with a minus sign for negative values."""
        assert format_seconds(-75) == "-1:15"

    def test_invalid_string(self) -> None:
        """Fall back to '0:00' when the input cannot be parsed as a number."""
        assert format_seconds("invalid") == "0:00"

    def test_float_input(self) -> None:
        """Truncate fractional seconds before formatting."""
        assert format_seconds(90.5) == "1:30"

    def test_exact_hour(self) -> None:
        """Show exactly '1:00:00' for a precise one-hour value."""
        assert format_seconds(3600) == "1:00:00"

    def test_just_seconds(self) -> None:
        """Format values under one minute as '0:SS'."""
        assert format_seconds(45) == "0:45"
